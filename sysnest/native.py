# SPDX-License-Identifier: GPL-3.0-only
"""Manage publisher installations in place. Never adopt a command by name alone."""
import fcntl
import mmap
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

from . import bundle, catalog, cli_tools, extras
from .catalog import Local
from .common import Busy, Error, display, read, run, tr

# Reviewed official installers. Changes require a new review, including the payload checks.
SCRIPTS = {
    "codex": ("https://releases.openai.com/codex/install.sh",
              "a1b306ce2341477eb7d1394055936020e2e1e2889ef02381b2265b57b37b991d"),
    "agy": ("https://antigravity.google/cli/install.sh",
            "588bcc376fb7c3ba60f3720bccb3c431644e1e19aebffb32db2be857dcbd15d5"),
    "omz": ("https://raw.githubusercontent.com/ohmyzsh/ohmyzsh/master/tools/install.sh",
            "3f9f1b6269deddc51cdcab2a689f54821e6e62c24401f970de4bfafad328b2ef"),
}
UNKNOWN = ("Unrecognized installation. Keeping the existing files.",
           "无法确认安装来源，保留原文件。")
LOCKED = ("Run as the owner of this installation.", "请切换到安装此程序的账号。")


def installer(tool, env, *args):
    url, digest = SCRIPTS[tool]
    if not (shutil.which("curl") or shutil.which("wget")):
        raise Error("The official installer needs curl or wget.", "官方安装器需要 curl 或 wget。")
    if not shutil.which("tar") and tool != "omz":
        raise Error("Install tar first.", "请先安装 tar。")
    print(" ", url, flush=True)
    with tempfile.TemporaryDirectory(prefix="sysnest-setup-") as tmp:
        script = Path(tmp) / "install.sh"
        extras.download(url, script, 256_000, digest)
        shell = "/bin/bash" if tool == "agy" else "/bin/sh"
        run([shell, script, *args], env=env, capture=False, timeout=None, cwd=tmp)


def locations():
    home = catalog.require_account()
    base = Path(os.environ.get("CODEX_HOME") or home / ".codex")
    folder = Path(os.environ.get("CODEX_INSTALL_DIR") or home / ".local/bin")
    if any(not d.is_absolute() or ".." in d.parts for d in (base, folder)):
        raise Error("Use absolute Codex paths.", "请为 Codex 使用绝对路径。")
    return base / "packages/standalone", folder / "codex"


def codex_link(link):
    root, _ = locations()
    current = root / "current"
    if (not link.is_symlink() or root.is_symlink() or not current.is_symlink()
            or (root / "releases").is_symlink()):
        return None
    release = current.resolve()
    if release.parent != (root / "releases").resolve() or not release.is_dir():
        return None
    name = re.fullmatch(r"(\d+\.\d+\.\d+)-((?:x86_64|aarch64)-unknown-linux-(?:musl|gnu))", release.name)
    if not name or not os.access(link, os.X_OK):
        return None
    path = Path(os.path.abspath(link.parent / link.readlink()))
    if path not in (current / "codex", current / "bin/codex"):
        return None
    binary = link.resolve()
    if binary == release / "bin/codex":
        data = read(release / "codex-package.json", {})
        if (not isinstance(data, dict) or data.get("version") != name[1] or data.get("target") != name[2]
                or data.get("variant") != "codex" or data.get("entrypoint") != "bin/codex"):
            return None
    elif binary != release / "codex":
        return None
    blocked = () if root.stat().st_uid == link.lstat().st_uid == os.getuid() else LOCKED
    return Local(name[1], "OpenAI", root, blocked, link)


def npm_link(link):
    if not link.is_symlink() or link.parent.name != "bin":
        return None
    prefix = link.parent.parent
    package = prefix / "lib/node_modules/@openai/codex"
    if package.is_symlink() or not link.is_file() or link.resolve() != (package / "bin/codex.js").resolve():
        return None
    data = read(package / "package.json", {})
    if not isinstance(data, dict) or data.get("name") != "@openai/codex":
        return None
    bundle.version(data.get("version"))
    blocked = () if os.access(package.parent, os.W_OK) and os.access(link.parent, os.W_OK) else LOCKED
    return Local(data["version"], "npm", prefix, blocked, link)


