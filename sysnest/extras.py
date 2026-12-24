# SPDX-License-Identifier: GPL-3.0-only
"""Optional downloads, executed only after explicit selection."""
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile
from urllib.request import HTTPRedirectHandler, build_opener

from . import VERSION, bundle
from .common import Error, display, language, tr

IP_REV = "a859d1aceac4142ddea5fa0b65574bc17af4c732"
IP_SHA = "f8d938b0ac346312a302962dcea88ce346b99cb14a89aa2d9f686936793f9a52"
IP_URL = f"https://raw.githubusercontent.com/xykt/IPQuality/{IP_REV}/ip.sh"
IP_TOOLS = {"jq": "jq", "curl": "curl", "bc": "bc", "nc": "netcat-openbsd", "dig": "dnsutils", "ip": "iproute2"}
IDE_PAGE = "https://antigravity.google/download/?os=linux"
IDE_DIGESTS = {
    ("2.10.0-5643617398816768", "x64"): "f95d60362a342e7a19186825b4dde57d5031eb9d1c820519a967ed2fc824d09d",
    ("2.10.0-5643617398816768", "arm"): "78502e6ee178a341126d0836f0b7a1db8c1dbd61428ab80fdee56f48a06066a3",
}
IDE = "antigravity-ide"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise Error("Unexpected download redirect.", "下载地址意外跳转，已停止。")


def download(url, dest, limit, expected=None, *, algorithm="sha256", opener=None):
    digest = hashlib.new(algorithm)
    opener = opener or build_opener(NoRedirect())
    opener.addheaders = [("User-Agent", f"SysNest/{VERSION}")]
    with opener.open(url, timeout=90) as src, dest.open("xb") as out:
        while chunk := src.read(131072):
            limit -= len(chunk)
            if limit < 0:
                raise Error("Download exceeds size limit.", "下载文件超出大小限制。")
            out.write(chunk)
            digest.update(chunk)
    if expected and digest.hexdigest() != expected:
        label = "SHA-512" if algorithm == "sha512" else "SHA-256"
        raise Error(f"{label} mismatch. Stopped.", f"{label} 校验失败，已停止。")


def ip_dependencies():
    return [package for command, package in IP_TOOLS.items() if not shutil.which(command)]


def ipquality(confirm, manage):
    print("  https://github.com/xykt/IPQuality", IP_REV[:12])
    if not confirm(("Run the third-party script as this user? It sends IP data to external sites. "
                    "Dependency installation is disabled.",
                    "以当前用户运行第三方脚本？将向外部站点发送 IP 信息，跳过自动安装依赖。")):
        return 1
    with tempfile.TemporaryDirectory(prefix="sysnest-ip-") as tmp:
        path = Path(tmp) / "ip.sh"
        download(IP_URL, path, 1024 * 1024, IP_SHA)
        missing = ip_dependencies()
        if missing:
            print(tr("Missing packages", "缺少软件包"), " ".join(missing))
            if not confirm(("Install missing dependencies via system APT?", "通过系统 APT 补齐依赖？")):
                return 1
            if manage("ip-dependencies") or ip_dependencies():
                raise Error("Missing IPQuality dependencies.", "IPQuality 依赖不完整。")
        return subprocess.run(["/bin/bash", str(path), "-n", *(["-E"] if language() == "en" else [])],
                              cwd=tmp).returncode


def latest_ide(page, arch):
    pattern = (r"https://edgedl\.me\.gvt1\.com/edgedl/release2/[A-Za-z0-9_-]+/antigravity/stable/"
               r"(\d+\.\d+\.\d+-\d+)/linux-" + arch + r"/Antigravity%20IDE\.tar\.gz")
    candidates = {m[1]: m[0] for m in re.finditer(pattern, page, flags=re.ASCII)}
    if not candidates:
        raise Error("Cannot find the official Linux IDE download.", "未找到官方 Linux IDE 下载地址。")
    build = max(candidates, key=build_number)
    return build, candidates[build]


def build_number(build):
    version, serial = build.split("-")
    if not serial.isascii() or not serial.isdigit():
        raise Error("Unknown IDE build.", "无法识别 IDE 构建号。")
    return (*bundle.version(version), int(serial))


