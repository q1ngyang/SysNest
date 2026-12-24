# SPDX-License-Identifier: GPL-3.0-only
"""Keep user-owned Git checkouts and the system-wide scheduled copy separate."""
import os
from pathlib import Path
import re
import subprocess
import tempfile

from . import catalog, manager, provision
from .common import BIN, MANIFEST, PYTHON, UNITS, Error, ensure_dir, exchange, run, tr, trusted, write

REPO = "https://github.com/ohmyzsh/ohmyzsh.git"
SERVICE = UNITS / "sysnest-omz.service"
TIMER = SERVICE.with_suffix(".timer")
UNITS_DATA = {
    SERVICE: f"""[Unit]
Description=Update SysNest shared Oh My Zsh
After=network-online.target
ConditionPathExists={BIN}

[Service]
Type=oneshot
ExecStart={PYTHON} -IB {BIN} _manage omz update
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
ReadWritePaths={provision.OMZ.parent} /run
TimeoutStartSec=10min
""".encode(),
    TIMER: b"""[Unit]
Description=Daily SysNest Oh My Zsh update

[Timer]
OnCalendar=daily
Persistent=true
RandomizedDelaySec=30min

[Install]
WantedBy=timers.target
""",
}


def timer(enable):
    files = {}
    for path, data in UNITS_DATA.items():
        if os.path.lexists(path):
            trusted(path)
            if path.read_bytes() != data:
                raise Error(f"Keeping modified unit {path}.", f"保留已修改的服务文件 {path}。")
            files[path] = data
    if not enable and not files:
        return
    if files and len(files) != len(UNITS_DATA):
        raise Error("Incomplete Oh My Zsh timer. Check systemd units.", "Oh My Zsh 定时器文件不完整，请检查 systemd 配置。")
    if enable:
        if MANIFEST.exists():
            manager.verify()
        else:
            manager.verify_command()
        if not Path("/run/systemd/system").is_dir():
            raise Error("Daily updates require systemd.", "每天自动更新需要 systemd。")
        ensure_dir(TIMER.parent)
    try:
        if not enable:
            manager.systemctl("disable", "--now", TIMER.name)
            for path in files:
                path.unlink()
        elif not files:
            for path, data in UNITS_DATA.items():
                write(path, data)
        manager.systemctl("daemon-reload")
        if enable:
            manager.systemctl("enable", "--now", TIMER.name)
    except BaseException:
        if not files:
            try:
                manager.systemctl("disable", "--now", TIMER.name)
            finally:
                for path in UNITS_DATA:
                    path.unlink(missing_ok=True)
        else:
            for path, data in files.items():
                write(path, data)
        manager.systemctl("daemon-reload")
        if files and not enable:
            manager.systemctl("enable", "--now", TIMER.name)
        raise


def git(directory, *args):
    # Never honor a caller's Git hooks, aliases, credential prompts, or URL rewrites.
    env = {"HOME": str(directory), "PATH": "/usr/bin:/bin", "LC_ALL": "C",
           "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
           "GIT_ALLOW_PROTOCOL": "https", "GIT_CEILING_DIRECTORIES": str(directory.parent)}
    return run(["/usr/bin/git", "-c", "fetch.fsckObjects=true", "-c", "http.followRedirects=false",
                "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", *args],
               cwd=directory, env=env, timeout=150).strip()


