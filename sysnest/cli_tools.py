# SPDX-License-Identifier: GPL-3.0-only
"""Per-user native CLIs. No desktop, system service, npm or shell profile edits."""
from dataclasses import dataclass
import fcntl
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
from urllib.error import HTTPError
from urllib.request import build_opener

from . import bundle
from .common import CLI, Busy, Error, display, exchange, read, run, tr, write
from .extras import NoRedirect, download, running_under

LABEL = {"codex": "Codex CLI", "agy": "Antigravity CLI"}
LOGIN = {"codex": "--device-auth", "agy": "--no-browser"}
CODEX_API = "https://api.github.com/repos/openai/codex/releases/latest"
AGY_API = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests"
AGY_STORAGE = "https://storage.googleapis.com/antigravity-public/antigravity-cli"
RECORD = ".sysnest-cli.json"
MAX_ARCHIVE = 400 * 1024 * 1024
MAX_UNPACKED = 1200 * 1024 * 1024


@dataclass(frozen=True)
class Release:
    version: str
    url: str
    digest: str
    algorithm: str
    target: str


def parse_release(tool, arch, data):
    """Derive the asset from the platform, never trust arbitrary URLs in manifests."""
    if arch not in ("amd64", "arm64"):
        raise Error("Unsupported CLI architecture.", "CLI 架构不受支持。")
    if tool == "codex":
        tag = data.get("tag_name", "")
        if (data.get("draft") is False and data.get("prerelease") is False
                and isinstance(tag, str) and re.fullmatch(r"rust-v[0-9]+\.[0-9]+\.[0-9]+", tag)):
            target = ("x86_64" if arch == "amd64" else "aarch64") + "-unknown-linux-musl"
            asset = f"codex-package-{target}.tar.gz"
            url = f"https://github.com/openai/codex/releases/download/{tag}/{asset}"
            candidates = [a for a in data.get("assets", []) if isinstance(a, dict) and a.get("name") == asset]
            if len(candidates) == 1 and candidates[0].get("browser_download_url") == url:
                digest = str(candidates[0].get("digest"))
                if re.fullmatch("sha256:[a-f0-9]{64}", digest):
                    return Release(tag[6:], url, digest[7:], "sha256", target)
    elif tool == "agy":
        version, url, digest = (str(data.get(k, "")) for k in ("version", "url", "sha512"))
        path = "linux-x64/cli_linux_x64" if arch == "amd64" else "linux-arm/cli_linux_arm64"
        if (re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
                and re.fullmatch(re.escape(f"{AGY_STORAGE}/{version}") + r"-[0-9]+/" + path + r"\.tar\.gz", url)
                and re.fullmatch("[a-f0-9]{128}", digest)):
            return Release(version, url, digest, "sha512", arch)
    raise Error("Invalid release, platform or checksum. Stopped.", "发行版本、架构或校验信息无效，已停止。")


def latest(tool):
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine())
    if not arch or sys.platform != "linux":
        raise Error("Choose Linux amd64 or arm64.", "仅支持 Linux amd64 或 arm64。")
    url = CODEX_API if tool == "codex" else f"{AGY_API}/linux_{arch}.json"
    try:
        with build_opener(NoRedirect()).open(url, timeout=5) as response:
            raw = response.read(2_000_001)
        if len(raw) <= 2_000_000:
            data = json.loads(raw)
            if isinstance(data, dict):
                return parse_release(tool, arch, data)
    except (OSError, HTTPException, ValueError, TypeError) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
        raise Error(f"Cannot read the {LABEL[tool]} release manifest.",
                    f"无法读取 {LABEL[tool]} 官方版本清单。") from exc
    raise Error("Invalid release manifest.", "发行清单无效。")