def extract_ide(archive, dest, build):
    total = 0
    with tarfile.open(archive, "r:gz") as tar:
        for index, member in enumerate(tar):
            parts = Path(member.name).parts
            total += member.size
            if (index >= 60000 or total > 2_000_000_000 or member.size < 0 or not parts
                    or parts[0] != "Antigravity IDE" or ".." in parts
                    or not (member.isdir() or member.isfile())):
                raise Error("Unsafe or unexpected IDE archive.", "IDE 压缩包内容异常，已停止。")
            if member.isdir():
                continue
            path = dest.joinpath(*parts[1:])
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as src, path.open("xb") as out:
                shutil.copyfileobj(src, out)
            path.chmod(0o755 if member.mode & 0o111 else 0o644)
    info = json.loads((dest / "resources/app/product.json").read_bytes())
    if (info.get("applicationName") != IDE or info.get("ideVersion") != build.split("-")[0]
            or not all(os.access(path, os.X_OK) and path.is_file() for path in (dest / IDE, dest / "bin" / IDE))):
        raise Error("IDE identity or version mismatch.", "IDE 软件标识或版本与下载信息不符。")
    (dest / ".sysnest-build").write_text(build + "\n")


def running_under(root):
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if (entry.stat().st_uid == os.getuid()
                    and Path(os.readlink(entry / "exe").removesuffix(" (deleted)")).is_relative_to(root)):
                return True
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
    return False


def ide_arch():
    arch = {"x86_64": "x64", "aarch64": "arm"}.get(platform.machine())
    if not arch:
        raise Error("The IDE requires amd64 or arm64.", "IDE 仅支持 amd64 或 arm64。")
    return arch


def ide_local():
    from .catalog import Local
    home = Path.home()
    prefix = home / ".local"
    root = prefix / "share/sysnest/antigravity-ide"
    current = root / "current"
    launcher = prefix / "bin" / IDE
    target = current / "bin" / IDE
    if os.path.lexists(root) and (root.is_symlink() or not root.is_dir() or any(root.iterdir())):
        if root.is_symlink() or not current.is_symlink() or root.stat().st_uid != os.getuid():
            raise Error("Unknown IDE installation.", "无法核对现有 IDE 安装记录。")
        old = str(current.readlink())
        build_number(old)
        if (not re.fullmatch(r"\d+\.\d+\.\d+-\d+", old) or (root / old).is_symlink()
                or (current / ".sysnest-build").read_text().strip() != old or not target.is_file()
                or not launcher.is_symlink() or launcher.readlink() != target):
            raise Error("Check IDE files and the launcher.", "请核对 IDE 文件和启动链接。")
        return Local(old, "SysNest", root, (), launcher)

    explicit = os.environ.get("SYSNEST_IDE_DIR")
    command = shutil.which(IDE)
    link = launcher if os.path.lexists(launcher) else Path(command) if command else None
    paths = []
    if explicit:
        paths.append(Path(explicit))
    elif link:
        binary = link.resolve()
        paths.append(binary.parent.parent if binary.parent.name == "bin" else binary.parent)
    else:
        paths.extend(base / "Antigravity IDE" for base in (home, home / ".local", prefix / "share", Path("/opt")))
    for path in paths:
        product = path / "resources/app/product.json"
        if not product.is_file():
            continue
        info = json.loads(product.read_bytes())
        if (not isinstance(info, dict) or info.get("applicationName") != IDE or path.is_symlink()
                or not path.is_absolute() or path != path.resolve() or home.is_relative_to(path)
                or not all(p.is_file() and os.access(p, os.X_OK) for p in (path / IDE, path / "bin" / IDE))):
            continue
        version = info.get("ideVersion")
        bundle.version(version)
        owned = (path.stat().st_uid == os.getuid() and os.access(path.parent, os.W_OK)
                 and path.is_relative_to(home.resolve()))
        blocked = () if owned else ("Only user-owned IDE archives in HOME can be changed.",
                                    "仅能修改当前账号主目录下本人所有的 IDE 解压版。")
        alias = None
        if link and link.is_symlink() and link.resolve() in (path / IDE, path / "bin" / IDE):
            if not link.is_relative_to(path):
                if link.lstat().st_uid != os.getuid() or not link.is_relative_to(home):
                    blocked = ("Check the external IDE link.", "请检查外部 IDE 启动链接。")
                alias = link
        return Local(version, "Google", path, blocked, alias)
    if link or explicit or any(os.path.lexists(path) for path in paths):
        return Local("", "Google", link or paths[0],
                     ("Unrecognized IDE files. Preserved.", "无法核实 IDE 安装，保留原文件。"))
    return Local("", "Google", root)