def upgrade(old, revision):
    root = provision.OMZ
    backup = root.parent / ("previous-" + old)
    if os.path.lexists(backup):
        raise Error(f"Backup already exists at {backup}.", f"备份已存在 {backup}。")
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".update-") as tmp:
        work = Path(tmp)
        git(work, "init", "--quiet", "--bare", ".")
        git(work, "fetch", "--quiet", "--depth=1", "--no-tags", REPO, revision)
        if git(work, "rev-parse", "--verify", "FETCH_HEAD^{commit}") != revision:
            raise Error("Git revision mismatch.", "Git 提交校验失败。")
        archive = work / "omz.tar.gz"
        git(work, "archive", "--format=tar.gz", "--prefix=ohmyzsh-" + revision + "/", "-o", str(archive), revision)
        if archive.stat().st_size > 16 * 1024 * 1024:
            raise Error("Oh My Zsh archive too large.", "Oh My Zsh 压缩包过大。")
        data = archive.read_bytes()
        next_tree = work / "tree"
        next_tree.mkdir()
        provision.extract_omz(data, next_tree, revision=revision)
        (next_tree / ".sysnest-revision").write_text(revision + "\n")
        if provision.omz_revision() != old:
            raise Error("Oh My Zsh changed during download.", "下载期间 Oh My Zsh 发生了变化。")
        next_tree.rename(backup)
        try:
            exchange(backup, root)
        except BaseException:
            backup.rename(next_tree)
            raise


def maintain(action):
    if action == "install":
        provision.install_omz()
        return
    if action == "uninstall":
        remove_shared()
        return
    if action == "off":
        timer(False)
        print(tr("Daily Oh My Zsh updates disabled.", "已关闭 Oh My Zsh 每日更新。"))
        return
    if not provision.OMZ.exists():
        raise Error("Select Oh My Zsh in initialization first.", "请先通过初始化安装 Oh My Zsh。")
    ensure_dir(provision.OMZ.parent)
    old = provision.omz_revision()
    print("  Oh My Zsh  " + old[:12])
    if action == "status":
        enabled = TIMER.exists() and subprocess.run(
            ["/usr/bin/systemctl", "is-active", "--quiet", TIMER.name]).returncode == 0
        print(tr("Daily updates enabled", "每日自动更新已开启") if enabled
              else tr("Daily updates inactive", "每日自动更新未运行"))
        return
    if action == "on":
        timer(True)
        print(tr("Daily Oh My Zsh updates enabled.", "已开启 Oh My Zsh 每日更新。"))
        return
    with tempfile.TemporaryDirectory(dir=provision.OMZ.parent, prefix=".check-") as tmp:
        ref = git(Path(tmp), "ls-remote", "--exit-code", REPO, "refs/heads/master")
    if not re.fullmatch(r"[0-9a-f]{40}\s+refs/heads/master", ref):
        raise Error("Invalid upstream revision.", "上游返回的提交编号无效。")
    revision = ref.split()[0]
    print(tr("  Upstream", "  上游版本"), revision[:12])
    if revision == old:
        print(tr("Already current.", "已是最新版本。"))
    elif action == "update":
        upgrade(old, revision)
        print(tr("Updated. Open a new shell to use it.", "已更新，打开新终端后生效。"))


def user_path():
    home = catalog.require_account()
    dot = Path(os.environ.get("ZDOTDIR") or home)
    default = home / ".oh-my-zsh" if dot == home else dot / "ohmyzsh"
    configured = Path(os.environ.get("ZSH") or default)
    if configured == provision.OMZ:
        return default
    if not configured.is_absolute() or ".." in configured.parts or home.is_relative_to(configured):
        raise Error("Invalid Oh My Zsh location.", "Oh My Zsh 路径无效。")
    return configured


def local(scope="auto"):
    if scope == "shared" or (scope == "auto" and not os.path.lexists(user_path()) and provision.OMZ.exists()):
        version = provision.omz_revision() if os.path.lexists(provision.OMZ) else ""
        return catalog.Local(version, "SysNest", provision.OMZ)
    root = user_path()
    if not os.path.lexists(root):
        return catalog.Local("", "Git", root)
    unknown = catalog.Local("", "Git", root, ("Unknown directory. Preserved.", "无法确认目录来源，保留原样。"))
    if (root.is_symlink() or root.stat().st_uid != os.getuid() or (root / ".git").is_symlink()
            or not (root / ".git").is_dir() or not (root / "oh-my-zsh.sh").is_file()):
        return unknown
    origin = git(root, "config", "--local", "--get", "remote.origin.url")
    if origin.rstrip("/").removesuffix(".git") not in (
            "https://github.com/ohmyzsh/ohmyzsh", "https://github.com/robbyrussell/oh-my-zsh",
            "git@github.com:ohmyzsh/ohmyzsh"):
        return unknown
    version = git(root, "rev-parse", "--verify", "HEAD")
    if not re.fullmatch("[0-9a-f]{40}", version):
        return unknown
    return catalog.Local(version, "Git", root)


