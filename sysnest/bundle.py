# SPDX-License-Identifier: GPL-3.0-only
"""Build a standalone zipapp from local files or a verified repository snapshot."""
import base64
from io import BytesIO
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile
import zlib

from . import VERSION
from .common import Error

HEADER = b"#!/usr/bin/python3 -I\n"
FILES = ("LICENSE", "__main__.py", "sysnest/__init__.py", "sysnest/common.py", "sysnest/bundle.py",
         "sysnest/guard.py", "sysnest/apt.py", "sysnest/manager.py", "sysnest/cli.py",
         "sysnest/system.py", "sysnest/omz.py", "sysnest/extras.py", "sysnest/cli_tools.py",
         "sysnest/catalog.py", "sysnest/native.py", "sysnest/app_menu.py",
         "sysnest/schedule.py", "sysnest/self_update.py", "sysnest/system_updates.py",
         "sysnest/bootstrap.py", "sysnest/provision.py", ".vimrc", "sysnest/zshrc", "sysnest/omz.zsh")
META = "release.json"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")
RUNTIME = re.compile(r"LICENSE|__main__\.py|\.vimrc|sysnest/(?:[a-z_]+\.py|zshrc|omz\.zsh)")
UPDATE_LINE = re.compile(r"^sysnest_update = (.+)$", re.M)
UPDATE_FIELDS = ("version", "revision", "source_sha256", "signature")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def version(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,10}\.[0-9]{1,10}\.[0-9]{1,10}", text):
        raise Error("Invalid version number.", "无法识别的版本号。")
    return tuple(map(int, text.split(".")))


def order(meta):
    # Installations made before branch updates have no revision.
    return version(meta["version"]), meta.get("revision", 0)


def label(meta):
    return meta["version"] + (f" r{meta['revision']}" if meta.get("revision") else "")


def runtime_digest(files):
    checksum = hashlib.sha256()
    for name, data in sorted(files.items()):
        checksum.update(name.encode("ascii") + b"\0" + hashlib.sha256(data).digest())
    return checksum.hexdigest()


def update_fields(meta):
    """Read data only. No downloaded installer or Python module runs during an update."""
    try:
        fields = {k: meta[k] for k in UPDATE_FIELDS}
        version(fields["version"])
        if (type(fields["revision"]) is int and 1 <= fields["revision"] <= 2**53
                and re.fullmatch("[0-9a-f]{64}", fields["source_sha256"])
                and isinstance(fields["signature"], str) and len(fields["signature"]) <= 5464
                and len(base64.b64decode(fields["signature"], validate=True)) <= 4096):
            return fields
    except (KeyError, TypeError, ValueError):
        pass
    raise Error("Invalid repository update metadata.", "仓库更新信息无效。")


def parse_installer(text):
    try:
        line, = UPDATE_LINE.findall(text)
        fields = update_fields(json.loads(line))
        if line == json.dumps(fields, separators=(",", ":")):
            return fields
    except (ValueError, RecursionError):
        pass
    raise Error("Cannot read the update record in install.sh.", "无法读取 install.sh 的更新记录。")


def signed_content(repo, info):
    fields = update_fields(info)
    return (f"SysNest\n{repo}\nmaster\n{fields['version']}\n{fields['revision']}\n"
            f"{fields['source_sha256']}\n").encode("ascii")


def check_source(files, info):
    if runtime_digest(files) != info["source_sha256"]:
        raise Error("Source verification failed. Check for updates again.",
                    "源码校验失败，仓库可能刚刚更新，请稍后重新检查。")
    versions = re.findall(rb'^VERSION = "([0-9.]+)"$', files["sysnest/__init__.py"], re.M)
    if versions != [info["version"].encode("ascii")]:
        raise Error("Source version mismatch.", "源码版本与更新记录不一致。")