def ide_remove(info, confirm):
    from .catalog import backup_path
    backup = backup_path(info.path)
    print(tr("  Program backup", "  程序备份"), display(backup))
    if not confirm(("Uninstall the IDE and keep settings and extensions?",
                    "卸载 IDE 并保留设置和扩展？"), word="REMOVE"):
        return 1
    if running_under(info.path.resolve()) or ide_local() != info:
        raise Error("Close the IDE and refresh its status.", "请退出 IDE 并刷新状态。")
    info.path.rename(backup)
    try:
        if info.launcher:
            info.launcher.unlink()
    except BaseException:
        backup.rename(info.path)
        raise
    print(tr("IDE uninstalled. Settings kept.", "已卸载 IDE，配置已保留。"))
    return 0


def ide(action, sha, confirm):
    from . import catalog
    from .common import exchange
    info = ide_local()
    print("  Antigravity IDE")
    catalog.describe("ide", info)
    if action == "status":
        return 0
    if info.blocked and action != "check":
        raise Error(*info.blocked)
    old, root = info.version, info.path
    if action == "uninstall":
        return ide_remove(info, confirm) if old else 0
    current = root / "current"
    launcher = Path.home() / ".local/bin" / IDE
    target = current / "bin" / IDE
    arch = ide_arch()
    with tempfile.TemporaryDirectory(prefix="sysnest-ide-") as tmp:
        page = Path(tmp) / "download.html"
        download(IDE_PAGE, page, 4_000_000)
        build, url = latest_ide(page.read_text(encoding="utf-8"), arch)
    print(tr("  Latest", "  官方版本"), build, url)
    if action == "check":
        return 0
    if (action == "update") != bool(old):
        raise Error("Choose install for a new copy or update for a managed copy.", "首次请选择安装，已有托管版本请选择更新。")
    if old and not catalog.newer("ide", build, old):
        print(tr("No newer IDE build.", "没有更新的 IDE 版本。"))
        return 0
    expected = IDE_DIGESTS.get((build, arch)) or sha
    if not re.fullmatch("[a-f0-9]{64}", expected or "") or sha and sha != expected:
        raise Error("Missing or conflicting IDE checksum. Supply a verified --sha256 for new builds.",
                    "缺少 IDE 校验值或校验值冲突。新版本请用 --sha256 指定独立核实的摘要。")
    if not confirm((f"Install this IDE for the current user in {root}?", f"为当前用户安装此 IDE 到 {root}？")):
        return 1
    if old and info.source == "Google":
        backup = catalog.backup_path(root)
        with tempfile.TemporaryDirectory(dir=root.parent, prefix=".setup-") as tmp:
            archive, tree = Path(tmp) / "ide.tar.gz", Path(tmp) / "tree"
            tree.mkdir()
            download(url, archive, 500_000_000, expected)
            extract_ide(archive, tree, build)
            if running_under(root) or ide_local() != info:
                raise Error("Quit the IDE and refresh before updating.", "请退出 IDE 并刷新后再更新。")
            tree.rename(backup)
            exchange(backup, root)
        print(tr("Previous IDE kept at", "旧版 IDE 保存在"), display(backup))
        return 0
    root.mkdir(parents=True, exist_ok=True)
    launcher.parent.mkdir(parents=True, exist_ok=True)
    dest = root / build
    if os.path.lexists(dest):
        raise Error("Target directory exists. Keeping it.", "目标目录已存在，已保留。")
    with tempfile.TemporaryDirectory(dir=root, prefix=".setup-") as tmp:
        archive = Path(tmp) / "ide.tar.gz"
        tree = Path(tmp) / "tree"
        tree.mkdir()
        download(url, archive, 500_000_000, expected)
        extract_ide(archive, tree, build)
        if old and running_under(root.resolve()):
            raise Error("Quit the IDE before updating.", "请先退出 IDE 再更新。")
        link = Path(tmp) / "link"
        link.symlink_to(build)
        tree.rename(dest)
        created = False
        try:
            if not os.path.lexists(launcher):
                launcher.symlink_to(target)
                created = True
            link.replace(current)
        except BaseException:
            if created:
                launcher.unlink()
            dest.rename(tree)
            raise
    print(tr("  Start with", "  启动命令"), display(launcher))
    return 0