def personal(action, info, confirm, manage):
    from . import native
    root = info.path
    catalog.describe("omz", info)
    if action == "status":
        return 0
    if info.blocked:
        raise Error(*info.blocked)
    if action == "check":
        print(tr("  Latest", "  最新提交"), catalog.latest("omz", "Git")[:12])
        return 0
    if action == "install" and info.version:
        print(tr("Already installed.", "已安装。"))
        return 0
    if not info.version and action != "install":
        raise Error("Install Oh My Zsh first.", "请先安装 Oh My Zsh。")
    if action == "uninstall":
        dest = catalog.backup_path(root)
        print(tr("  Backup including custom plugins", "  含自定义插件的备份"), dest)
        print(tr("  Keep .zshrc. Check any unconditional source line after removal.",
                 "  保留 .zshrc。卸载后请检查其中无条件加载 Oh My Zsh 的语句。"))
        if not confirm(("Uninstall Oh My Zsh for this account?", "卸载当前账号的 Oh My Zsh？"), word="REMOVE"):
            return 1
        if local("user") != info:
            raise Error("Installation changed.", "安装状态已变化。")
        root.rename(dest)
        print(tr("Uninstalled. Shell and settings kept.", "已卸载，登录 Shell 和配置已保留。"))
        return 0
    if action == "install":
        if not confirm(("Run the official installer? Keep existing .zshrc and login shell.",
                        "运行官方安装器？保留已有 .zshrc 和登录 Shell。")):
            return 1
        if not Path("/usr/bin/git").exists() or not Path("/usr/bin/zsh").exists():
            if not confirm(("Install git and zsh via APT?", "使用 APT 补装 git 和 zsh？")):
                return 1
            if manage("omz-dependencies"):
                return 1
        env = dict(os.environ, ZSH=str(root), REMOTE=REPO, BRANCH="master", REPO="ohmyzsh/ohmyzsh",
                   CHSH="no", RUNZSH="no", KEEP_ZSHRC="yes", GIT_TERMINAL_PROMPT="0")
        native.installer("omz", env, "--unattended", "--keep-zshrc")
    elif action == "update":
        if not confirm(("Fast-forward this Oh My Zsh checkout?", "从官方仓库快进更新当前账号的 Oh My Zsh？")):
            return 1
        if (local("user") != info or git(root, "symbolic-ref", "--short", "HEAD") != "master"
                or git(root, "status", "--porcelain", "--untracked-files=no")):
            raise Error("Check the branch or local changes. Nothing overwritten.",
                        "请检查分支和本地修改，未覆盖文件。")
        git(root, "fetch", "--no-tags", REPO, "refs/heads/master")
        git(root, "merge", "--ff-only", "--quiet", "FETCH_HEAD")
    else:
        raise Error("Daily updates are available for the shared copy.", "每日更新仅适用于共享版。")
    result = local("user")
    if not result.version:
        raise Error("Check the Oh My Zsh installation.", "请检查 Oh My Zsh 安装。")
    print(tr("  Installed", "  已安装"), result.version[:12])
    return 0


def remove_shared():
    revision = provision.omz_revision()
    path = provision.OMZ
    dest = catalog.backup_path(path)
    timer(False)
    if provision.omz_revision() != revision:
        raise Error("Installation changed.", "安装状态已变化。")
    path.rename(dest)
    print(tr("Shared runtime removed. Backup", "已卸载共享版，备份位置"), dest)