def agy_binary(path):
    # Custom --dir installs may be on PATH. Do not invoke an arbitrary namesake.
    if (not path.is_file() or path.is_symlink() or not os.access(path, os.X_OK)
            or path.stat().st_size < 4096 or path.stat().st_nlink != 1):
        return None
    with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if (data[:4] != b"\x7fELF" or data.find(b"Antigravity CLI") < 0
                or data.find(b"antigravity-cli-auto-updater") < 0):
            return None
    if path.stat().st_uid not in (0, os.getuid()) or path.stat().st_mode & 0o022:
        return Local("", "Google", path, LOCKED)
    blocked = () if path.stat().st_uid == os.getuid() else LOCKED
    # No profile, workspace or saved login is needed for a version probe.
    with tempfile.TemporaryDirectory() as tmp:
        version = run([path, "--version"], timeout=5, cwd=tmp,
                      env=dict(HOME=tmp, PATH="/usr/bin:/bin", LANG="C.UTF-8"),
                      stderr=subprocess.DEVNULL).strip()
    bundle.version(version)
    return Local(version, "Google", path, blocked, path)


def local(tool, scope="auto"):
    prefix = catalog.require_account() / ".local"
    saved = prefix / "share/sysnest/cli" / tool
    link = locations()[1] if tool == "codex" else prefix / "bin/agy"
    candidate = shutil.which(tool)
    paths = [link]
    if candidate and Path(candidate).is_absolute() and Path(candidate) != link:
        paths.append(Path(candidate))
    if scope != "sysnest":
        for path in paths:
            result = (codex_link(path) or npm_link(path)) if tool == "codex" else agy_binary(path)
            if result:
                return result
    if scope != "official":
        record = cli_tools.installed(saved, tool)
        if record:
            launcher = prefix / "bin" / record["launcher"]
            cli_tools.check_link(launcher, saved / "bin" / tool, True)
            return Local(record["version"], "SysNest", saved, (), launcher)
        if scope == "sysnest":
            raise Error("No separate SysNest copy.", "未发现旧版 SysNest 独立副本。")
    vendor = "OpenAI" if tool == "codex" else "Google"
    if os.path.lexists(link):
        return Local("", vendor, link, UNKNOWN)
    if tool == "codex" and os.path.lexists(locations()[0] / "current"):
        return Local("", vendor, locations()[0], UNKNOWN)
    if len(paths) > 1 and not (tool == "codex" and paths[1].resolve() == cli_tools.CLI.resolve()):
        return Local("", vendor, paths[1], UNKNOWN)
    return Local("", vendor, link)


def busy(tool, info):
    if not info.version:
        return False
    if info.source == "npm":
        return extras.running_under(info.path / "lib/node_modules/@openai/codex")
    return extras.running_under(info.path.resolve())


def remove(info):
    if info.source == "npm":
        npm(info, "uninstall")
    elif info.source == "OpenAI":
        # The daemon, login, sessions and user settings are siblings of the standalone tree.
        # Retain the release history as a recoverable backup. Never remove CODEX_HOME.
        backup = catalog.backup_path(info.path)
        if (info.path / "install.lock.d").exists():
            raise Busy("Codex installer is active.", "Codex 安装器正在运行。")
        fd = os.open(info.path / "install.lock", os.O_NOFOLLOW | os.O_CREAT | os.O_RDWR, 0o600)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Busy("Codex installer is active.", "Codex 安装器正在运行。") from exc
            if codex_link(info.launcher) != info:
                raise Error(*UNKNOWN)
            info.path.rename(backup)
            try:
                info.launcher.unlink()
            except BaseException:
                backup.rename(info.path)
                raise
        finally:
            os.close(fd)
        print(tr("  Program backup", "  程序备份"), display(backup))
    else:
        info.path.unlink()