def inspect(data):
    if not data.startswith(HEADER) or len(data) > 2_000_000:
        raise Error("Unexpected package format or size.", "安装包格式或大小异常。")
    with zipfile.ZipFile(BytesIO(data)) as z:
        names = z.namelist()
        if (sum(i.file_size for i in z.infolist()) > 4_000_000 or not names or names[-1] != META
                or len(names) != len(set(names)) or not set(FILES).issubset(names)
                or not all(RUNTIME.fullmatch(p) for p in names[:-1])):
            raise Error("The package file list does not match.", "安装包的文件清单不匹配。")
        meta = json.loads(z.read(META))
        if not isinstance(meta, dict) or set(meta) not in ({"version", "repository"}, {*UPDATE_FIELDS, "repository"}):
            raise Error("Invalid package metadata.", "安装包信息无效。")
        version(meta["version"])
        if meta["repository"] != "" and not REPOSITORY.fullmatch(meta["repository"]):
            raise Error("Invalid GitHub repository name.", "无效的 GitHub 项目名。")
        files = {path: z.read(path) for path in names[:-1]}
        if "revision" in meta:
            check_source(files, update_fields(meta))
        elif names != [*FILES, META]:
            raise Error("Unexpected local package contents.", "本地安装包内容异常。")
        for path, raw in files.items():
            if path.endswith(".py"):
                compile(raw, path, "exec")
        return meta


def pack(files, repo, update):
    if update is not None:
        meta = dict(update_fields(update), repository=repo)
        files = dict(sorted(files.items()))
    else:
        meta = {"version": VERSION, "repository": repo}
    buf = BytesIO()
    buf.write(HEADER)
    with zipfile.ZipFile(buf, "w") as z:
        for filename, raw in {**files, META: json.dumps(meta).encode()}.items():
            z.writestr(zipfile.ZipInfo(filename), raw, compress_type=zipfile.ZIP_DEFLATED)
    data = buf.getvalue()
    inspect(data)
    return data


def build(root, repo="", update=None):
    if repo and update is None:
        update = parse_installer((root / "install.sh").read_text(encoding="utf-8"))
    return pack({p: (root / p).read_bytes() for p in FILES}, repo, update)


def from_archive(raw, repo, info):
    """Take only the same runtime paths as install.sh, entirely in memory."""
    prefix = repo.split("/")[1] + "-master/"
    files = {}
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 8_000_000:
                raise Error("Unpacked archive is too large.", "解压大小异常，已停止。")
            for item in archive.infolist():
                path = item.filename.removeprefix(prefix)
                if path == item.filename or not RUNTIME.fullmatch(path):
                    continue
                if path in files:
                    raise Error("Duplicate file in source archive.", "源码包有重复文件，已停止。")
                files[path] = archive.read(item)
    except (OSError, zipfile.BadZipFile, RuntimeError, ValueError, EOFError, zlib.error) as exc:
        raise Error("Invalid repository archive.", "仓库源码包无效。") from exc
    if not set(FILES).issubset(files):
        raise Error("Missing runtime files. Retry with the latest installer.",
                    "缺少运行文件，请下载最新安装脚本重试。")
    return pack(files, repo, info)


def current():
    entry = Path(sys.argv[0]).resolve()
    if entry.is_dir():
        return build(entry)
    return entry.read_bytes()


def template(name):
    """Use the same files when running from the source tree and the zipapp."""
    if name not in (".vimrc", "sysnest/zshrc", "sysnest/omz.zsh"):
        raise Error("Unknown initialization template.", "未知的初始化模板。")
    root = Path(__file__).resolve().parents[1]
    if root.is_dir():
        return (root / name).read_bytes()
    with zipfile.ZipFile(root) as archive:
        return archive.read(name)


def github(repo):
    from urllib.request import HTTPRedirectHandler, build_opener
    if not REPOSITORY.fullmatch(repo):
        raise Error("No repository configured. Choose a local package.", "未绑定仓库，请选择本地安装包升级。")

    class GithubRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            from urllib.parse import urlparse
            url = urlparse(newurl)
            if req.host in {"raw.githubusercontent.com", "codeload.github.com"}:
                raise Error("Unexpected repository redirect.", "仓库下载地址意外跳转，已停止。")
            if url.scheme != "https" or url.hostname not in {
                    "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}:
                raise Error("Refusing a download redirect outside GitHub.", "拒绝跳转到非 GitHub 下载地址。")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    return build_opener(GithubRedirect())
