# SPDX-License-Identifier: GPL-3.0-only
"""Build the same standalone Python zipapp from source or a GitHub release."""
from io import BytesIO
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

from . import VERSION
from .common import Error

HEADER = b"#!/usr/bin/python3 -I\n"
FILES = ("LICENSE", "__main__.py", "sysnest/__init__.py", "sysnest/common.py", "sysnest/bundle.py",
         "sysnest/guard.py", "sysnest/apt.py", "sysnest/manager.py", "sysnest/cli.py",
         "sysnest/bootstrap.py", "sysnest/provision.py", ".vimrc", "sysnest/zshrc", "sysnest/omz.zsh")
META = "release.json"
REPOSITORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9][A-Za-z0-9_.-]{0,99}")


def digest(data):
    return hashlib.sha256(data).hexdigest()


def version(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d+\.\d+\.\d+", text):
        raise Error("无法识别的发行版本号。")
    return tuple(map(int, text.split(".")))


def inspect(data):
    if not data.startswith(HEADER) or len(data) > 2_000_000:
        raise Error("发行文件格式或大小异常。")
    with zipfile.ZipFile(BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > 4_000_000 or z.namelist() != [*FILES, META]:
            raise Error("发行包的文件清单不匹配。")
        meta = json.loads(z.read(META))
        version(meta["version"])
        if meta["repository"] and not REPOSITORY.fullmatch(meta["repository"]):
            raise Error("无效的 GitHub 项目名。")
        for path in FILES:
            raw = z.read(path)
            if path.endswith(".py"):
                compile(raw, path, "exec")
        return meta


def build(root, repo=""):
    buf = BytesIO()
    buf.write(HEADER)
    with zipfile.ZipFile(buf, "w") as z:
        for filename in (*FILES, META):
            raw = (json.dumps({"version": VERSION, "repository": repo}).encode()
                   if filename == META else (root / filename).read_bytes())
            z.writestr(zipfile.ZipInfo(filename), raw, compress_type=zipfile.ZIP_DEFLATED)
    data = buf.getvalue()
    inspect(data)
    return data


def current():
    entry = Path(sys.argv[0]).resolve()
    if entry.is_dir():
        return build(entry)
    return entry.read_bytes()


def template(name):
    """Use the same files when running from the source tree and the zipapp."""
    if name not in (".vimrc", "sysnest/zshrc", "sysnest/omz.zsh"):
        raise Error("未知的初始化模板。")
    root = Path(__file__).resolve().parents[1]
    if root.is_dir():
        return (root / name).read_bytes()
    with zipfile.ZipFile(root) as archive:
        return archive.read(name)


def fetch(repo):
    """Fetch only on an explicit operator request. The checksum is not a signature."""
    from urllib.request import HTTPRedirectHandler, build_opener
    if not REPOSITORY.fullmatch(repo):
        raise Error("缺少发行仓库，选择本地发行文件即可升级。")

    class GithubRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            from urllib.parse import urlparse
            url = urlparse(newurl)
            if url.scheme != "https" or url.hostname not in {
                    "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"}:
                raise Error("拒绝跳转到非 GitHub 下载地址。")
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    opener = build_opener(GithubRedirect())
    base = f"https://github.com/{repo}/releases/latest/download/sysnest.pyz"
    with opener.open(base + ".sha256", timeout=30) as res:
        expected = res.read(256).decode("ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{64}  sysnest\.pyz", expected):
        raise Error("校验文件格式无效。")
    with opener.open(base, timeout=45) as res:
        data = res.read(2_000_001)
    if digest(data) != expected[:64] or inspect(data)["repository"] != repo:
        raise Error("发行包校验失败。")
    return data
