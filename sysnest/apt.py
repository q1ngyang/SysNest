# SPDX-License-Identifier: GPL-3.0-only
"""Signed, isolated package checks and interactive first installs."""
import base64
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from .common import (AG, AG_EXE, APPS, BIN, CHAT, EXECUTABLES, KEYS, LABEL, NAME,
                     PACKAGE, PUBLIC_KEYS, PYTHON, REPOS, SOURCES, STATE, SUITES,
                     Error, diagnostic, display, ensure_dir, language, load_config, managed, read, run, targets, tr,
                     trusted, write)
from .guard import stable_idle

REFRESH_SECONDS = 6 * 3600
RETRY_SECONDS = 30 * 60
OPTIONS = ["--only-upgrade", "--no-remove", "--no-install-recommends"]
APT_GET = "/usr/bin/apt-get"
APT_CACHE = "/usr/bin/apt-cache"


def architecture():
    arch = run(["/usr/bin/dpkg", "--print-architecture"]).strip()
    if arch not in {"amd64", "arm64"}:
        raise Error("Only amd64 and arm64 are supported.", "仅支持 amd64 和 arm64。")
    return arch


def validate_source(arch, content, app=CHAT):
    """Allow only one vendor entry and an explicit, package-scoped keyring."""
    if arch not in {"amd64", "arm64"}:
        raise Error("Only amd64 and arm64 are supported.", "仅支持 amd64 和 arm64。")
    if app == AG:
        lines = [line.strip() for line in content.splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        match = re.fullmatch(r"deb\s+\[([^\]]+)\]\s+(\S+)\s+(\S+)\s+main", lines[0]) if len(lines) == 1 else None
        key = f"signed-by={KEYS[AG]}"
        if (not match or match[2] not in {REPOS[AG], REPOS[AG] + "/"} or match[3] != SUITES[AG]
                or match[1].split() not in ([key], [f"arch={arch}", key], [key, f"arch={arch}"])):
            raise Error("Unexpected Antigravity App source or signing settings. Check antigravity-app.list.",
                        "Antigravity App 软件源或签名设置与预期不符，请检查 antigravity-app.list。")
        return
    fields = {}
    ended = False
    for line in content.splitlines():
        if line.startswith("#"):
            continue
        if not line.strip():
            ended = bool(fields)
            continue
        key, sep, value = line.partition(":")
        key = key.lower()
        if ended or not sep or key in fields or not re.fullmatch("[a-z0-9-]+", key):
            raise Error("Invalid ChatGPT source format or multiple entries.", "ChatGPT 源格式异常或包含多个条目。")
        fields[key] = value.strip()
    fields.pop("x-repolib-name", None)
    if (fields.pop("architectures", arch) != arch or fields != {
        "types": "deb", "uris": REPOS[CHAT], "suites": SUITES[CHAT],
        "components": "main", "signed-by": str(KEYS[CHAT]),
    }):
        raise Error("Unexpected ChatGPT source or signing settings. Check the official installation.",
                    "ChatGPT 软件源或签名设置与预期不符，请检查官方安装。")


def check_source(app=CHAT):
    trusted(SOURCES[app])
    trusted(KEYS[app])
    arch = architecture()
    validate_source(arch, SOURCES[app].read_text(), app)
    return arch


def installed(app=CHAT):
    raw = run(["/usr/bin/dpkg-query", "-W", "-f=${Status}\n${Version}", PACKAGE[app]],
              stderr=subprocess.DEVNULL).splitlines()
    if len(raw) != 2 or raw[0] != "install ok installed":
        raise Error(f"{PACKAGE[app]} is not fully installed or is on hold.",
                    f"{PACKAGE[app]} 未正确安装或处于 hold 状态。")
    return raw[1]


def present(app):
    """Only a missing or fully removed package qualifies for a first install."""
    result = subprocess.run(["/usr/bin/dpkg-query", "-W", "-f=${Status}", PACKAGE[app]],
                            capture_output=True, text=True, timeout=15, env={**os.environ, "LC_ALL": "C"})
    if result.returncode == 1 and "no packages found matching" in result.stderr:
        return False
    result.check_returncode()
    return result.stdout.strip() not in ("deinstall ok config-files", "purge ok not-installed",
                                         "unknown ok not-installed")


def ready(app):
    version = installed(app)
    check_source(app)
    for path in EXECUTABLES[app]:
        if not path.is_file() or not os.access(path, os.X_OK):
            raise Error(f"Missing {path}. Check the official package.", f"缺少 {path}，请检查官方软件包。")
    return version


def cache_dir(cfg, app=CHAT):
    base = Path(cfg["cache_base"])
    mount = Path(cfg["cache_mount"])
    if not base.is_absolute() or not base.is_relative_to(mount) or not mount.is_mount():
        raise Error(f"Cache volume missing or invalid path: {mount}", f"缓存盘未挂载或目录异常 {mount}")
    root = base / NAME
    return root if app == CHAT else root / PACKAGE[app]


def directories(cache):
    for d in ("lists", "archives", "tmp"):
        ensure_dir(cache / d)
    os.environ.update(TMPDIR=str(cache / "tmp"), DEBIAN_FRONTEND="noninteractive",
                      APT_LISTCHANGES_FRONTEND="none")


def prepare(cfg, app=CHAT):
    arch = check_source(app)
    cache = cache_dir(cfg, app)
    directories(cache)
    return arch, cache


def options(cache, app=CHAT, *, source=None):
    return ["-o", f"Dir::Etc::sourcelist={source or SOURCES[app]}", "-o", "Dir::Etc::sourceparts=-",
            "-o", f"Dir::State::lists={cache}/lists", "-o", f"Dir::Cache::archives={cache}/archives",
            "-o", "Dir::Cache::pkgcache=", "-o", "Dir::Cache::srcpkgcache=",
            "-o", "Acquire::Retries=1", "-o", "Acquire::https::Timeout=45",
            "-o", "DPkg::Lock::Timeout=0", "-o", "Dpkg::Use-Pty=0",
            "-o", "Acquire::AllowInsecureRepositories=false", "-o", "APT::Get::AllowUnauthenticated=false"]


def antigravity_running(proc=Path("/proc")):
    """Check all accounts. Also cover executables unlinked by a manual upgrade."""
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            exe = os.readlink(entry / "exe").removesuffix(" (deleted)")
        except (ProcessLookupError, FileNotFoundError):
            continue
        except PermissionError:
            # Sandboxed helpers can restrict /proc even for a container root.
            try:
                comm = (entry / "comm").read_text(errors="replace").strip().lower()
            except (ProcessLookupError, FileNotFoundError):
                continue
            if comm.startswith(("antigravity", "language_server")):
                return True
            continue
        if Path(exe).is_relative_to(AG_EXE.parent):
            return True
    return False


def antigravity_ready(cfg, status, manual):
    status["running"] = antigravity_running()
    if status["running"]:
        status.pop("idle", None)
        return False
    return manual or stable_idle(status, {"app": AG}, cfg["idle_minutes"] * 60)


def other_account_active(uid):
    # APT replaces files for every account. Never signal another user's process.
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid and (entry / "comm").read_text().strip() in {"codex", "ChatGPT"}:
                return True
        except (ProcessLookupError, FileNotFoundError):
            continue
    return False


def probe(cfg, *, manual=False, force=False, recover=False):
    if force and not manual:
        raise Error("Automatic jobs cannot force a restart.", "自动任务不能使用强制切换。")
    if not recover and other_account_active(cfg["uid"]):
        raise Error("Another account is using ChatGPT or Codex. System-wide update deferred.",
                    "其他账户正在使用 ChatGPT 或 Codex，已推迟系统级更新。")
    runtime = f"/run/user/{cfg['uid']}"
    env = {"HOME": cfg["home"], "USER": cfg["user"], "LOGNAME": cfg["user"],
           "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": runtime,
           "SYSNEST_LANG": language(),
           "DBUS_SESSION_BUS_ADDRESS": f"unix:path={runtime}/bus", "CODEX_HOME": cfg["codex_home"]}
    args = [PYTHON, "-IB", str(BIN), "_probe", "--apply" if recover else "--apt-ready"]
    if manual:
        args.append("--manual")
    if force:
        args.append("--force")
    result = subprocess.run(args, user=cfg["uid"], group=cfg["gid"], extra_groups=[],
                            cwd="/", env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, timeout=210 if recover else 50)
    if result.returncode not in (0, 75):
        raise Error("User process check failed.", "用户进程检查失败。")
    return result.returncode == 0


def candidate(opts, app=CHAT):
    policy = run([APT_CACHE, *opts, "policy", PACKAGE[app]])
    match = re.search(r"^\s*Candidate: ([0-9][A-Za-z0-9.+:~-]*)\s*$", policy, re.M)
    if not match or REPOS[app] not in policy or SUITES[app] + "/main" not in policy:
        raise Error("No candidate version found in the signed repository.", "未找到签名源中的候选版本。")
    return match[1]


def plan(version, opts, app=CHAT):
    args = [APT_GET, *opts, *OPTIONS]
    target = ["install", PACKAGE[app] + "=" + version]
    simulation = run([*args, "-s", *target])
    actions = re.findall(r"^(Inst|Conf|Remv|Purg) (\S+)", simulation, re.M)
    if actions != [("Inst", PACKAGE[app]), ("Conf", PACKAGE[app])]:
        raise Error("The plan includes other packages or actions. Automatic installation refused.",
                    "计划包含其他软件包或操作，拒绝自动安装。")
    if run(["/usr/bin/dpkg", "--audit"]).strip():
        raise Error("dpkg has unfinished transactions.", "dpkg 有未处理的事务。")
    return [*args, "-y"], target


def status_file(app):
    return STATE / ("status.json" if app == CHAT else "antigravity-app.json")


def save(status, outcome, app=CHAT):
    status.update(at=int(time.time()), outcome=outcome)
    write(status_file(app), status)
    print(f"{LABEL[app]}  {outcome}", flush=True)


def refresh(opts):
    run([APT_GET, *opts, "--error-on=any", "update"], timeout=240, capture=False)


def check(cfg, status, mode, app=CHAT):
    manual = mode in {"update", "force"}
    force = mode == "force"
    if app != CHAT and mode in {"recover", "force"}:
        raise Error("Backend restarts are only available for ChatGPT.", "后台切换仅适用于 ChatGPT。")
    if mode == "recover":
        return "runtime_checked" if probe(cfg, manual=True, recover=True) else "runtime_deferred"
    if mode not in {"check", "auto", "update", "force"}:
        raise Error("Unknown operation.", "未知操作。")
    recovered = True
    if mode == "auto" and app == CHAT:
        # Handle an external apt upgrade even while the network is down.
        recovered = probe(cfg, recover=True)
    ag_quiet = None
    if app == AG and mode != "check":
        ag_quiet = antigravity_ready(cfg, status, manual)
    now = time.time()
    if mode == "auto" and 0 <= now - status.get("failure_at", 0) < RETRY_SECONDS:
        return "retry_later"
    arch, cache = prepare(cfg, app)
    opts = options(cache, app)
    current = installed(app)
    fresh = (0 <= now - status.get("refreshed_at", 0) < REFRESH_SECONDS
             and any((cache / "lists").glob("*_Packages*")))
    if mode != "auto" or not fresh:
        refresh(opts)
        status["refreshed_at"] = int(time.time())
    version = candidate(opts, app)
    status.update(installed=current, candidate=version)
    if current == version:
        if manual and app == CHAT:
            return ("runtime_checked" if probe(cfg, manual=True, force=force, recover=True)
                    else "runtime_deferred")
        return "up_to_date" if recovered else "runtime_deferred"
    run(["/usr/bin/dpkg", "--compare-versions", version, "gt", current])
    if mode == "check":
        plan(version, opts, app)
        return "simulation_ok"
    if app == AG and not ag_quiet:
        return "waiting_for_exit" if status.get("running") else "waiting_for_idle"
    if app == CHAT and not probe(cfg, manual=manual, force=force):
        return "waiting_for_idle"
    args, target = plan(version, opts, app)
    run([*args, "--download-only", *target], timeout=1800, capture=False)
    if installed(app) != current or check_source(app) != arch:
        return "package_changed"
    args, target = plan(version, opts, app)
    if not (antigravity_ready(cfg, status, manual) if app == AG
            else probe(cfg, manual=manual, force=force)):
        return "activity_after_download"
    save(status, "installing", app)
    # No time limit or automatic kill while dpkg is committing a transaction.
    run([*args, "--no-download", *target], timeout=None, capture=False)
    if installed(app) != version:
        raise Error("dpkg reported a different version than requested.", "dpkg 返回的已安装版本与目标不符。")
    status.update(installed=version, upgraded_at=int(time.time()))
    (cache / "archives" / f"{PACKAGE[app]}_{version}_{arch}.deb").unlink(missing_ok=True)
    if app == CHAT and not probe(cfg, manual=manual, force=force, recover=True):
        return "upgraded_runtime_deferred"
    return "upgraded"


def selected(cfg, mode, choice=None):
    allowed = managed(cfg)
    if mode in {"force", "recover"}:
        choice = choice or CHAT
        if choice != CHAT:
            raise Error("Forced updates and backend restarts are only available for ChatGPT.",
                        "强制更新和后台切换仅适用于 ChatGPT。")
    apps = allowed if choice is None or choice == "all" else targets(choice)
    if not set(apps).issubset(allowed):
        raise Error("Enable the app in menu M first.", "请先在菜单 M 中启用对应应用。")
    return apps


def worker(mode, choice=None):
    cfg = load_config()
    result = 0
    deferred = {"waiting_for_idle", "waiting_for_exit", "runtime_deferred",
                "upgraded_runtime_deferred", "activity_after_download", "package_changed"}
    for app in selected(cfg, mode, choice):
        status = {}
        try:
            status = read(status_file(app), {})
            if not isinstance(status, dict):
                status = {}
            if mode in ("auto", "update", "check") and not present(app):
                # Preserve the user's scope for a later reinstall. Never reinstall from a timer.
                status = {}
                outcome = "not_installed"
            else:
                outcome = check(cfg, status, mode, app)
            if outcome != "retry_later":
                status.pop("failure_at", None)
                status.pop("error", None)
                status.pop("error_zh", None)
            if mode != "auto" and outcome in deferred and not result:
                result = 75
        except (OSError, Error, subprocess.SubprocessError, ValueError, KeyError, TypeError) as exc:
            status.pop("idle", None)
            exc = diagnostic(exc)
            status["failure_at"] = int(time.time())
            if isinstance(exc, Error):
                status.update(error=exc.en[:500], error_zh=exc.zh[:500])
            else:
                status["error"] = str(exc)[:500]
                status.pop("error_zh", None)
            print(f"{LABEL[app]}  {display(exc)}", flush=True)
            result, outcome = 1, "deferred_error"
        if mode != "auto":
            status["last_manual"] = {"at": int(time.time()), "outcome": outcome}
        save(status, outcome, app)
    return result


def bootstrap_index(cache, app, arch):
    """Authenticate a vendor index without adding keys or sources to the OS."""
    directories(cache)
    key = cache / "vendor.gpg"
    source = cache / "vendor.list"
    write(key, base64.b64decode(PUBLIC_KEYS[app], validate=True))
    write(source, (f"deb [arch={arch} signed-by={key}] "
                   f"{REPOS[app]}/ {SUITES[app]} main\n").encode())
    opts = options(cache, app, source=source)
    refresh(opts)
    version = candidate(opts, app)
    spec = f"{PACKAGE[app]}={version}"
    record = run([APT_CACHE, *opts, "show", spec])
    hashes = re.findall(r"^SHA256: ([a-f0-9]{64})$", record, re.M)
    if len(hashes) != 1 or f"Architecture: {arch}\n" not in record:
        raise Error("The signed index lacks a unique checksum or the architecture differs.",
                    "签名索引缺少唯一的校验值或架构不匹配。")
    return opts, version, hashes[0]


def download_client(cache, app, arch, opts, version, expected):
    run([APT_GET, *opts, "download", f"{PACKAGE[app]}={version}"], cwd=cache,
        timeout=1800, capture=False)
    files = list(cache.glob("*.deb"))
    if len(files) != 1:
        raise Error("Expected exactly one downloaded package.", "下载的软件包数量不符。")
    path = files[0]
    trusted(path)
    checksum = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            checksum.update(chunk)
    if checksum.hexdigest() != expected:
        raise Error("The download does not match the SHA-256 in the signed index.", "下载内容与签名索引的 SHA-256 不符。")
    for field, value in (("Package", PACKAGE[app]), ("Version", version), ("Architecture", arch)):
        if run(["/usr/bin/dpkg-deb", "-f", path, field]).strip() != value:
            raise Error(f"Unexpected {field} in the downloaded package.", f"下载的软件包字段 {field} 不匹配。")
    return path


def new_packages(plan_text, app, version):
    """Allow first installation with new dependencies only, no other changes."""
    installs, configs = {}, []
    for line in plan_text.splitlines():
        if line.startswith(("Remv ", "Purg ")):
            raise Error("Installation would remove packages. Review it manually.", "安装需要移除已有包，请先人工检查。")
        if line.startswith("Inst "):
            match = re.match(r"Inst (\S+) \(([^ )]+)", line)
            if not match or match[1] in installs:
                raise Error("The plan is invalid or would change existing packages. Review it manually.",
                            "安装会变更已有软件包或计划异常，请先人工检查。")
            installs[match[1]] = match[2]
        if line.startswith("Conf "):
            configs.append(line.split()[1])
    if installs.get(PACKAGE[app]) != version or sorted(configs) != sorted(installs):
        raise Error("The plan does not match the request. Check the system package state.",
                    "安装计划与目标不符，请先检查系统包状态。")
    return installs


def install_client(cfg, app, confirm):
    """Interactive only. The installed package supplies its persistent repository."""
    if app not in APPS:
        raise Error("Unsupported app.", "不支持该应用。")
    if present(app):
        print(tr(f"{LABEL[app]} is already installed. Choose A to update it.",
                 f"{LABEL[app]} 已在系统中，跳过首次安装。更新请用菜单 A。"))
        return True
    arch = architecture()
    if run(["/usr/bin/dpkg", "--audit"]).strip():
        raise Error("dpkg has unfinished transactions.", "dpkg 有未处理的事务。")
    if os.path.lexists(SOURCES[app]):
        check_source(app)
    if os.path.lexists(KEYS[app]):
        trusted(KEYS[app])
        if KEYS[app].read_bytes() != base64.b64decode(PUBLIC_KEYS[app]):
            raise Error("The existing repository key differs from the bundled key. Verify the key change first.",
                        "已有仓库密钥与内置版本不符，请先核实密钥变更。")
    base = cache_dir(cfg).parent
    if re.search(r"[^a-zA-Z0-9_./+-]", str(base)):
        raise Error("Use only ASCII letters, digits and / . + _ - in the initial installation cache path.",
                    "首次安装的缓存路径仅支持英文字母、数字、斜线、点、加号、下划线和连字符。")
    ensure_dir(base)
    with tempfile.TemporaryDirectory(prefix=NAME + "-setup-", dir=base) as tmp:
        cache = Path(tmp)
        cache.chmod(0o755)  # APT's unprivileged helper must be able to read Signed-By.
        opts, version, expected = bootstrap_index(cache, app, arch)
        print(f"{LABEL[app]}   {version}   {arch}\nSHA-256  {expected}", flush=True)
        deb = download_client(cache, app, arch, opts, version, expected)
        # Resolve dependencies from the host's existing trusted APT lists. Only
        # this explicit installation can add dependencies, never a timer job.
        args = [APT_GET, "--no-remove", "--no-install-recommends",
                "-o", f"Dir::Cache::archives={cache}/archives", "-o", "DPkg::Lock::Timeout=0",
                "-o", "APT::Get::AllowUnauthenticated=false", "-o", "Dpkg::Use-Pty=0"]
        target = ["install", str(deb)]

        def preview():
            try:
                simulation = run([*args, "-s", *target], timeout=90)
            except subprocess.CalledProcessError as exc:
                raise Error("Cannot resolve dependencies. Check APT and the OS version. Run sudo apt update if needed.",
                            "无法解析依赖。请检查 APT 提示和系统版本，必要时先用 sudo apt update 刷新系统索引。") from exc
            return new_packages(simulation, app, version)

        plan = preview()
        print(tr(f"Installing {len(plan)} new packages. The app will configure its official APT source.",
                 f"将安装以下 {len(plan)} 个新软件包，客户端会配置官方 APT 源。"))
        for name, number in plan.items():
            print(f"  {name}  {number}")
        if not confirm((f"Install {LABEL[app]} and these dependencies?", f"确认安装 {LABEL[app]} 及以上依赖？")):
            print(tr("Installation cancelled.", "已取消本次安装。"))
            return False
        if present(app) or preview() != plan:
            raise Error("The installation plan changed. Review it again.", "安装计划发生变化，请重新确认。")
        run([*args, "-y", *target], capture=False, timeout=None)
        if installed(app) != version:
            raise Error("The installed app version differs from the plan.", "客户端安装后的版本不符。")
        print(tr(f"Installed {LABEL[app]} {version}. Open the app from the desktop menu and sign in.",
                 f"已安装 {LABEL[app]} {version}。请从桌面应用菜单打开并登录。"))
        ready(app)
        return True


def one_off(cfg, app, mode, confirm):
    """Check a vendor index or upgrade a closed, unmanaged desktop app."""
    if app not in APPS or mode not in ("check", "update"):
        raise Error("Unsupported app action.", "不支持此应用操作。")
    base = cache_dir(cfg).parent
    ensure_dir(base)
    with tempfile.TemporaryDirectory(prefix="sysnest-check-", dir=base) as tmp:
        cache = Path(tmp)
        cache.chmod(0o755)
        exists = present(app)
        current = ready(app) if exists else tr("Not installed", "未安装")
        arch = architecture()
        opts, version, _ = bootstrap_index(cache, app, arch)
        print(f"{LABEL[app]}  {current} -> {version}")
        if mode == "check" or current == version:
            return 0
        if not exists:
            raise Error("Choose install first.", "请先选择安装。")
        run(["/usr/bin/dpkg", "--compare-versions", version, "gt", current])

        def review():
            if (antigravity_running() if app == AG else other_account_active(-1)):
                raise Error("Close the app and its background processes first.", "请先关闭应用及相关后台进程。")
            if installed(app) != current or check_source(app) != arch:
                raise Error("App or repository changed.", "应用或软件源已变化。")
            return plan(version, opts, app)

        args, target = review()
        if not confirm((f"Update {LABEL[app]} now?", f"现在更新 {LABEL[app]}？")):
            return 1
        run([*args, "--download-only", *target], timeout=1800, capture=False)
        args, target = review()
        run([*args, "--no-download", *target], timeout=None, capture=False)
        if installed(app) != version:
            raise Error("Installed version differs from the plan.", "安装后的版本与计划不符。")
        print(tr("Update installed.", "已安装新版。"))
        return 0


def remove_client(app, confirm):
    """Only remove the named official APT package. No purge, dependency removal or autoremove."""
    if app not in APPS:
        raise Error("Select one application.", "请一次选择一款应用。")
    if not present(app):
        print(tr("Already uninstalled.", "已卸载。"))
        return 0
    package = PACKAGE[app]
    args = [APT_GET, "-o", "APT::Get::AutomaticRemove=false", "-o", "APT::Get::Purge=false",
            "-o", "DPkg::Lock::Timeout=0", "-o", "Dpkg::Use-Pty=0"]
    target = ["remove", package]

    def review():
        version = installed(app)  # Also refuses packages on hold.
        if (antigravity_running() if app == AG else other_account_active(-1)):
            raise Error("Close the app and background sessions first.", "请先退出应用及相关后台会话。")
        if run(["/usr/bin/dpkg", "--audit"]).strip():
            raise Error("Finish pending dpkg transactions first.", "请先处理 dpkg 未完成的事务。")
        plan = run([*args, "-s", *target], timeout=60)
        actions = re.findall(r"^(Inst|Conf|Remv|Purg) (\S+)", plan, re.M)
        if actions != [("Remv", package)]:
            raise Error("Removal would change other packages or purge settings. Stopped.",
                        "卸载计划会变动其他软件包或清除配置，已停止。")
        return version

    version = review()
    print(f"  {LABEL[app]}  {package}  {version}")
    if not confirm((f"Remove {package} for all users? Keep user data and dependencies.",
                    f"为所有用户卸载 {package}？保留用户数据和依赖。"), word="REMOVE"):
        return 1
    if review() != version:
        raise Error("Package changed. Review again.", "软件包已变化，请重新确认。")
    run([*args, "-y", *target], capture=False, timeout=None)
    if present(app):
        raise Error("Removal incomplete. Check APT.", "未完成卸载，请检查 APT。")
    print(tr("Uninstalled. User data kept.", "已卸载，用户数据已保留。"))
    return 0