def extract(tool, release, archive, dest):
    """Unpack regular files only. Keep Codex helpers and their native relative paths."""
    total = 0
    with tarfile.open(archive, "r:gz") as tar:
        for count, member in enumerate(tar):
            path = Path(member.name)
            total += member.size
            if (count >= 1500 or member.size < 0 or total > MAX_UNPACKED
                    or not path.parts or path.is_absolute() or ".." in path.parts
                    or not (member.isdir() or member.isfile())):
                raise Error("Unsafe CLI archive.", "CLI 归档包含不安全的条目。")
            if tool == "agy":
                if path.name != "antigravity" or len(path.parts) != 1 or not member.isfile():
                    raise Error("Unexpected Antigravity archive.", "Antigravity CLI 包结构异常。")
                path = Path("bin/agy")
            elif path != Path("codex-package.json") and path.parts[0] not in ("bin", "codex-path", "codex-resources"):
                raise Error("Unexpected Codex archive.", "Codex CLI 包结构异常。")
            if member.isdir():
                continue
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as src, target.open("xb") as out:
                shutil.copyfileobj(src, out)
            target.chmod(0o755 if member.mode & 0o111 else 0o644)

    required = ["bin/" + tool]
    if tool == "codex":
        meta = read(dest / "codex-package.json", {})
        if (not isinstance(meta, dict) or meta.get("layoutVersion") != 1 or meta.get("variant") != "codex"
                or meta.get("entrypoint") != "bin/codex" or meta.get("target") != release.target
                or meta.get("version") != release.version):
            raise Error("Codex package metadata mismatch.", "Codex CLI 包内版本或架构不匹配。")
        required.extend(["bin/codex-code-mode-host", "codex-path/rg", "codex-resources/bwrap"])
        if "execServer" in meta:
            required.append("bin/codex-exec-server")
    if not all((dest / f).is_file() and os.access(dest / f, os.X_OK) for f in required):
        raise Error("Missing CLI executable or helper.", "CLI 主程序或辅助程序缺失，或不可执行。")


def inventory(root):
    """Only replace a whole tree when it still matches our record, including unknown files."""
    items = {}
    for path in root.rglob("*"):
        info = path.lstat()
        if (info.st_uid != os.getuid() or not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode))
                or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1)):
            raise Error("Unexpected CLI file or link. Keeping it.", "CLI 目录有异常文件或链接，已保留。")
        if path == root / RECORD:
            continue
        key = path.relative_to(root).as_posix()
        if stat.S_ISDIR(info.st_mode):
            items[key] = "directory"
        else:
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                while block := stream.read(1024 * 1024):
                    digest.update(block)
            items[key] = f"{info.st_mode}:{digest.hexdigest()}"
    return items


def installed(root, tool, *, verify=False):
    if not os.path.lexists(root):
        return None
    marker = root / RECORD
    if (root.is_symlink() or root.stat().st_uid != os.getuid() or marker.is_symlink()
            or not marker.is_file() or marker.stat().st_size > 1_000_000):
        raise Error(f"Unmanaged directory. Keeping {root}.", f"保留未托管的目录 {root}。")
    record = read(marker)
    if (not isinstance(record, dict) or record.get("tool") != tool or not os.access(root / "bin" / tool, os.X_OK)
            or record.get("launcher") not in (tool, "sysnest-" + tool)
            or not isinstance(record.get("files"), dict) or "bin/" + tool not in record["files"]
            or (verify and inventory(root) != record["files"])):
        raise Error("CLI files were changed. Kept the existing copy.", "CLI 文件被修改，保留现有副本。")
    bundle.version(record["version"])
    return record


def choose_launcher(tool, prefix, existing):
    # Never shadow a desktop remote backend, an npm installation or an existing local launcher.
    if existing or os.path.lexists(prefix / "bin" / tool) or (tool == "codex" and CLI.is_file()):
        return "sysnest-" + tool
    return tool


def check_link(link, binary, managed):
    if managed and link.is_symlink() and link.readlink() == binary:
        return
    if managed or os.path.lexists(link) or shutil.which(link.name):
        raise Error(f"Conflicting or missing launcher. Check {link}.", f"启动命令冲突或缺失，请检查 {link}。")


def prepare(tool, release, work, tree, launcher):
    archive = work / "cli.tar.gz"
    opener = bundle.github("openai/codex") if tool == "codex" else build_opener(NoRedirect())
    try:
        download(release.url, archive, MAX_ARCHIVE, release.digest, algorithm=release.algorithm, opener=opener)
    except (OSError, HTTPException) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
        raise Error("Download failed. Check connectivity and free space.",
                    "下载失败，请检查网络和可用空间。") from exc
    tree.mkdir()
    extract(tool, release, archive, tree)
    # Probe in a disposable home, without reading the user's tokens or writing to their configuration.
    home, scratch = work / "probe", work / "scratch"
    home.mkdir()
    scratch.mkdir()
    output = run([tree / "bin" / tool, "--version"], cwd=home, timeout=20,
                 env=dict(HOME=str(home), TMPDIR=str(scratch), LANG="C.UTF-8", PATH="/usr/bin:/bin"))
    expected = ("codex-cli " if tool == "codex" else "") + release.version
    if output.strip() != expected:
        raise Error("CLI version self-test failed. Kept the previous copy.", "CLI 版本自检失败，保留原程序。")
    write(tree / RECORD, dict(tool=tool, launcher=launcher, version=release.version, files=inventory(tree)))