def npm(info, action, version=""):
    binary = shutil.which("npm")
    if not binary:
        raise Error("Use the npm installation that owns this Codex.", "请使用安装该 Codex 的 npm 环境。")
    package = "@openai/codex" + ("@" + version if version else "")
    run([binary, action, "--global", "--prefix", info.path, package], capture=False, timeout=None)


def install(tool, info, version):
    if info.source == "npm":
        npm(info, "install", version)
    elif tool == "agy" and info.version:
        run([info.launcher, "update"], capture=False, timeout=None)
    else:
        env = os.environ.copy()
        if tool == "codex":
            # Leave the official latest channel, visible link and updater selection intact.
            for key in list(env):
                if key.startswith("CODEX_INSTALL") or key in ("CODEX_RELEASE", "CODEX_NON_INTERACTIVE"):
                    del env[key]
            env.update(CODEX_INSTALL_DIR=str((info.launcher or info.path).parent), CODEX_NON_INTERACTIVE="1")
        installer(tool, env)


def manage(tool, action, confirm, yes=False, scope="auto"):
    info = local(tool, scope)
    if info.source == "SysNest":
        return cli_tools.manage(tool, action, confirm, yes)
    print(" ", catalog.NAMES[tool])
    catalog.describe(tool, info)
    if action == "status":
        return 0
    if action == "check":
        print(tr("  Latest stable", "  最新正式版"), catalog.latest(tool, info.source))
        return 0
    if info.blocked:
        raise Error(*info.blocked)
    if not info.version and action != "install":
        raise Error(f"Use sysnest {tool} install first.", f"请先使用 sysnest {tool} install。")
    if info.version and action == "install":
        print(tr("Already installed. Use update.", "已安装，可选择更新。"))
        return 0
    if action in ("login", "run"):
        if not sys.stdin.isatty():
            raise Error("Use an interactive terminal.", "请在交互终端中操作。")
        args = [info.launcher]
        if action == "login":
            print(tr("Open the sign-in URL in a trusted browser.", "请在可信设备的浏览器打开登录链接。"), flush=True)
            args.extend(["login", cli_tools.LOGIN[tool]])
        return subprocess.run(args).returncode
    label = catalog.NAMES[tool]
    if action == "uninstall":
        prompt = (f"Uninstall {label} ({info.source})? Keep account data and settings.",
                  f"卸载 {label}（{info.source}）？保留账号数据和配置。")
        if not confirm(prompt, yes, "REMOVE"):
            return 1
    else:
        version = catalog.latest(tool, info.source)
        if not catalog.newer(tool, version, info.version):
            print(tr("No newer release.", "没有更新的版本。"))
            return 0
        if info.source != "npm" and (not info.version or tool == "codex"):
            print(tr("  Official setup may configure your shell PATH.", "  官方安装器可能调整当前账号的 PATH。"))
        if not confirm((f"Install {label} {version} via {info.source} for this account?",
                        f"通过 {info.source} 为当前账号安装 {label} {version}？"), yes):
            return 1
    if local(tool, scope) != info:
        raise Error("Installation changed. Refresh first.", "安装状态已变化，请刷新后重试。")
    if busy(tool, info):
        raise Busy("Close active CLI sessions first.", "请先退出正在运行的 CLI 会话。")
    if action == "uninstall":
        remove(info)
        if os.path.lexists(info.launcher):
            raise Error("The launcher is still present.", "启动命令仍然存在，请检查。")
        print(tr("Uninstalled. Settings kept.", "已卸载，配置已保留。"))
        return 0
    install(tool, info, version)
    current = local(tool, "official")
    if not current.version or current.source != info.source or bundle.version(current.version) < bundle.version(version):
        raise Error("Check the official installer output and refresh.", "未确认目标版本，请检查官方安装器输出后刷新。")
    print(tr("  Installed", "  安装完成"), label, current.version, display(current.launcher))
    print(tr("  Sign in over SSH", "  SSH 终端登录"), f"sysnest {tool} login")
    return 0
