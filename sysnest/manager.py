# SPDX-License-Identifier: GPL-3.0-only
"""Root-only installation and service lifecycle for a single-host deployment."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

from . import apt, bundle
from .common import (AG, APPS, BIN, CHAT, CONFIG, MANIFEST, NAME, PACKAGE, PYTHON, SERVICE, STATE,
                     SYSTEMCTL, TIMER, UNITS, Error, account, ensure_dir, load_config,
                     managed, minutes, read, run, targets, trusted, write)

SERVICE_DATA = f"""[Unit]
Description=SysNest - update managed applications when idle
After=network-online.target
ConditionPathExists={CONFIG}

[Service]
Type=oneshot
ExecStart={PYTHON} -IB {BIN} _job auto
TimeoutStartSec=infinity
NoNewPrivileges=yes
UMask=0022
Nice=10
""".encode()
TIMER_DATA = f"""[Unit]
Description=SysNest - check managed applications once per minute

[Timer]
OnActiveSec=60s
OnUnitInactiveSec=60s
AccuracySec=5s
Unit={SERVICE.name}

[Install]
WantedBy=timers.target
""".encode()
MANAGED = (BIN, SERVICE, TIMER, CONFIG)


def systemctl(*args):
    run([SYSTEMCTL, *args], capture=False)


def unit_status(verb):
    result = subprocess.run([SYSTEMCTL, verb, TIMER.name], text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, timeout=10)
    return result.stdout.strip() or "unknown"


def platform_check(apps=()):
    os_release = Path("/etc/os-release").read_text()
    if not re.search(r'^ID="?(debian|ubuntu)"?$', os_release, re.M):
        raise Error("仅支持 Debian 或 Ubuntu。")
    if not Path("/run/systemd/system").is_dir() or Path("/proc/1/comm").read_text().strip() != "systemd":
        raise Error("需要以 systemd 为 PID 1 的系统，包括启用了 systemd 的 LXC。")
    if sys.version_info < (3, 10) or not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        raise Error("需要 Python 3.10 以上版本以及 pidfd 支持。")
    with_pid = os.pidfd_open(os.getpid())
    os.close(with_pid)
    for path in (Path("/usr/bin/systemd-run"), Path("/usr/bin/apt-get"), Path("/usr/bin/dpkg-deb")):
        if not path.is_file() or not os.access(path, os.X_OK):
            raise Error(f"缺少 {path}，请先检查 APT、dpkg 和 systemd。")
    for app in apps:
        apt.ready(app)
    return apt.architecture()


def cache_location(cache_base):
    base = Path(cache_base)
    if not base.is_absolute() or ".." in base.parts or base == Path("/"):
        raise Error("缓存父目录需要使用绝对路径。")
    mount = next(p for p in [base, *base.parents] if p.is_mount())
    if mount == Path("/") and (base.is_relative_to("/mnt") or base.is_relative_to("/media")):
        raise Error("外置缓存盘未挂载，已停止。")
    return {"cache_base": str(base), "cache_mount": str(mount)}


def configuration(name, idle, cache_base, codex_home=None, apps=CHAT):
    user = account(name)
    targets(apps)
    home = Path(codex_home or Path(user.pw_dir) / ".codex")
    if not home.is_absolute() or ".." in home.parts:
        raise Error("CODEX_HOME 必须是绝对路径。")
    return {"schema": 1, "project": NAME, "user": user.pw_name, "uid": user.pw_uid,
            "gid": user.pw_gid, "home": user.pw_dir, "codex_home": str(home),
            "idle_minutes": minutes(idle), "apps": apps, **cache_location(cache_base)}


def file_hashes():
    return {str(p): bundle.digest(p.read_bytes()) for p in MANAGED}


def manifest(meta):
    return dict(meta, project=NAME, files=file_hashes())


def verify():
    """Only replace/remove a fixed set of known, unmodified project files."""
    for path in (*MANAGED, MANIFEST):
        trusted(path.parent, directory=True)
        trusted(path)
    old = read(MANIFEST)
    if old.get("project") != NAME or old.get("files") != file_hashes():
        raise Error("安装文件已被本地修改，已停止以保留修改。请先备份并恢复原文件。")
    return old


def clean_empty(directories):
    for d in directories:
        try:
            d.rmdir()
        except OSError:
            pass  # Leave unknown/nonempty paths alone.


def command_record():
    return CONFIG.with_name("command.json")


def verify_command():
    """A standalone command has no client settings, timer or systemd dependency."""
    for path in (command_record(), BIN):
        trusted(path.parent, directory=True)
        trusted(path)
    record = read(command_record())
    if (record.get("project") != NAME or record.get("sha256") != bundle.digest(BIN.read_bytes())
            or os.path.lexists(MANIFEST) or os.path.lexists(CONFIG)):
        raise Error("独立命令与安装记录不符，已保留现有文件。")
    return record


@contextmanager
def command_transaction():
    record = command_record()
    before = [(path, path.read_bytes() if path.exists() else None, mode)
              for path, mode in ((BIN, 0o755), (record, 0o644))]
    try:
        yield
    except BaseException:
        for path, data, mode in before:
            if data is None:
                path.unlink(missing_ok=True)
            else:
                write(path, data, mode)
        clean_empty((record.parent,))
        raise


def install_command(data):
    """Install only the menu. Never directly replace a managed deployment."""
    from .provision import check_platform
    check_platform()
    meta = bundle.inspect(data)
    record = command_record()
    if os.path.lexists(MANIFEST):
        raise Error("闲时更新管理器已安装，请从新版菜单选择 9 升级。")
    if os.path.lexists(record):
        old = verify_command()
        if not upgrade_needed(old, meta, old["sha256"], data):
            return False
    elif os.path.lexists(BIN) or os.path.lexists(CONFIG.parent):
        raise Error(f"已有同名命令或配置目录，请核对 {BIN} 和 {CONFIG.parent}。")
    ensure_dir(BIN.parent)
    ensure_dir(record.parent)
    with command_transaction():
        write(BIN, data, 0o755)
        if run([PYTHON, "-IB", BIN, "--version"]).strip() != meta["version"]:
            raise Error("命令安装后版本校验失败。")
        write(record, dict(meta, project=NAME, sha256=bundle.digest(data)))
        verify_command()
    return True


def uninstall_command():
    verify_command()
    with command_transaction():
        BIN.unlink()
        command_record().unlink()
    clean_empty((CONFIG.parent,))


def timer(enable):
    systemctl("enable" if enable else "disable", "--now", TIMER.name)


@contextmanager
def transaction():
    """Restore files and timer state on ordinary write/activation failures."""
    before = {p: (p.read_bytes(), p.stat().st_mode & 0o777) if p.exists() else None
              for p in (*MANAGED, MANIFEST)}
    enabled = unit_status("is-enabled") == "enabled"
    active = unit_status("is-active") == "active"
    try:
        yield
    except BaseException:
        if not enabled and TIMER.exists():
            subprocess.run([SYSTEMCTL, "disable", "--now", TIMER.name], timeout=20, check=False)
        for p, saved in before.items():
            if saved is None:
                p.unlink(missing_ok=True)
            else:
                write(p, *saved)
        systemctl("daemon-reload")
        if enabled:
            systemctl("enable", TIMER.name)
        if active:
            systemctl("start", TIMER.name)
        raise


def preflight(data, cfg):
    platform_check(managed(cfg))
    meta = bundle.inspect(data)
    cache = apt.cache_dir(cfg)
    for ancestor in reversed(cache.parents):
        if os.path.lexists(ancestor):
            trusted(ancestor, directory=True)
    reserved = [SERVICE, TIMER, STATE, cache]
    if os.path.lexists(command_record()):
        old = verify_command()
        if old["sha256"] != bundle.digest(data):
            raise Error("请使用已安装的 sysnest 命令开启闲时更新，或先更新独立命令。")
    else:
        reserved.extend((BIN, CONFIG.parent))
    for p in reserved:
        if os.path.lexists(p):
            raise Error(f"已有文件或目录 {p}，安装不会覆盖。已安装时请选择升级脚本。")
    for unit in (SERVICE, TIMER):
        fragment = run([SYSTEMCTL, "show", "--property=FragmentPath", "--value", unit.name]).strip()
        if fragment:
            raise Error(f"存在同名系统单元 {fragment}")
    return meta


def deploy(data, cfg, meta):
    write(CONFIG, cfg)
    write(BIN, data, 0o755)
    write(SERVICE, SERVICE_DATA)
    write(TIMER, TIMER_DATA)
    write(MANIFEST, manifest(meta))
    if run([PYTHON, "-IB", BIN, "--version"]).strip() != meta["version"]:
        raise Error("安装后版本校验失败。")


def install(data, cfg):
    meta = preflight(data, cfg)
    runtime = STATE / "runtime"
    try:
        for directory in (BIN.parent, UNITS, CONFIG.parent, STATE):
            ensure_dir(directory)
        runtime.mkdir(mode=0o700)
        os.chown(runtime, cfg["uid"], cfg["gid"])
        with transaction():
            deploy(data, cfg, meta)
            systemctl("daemon-reload")
            timer(True)
            command_record().unlink(missing_ok=True)
    except BaseException:
        clean_empty((runtime, STATE, CONFIG.parent))
        raise


def upgrade_needed(old, meta, current_hash, data):
    if bundle.version(meta["version"]) < bundle.version(old["version"]):
        raise Error("拒绝降级。")
    if old["repository"] and meta["repository"] != old["repository"]:
        raise Error("发行包来源与原安装不匹配。")
    if old["version"] == meta["version"]:
        if current_hash == bundle.digest(data):
            return False
        raise Error("版本号相同但文件内容不同，请使用更高版本。")
    return True


def upgrade(data):
    old = verify()
    meta = bundle.inspect(data)
    if not upgrade_needed(old, meta, old["files"][str(BIN)], data):
        return False
    with transaction():
        write(BIN, data, 0o755)
        if run([PYTHON, "-IB", BIN, "--version"]).strip() != meta["version"]:
            raise Error("升级后版本校验失败。")
        # Let the new, approved package supply its own unit definitions.
        run([PYTHON, "-IB", BIN, "_units"])
        write(MANIFEST, manifest(meta))
        systemctl("daemon-reload")
    return True


def set_idle(value):
    meta = verify()
    cfg = load_config()
    cfg["idle_minutes"] = minutes(value)
    with transaction():
        write(CONFIG, cfg)
        write(MANIFEST, manifest(meta))


def set_apps(choice):
    meta = verify()
    cfg = load_config()
    platform_check(targets(choice))
    cfg["apps"] = choice
    with transaction():
        write(CONFIG, cfg)
        write(MANIFEST, manifest(meta))


def clean_cache(cache, app):
    if not cache.exists():
        return
    for directory in [*reversed(cache.parents), cache]:
        trusted(directory, directory=True)
    prefix = {CHAT: "persistent.oaistatic.com_codex-app-prod_linux_deb_dists_stable_",
              AG: "us-central1-apt.pkg.dev_projects_antigravity-auto-updater-dev_dists_antigravity-app-debian_"}[app]
    for name in ("lists", "archives"):
        d = cache / name
        if not d.exists():
            continue
        trusted(d, directory=True)
        for p in d.iterdir():
            own = (p.name == "lock" or (name == "lists" and p.name.startswith(prefix)) or
                   (name == "archives" and re.fullmatch(
                       PACKAGE[app] + r"_[A-Za-z0-9.%+~-]+_(amd64|arm64)\.deb", p.name)))
            if own and not p.is_symlink() and p.is_file():
                p.unlink()
        clean_empty((d / "partial", d / "auxfiles", d))
    clean_empty((cache / "tmp", cache))
    if cache.exists():
        print(f"保留未识别或未清空的缓存目录 {cache}")


def uninstall():
    verify()
    cfg = read(CONFIG)
    with transaction():
        timer(False)
        for p in (*MANAGED, MANIFEST):
            p.unlink()
        systemctl("daemon-reload")
    # Runtime has a trusted parent, but belongs to a different uid. Only
    # unlink specifically named entries. Never follow links into a home.
    runtime = STATE / "runtime"
    if runtime.is_dir() and not runtime.is_symlink() and runtime.stat().st_uid == cfg["uid"]:
        for leaf in ("guard.lock", "state.json"):
            p = runtime / leaf
            if p.is_symlink() or p.is_file():
                p.unlink()
    for name in ("status.json", "antigravity-app.json"):
        (STATE / name).unlink(missing_ok=True)
    clean_empty((runtime, STATE, CONFIG.parent))
    try:
        for app in reversed(APPS):
            clean_cache(apt.cache_dir(cfg, app), app)
    except (OSError, Error) as exc:
        print(f"管理器已卸载，缓存未清理。{exc}")