def change(tool, root, link, old, release):
    binary = root / "bin" / tool
    root.parent.mkdir(parents=True, exist_ok=True)
    # Serialize the activation with other SysNest writers, including simultaneous SSH sessions.
    fd = os.open(root.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Busy("Another CLI change is running.", "已有 CLI 安装或更新正在执行。") from exc
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=".cli-") as tmp:
            work = Path(tmp)
            tree = work / "tree"
            if release:
                prepare(tool, release, work, tree, link.name)
            if installed(root, tool, verify=True) != old:
                raise Error("CLI changed during the operation.", "操作期间 CLI 已发生变化，已停止。")
            check_link(link, binary, bool(old))
            if old and running_under(root.resolve()):
                raise Busy("Close running CLI sessions before updating or removing this copy.",
                           "此副本还有运行中的 CLI 会话，请退出后再更新或卸载。")
            if not release:
                root.rename(tree)
                try:
                    link.unlink()
                except BaseException:
                    tree.rename(root)
                    raise
            elif old:
                exchange(tree, root)
            else:
                link.parent.mkdir(parents=True, exist_ok=True)
                tree.rename(root)
                try:
                    link.symlink_to(binary)
                except BaseException:
                    root.rename(tree)
                    raise
    finally:
        os.close(fd)


def manage(tool, action, confirm, yes=False):
    home = Path.home()
    if not home.is_absolute() or home.stat().st_uid != os.getuid():
        raise Error("Run from the target account with its own HOME.", "请用目标账号及其本人的主目录运行。")
    prefix = home / ".local"
    root = prefix / "share/sysnest/cli" / tool
    binary = root / "bin" / tool
    old = installed(root, tool)
    current = shutil.which(tool)
    if not current and os.path.lexists(prefix / "bin" / tool):
        current = str(prefix / "bin" / tool)
    name = old["launcher"] if old else choose_launcher(tool, prefix, current)
    link = prefix / "bin" / name
    label = LABEL[tool]
    print(" ", label, old["version"] if old else tr("Not managed by SysNest", "未由 SysNest 安装"))
    if current and Path(current) != link:
        print(tr("  Existing command kept", "  保留已有命令"), display(current))
    if old:
        print(tr("  Launcher", "  启动命令"), display(link))
        check_link(link, binary, True)
    if action == "status":
        return 0
    if not old and action not in ("check", "install"):
        raise Error(f"Install a separate copy with sysnest {tool} install first.",
                    f"请先用 sysnest {tool} install 安装独立副本。")
    if action in ("login", "run"):
        if not sys.stdin.isatty():
            raise Error("Use an interactive terminal.", "请在交互终端中操作。")
        installed(root, tool, verify=True)
        args = [binary]
        if action == "login":
            print(tr("Follow the official CLI prompts. Open the sign-in URL on a trusted browser.",
                     "请按官方 CLI 提示，在可信设备的浏览器里打开登录链接。"), flush=True)
            args.extend(["login", LOGIN[tool]])
        return subprocess.run(args).returncode
    if action == "uninstall":
        if not confirm((f"Remove only this {label} copy? Keep accounts and settings.",
                        f"仅移除此 {label} 副本？保留账号和配置。"), yes, "REMOVE"):
            return 1
        change(tool, root, link, old, None)
        print(tr("Uninstalled.", "已卸载。"))
        return 0
    if action == "install" and old:
        print(tr(f"Already installed. Use sysnest {tool} update.", f"已安装，更新请用 sysnest {tool} update。"))
        return 0
    if action != "check":
        check_link(link, binary, bool(old))
    release = latest(tool)
    print(tr("  Latest stable", "  最新正式版"), release.version)
    if old and bundle.version(release.version) <= bundle.version(old["version"]):
        print(tr("No newer release.", "没有更新的版本。"))
        return 0
    if action == "check":
        return 0
    if old and running_under(root.resolve()):
        raise Busy("CLI is running. Retry after closing it.", "CLI 正在运行，请退出后再更新。")
    print(" ", release.url)
    print(tr("  Command for this account", "  当前账号的启动命令"), display(link))
    if not confirm((f"Download, verify and install {label} {release.version} for this account?",
                    f"为当前账号下载、校验并安装 {label} {release.version}？"), yes):
        return 1
    change(tool, root, link, old, release)
    print(tr("Installed and verified.", "安装及校验完成。"))
    print(tr("  Start", "  启动"), f"sysnest {tool} run", tr(" or ", " 或 "), display(link))
    print(tr("  Sign in over SSH", "  SSH 终端登录"), f"sysnest {tool} login")
    return 0
