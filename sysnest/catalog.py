# SPDX-License-Identifier: GPL-3.0-only
"""Read-only app information. A preview is never input to a privileged installer."""
from dataclasses import dataclass
import gzip
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError
from urllib.request import build_opener

from . import VERSION, apt, bundle, extras
from .common import (APPS, CHAT, LABEL as DESKTOP, PACKAGE, REPOS, SUITES,
                     Error, display, run, tr)

NAMES = {**DESKTOP, "ide": "Antigravity IDE", "codex": "Codex CLI",
         "agy": "Antigravity CLI", "omz": "Oh My Zsh"}
OMZ_API = "https://api.github.com/repos/ohmyzsh/ohmyzsh/commits/master"
CODEX_API = "https://releases.openai.com/codex/channels/latest"
NPM_API = "https://registry.npmjs.org/@openai%2fcodex/latest"


@dataclass(frozen=True)
class Local:
    version: str
    source: str
    path: Path = None
    blocked: tuple = ()
    launcher: Path = None


def metadata(url, limit=2_000_000):
    try:
        opener = build_opener(extras.NoRedirect())
        opener.addheaders = [("User-Agent", f"SysNest/{VERSION}")]
        with opener.open(url, timeout=5) as response:
            raw = response.read(limit + 1)
        if len(raw) <= limit:
            return raw
    except (OSError, HTTPException) as exc:
        if isinstance(exc, HTTPError):
            exc.close()
        raise Error("Could not contact the publisher.", "无法访问官方版本服务。") from exc
    raise Error("Version data is too large.", "版本信息过大。")


def desktop(app):
    if not apt.present(app):
        return Local("", "APT")
    data = run(["/usr/bin/dpkg-query", "-W", "-f=${Status}\n${Version}", PACKAGE[app]]).splitlines()
    if len(data) != 2:
        raise Error("Cannot read package status.", "无法读取软件包状态。")
    blocked = ()
    if data[0] == "hold ok installed":
        blocked = ("Package on hold. Resolve the hold in APT first.", "软件包已锁定，请先在 APT 中解除锁定。")
    elif data[0] != "install ok installed":
        blocked = ("Check the unfinished dpkg operation.", "请先处理未完成的 dpkg 事务。")
    return Local(data[1], "APT", apt.EXECUTABLES[app][0], blocked)


def newer(app, latest, old):
    if not old:
        return True
    if app in APPS:
        result = subprocess.run(["/usr/bin/dpkg", "--compare-versions", latest, "gt", old], timeout=4)
        if result.returncode not in (0, 1):
            result.check_returncode()
        return result.returncode == 0
    if app == "omz":
        return latest != old
    if app == "ide" and "-" in old:
        return extras.build_number(latest) > extras.build_number(old)
    return bundle.version(latest.split("-")[0]) > bundle.version(old)


def desktop_latest(app):
    # Google publishes plain Packages. ChatGPT also publishes Packages.gz.
    arch = apt.architecture()
    base = f"{REPOS[app]}/dists/{SUITES[app]}/main/binary-{arch}/Packages"
    raw = metadata(base + (".gz" if app == CHAT else ""))
    if app == CHAT:
        from io import BytesIO
        try:
            with gzip.GzipFile(fileobj=BytesIO(raw)) as stream:
                raw = stream.read(4_000_001)
        except (EOFError, OSError) as exc:
            raise Error("Invalid package index.", "软件包索引损坏。") from exc
    if len(raw) > 4_000_000:
        raise Error("Package index too large.", "软件包索引过大。")
    best = ""
    for record in raw.decode().split("\n\n"):
        fields = dict(re.findall(r"^(Package|Architecture|Version): ([^\n]+)$", record, re.M))
        version = fields.get("Version", "")
        if (fields.get("Package") == PACKAGE[app] and fields.get("Architecture") == arch
                and re.fullmatch(r"[0-9][A-Za-z0-9.+:~-]{0,100}", version)
                and newer(app, version, best)):
            best = version
    if not best:
        raise Error("No matching package in the vendor index.", "官方索引中没有匹配的软件包。")
    return best


def latest(app, source):
    from . import cli_tools
    if app in APPS:
        return desktop_latest(app)
    if app == "ide":
        return extras.latest_ide(metadata(extras.IDE_PAGE, 4_000_000).decode(), extras.ide_arch())[0]
    if app == "omz":
        data = json.loads(metadata(OMZ_API))
        if isinstance(data, dict) and re.fullmatch("[a-f0-9]{40}", str(data.get("sha"))):
            return data["sha"]
        raise Error("Invalid upstream revision.", "上游返回的提交编号无效。")
    if source == "npm":
        data = json.loads(metadata(NPM_API))
        if not isinstance(data, dict) or data.get("name") != "@openai/codex":
            raise Error("Unexpected npm package.", "npm 软件包名称异常。")
        bundle.version(data.get("version"))
        return data["version"]
    if app == "codex" and source != "SysNest":
        try:
            data = json.loads(metadata(CODEX_API))
            tag = data.get("tag_name") if isinstance(data, dict) else None
            if isinstance(tag, str) and tag.startswith("rust-v"):
                bundle.version(tag[6:])
                return tag[6:]
        except (Error, ValueError):
            pass  # Same GitHub fallback as the standalone installer.
    return cli_tools.latest(app).version


def detect(app, scope="auto"):
    if app in APPS:
        return desktop(app)
    if app == "ide":
        return extras.ide_local()
    if app == "omz":
        from .omz import local
        return local(scope)
    from .native import local
    return local(app, scope)


def describe(app, info, *, latest=None):
    fallback = tr("Unknown", "未识别") if info.blocked else tr("Not installed", "未安装")
    versions = tr("  Installed   ", "  已装版本  ") + (display(short(app, info.version)) if info.version else fallback)
    if latest is not None:
        versions += tr("    Latest  ", "    最新版本  ") + (short(app, latest) if latest else tr("Unavailable", "查询失败"))
    print(versions)
    print(tr("  Source     ", "  安装来源 "), info.source)
    if info.path and (latest is None or info.blocked or (info.version and not info.launcher)):
        print(tr("  Path       ", "  安装路径 "), display(info.path))
    if info.launcher and (latest is not None or info.launcher != info.path):
        print(tr("  Launcher   ", "  启动路径 "), display(info.launcher))
    if info.blocked:
        print(" ", tr(*info.blocked))


def short(app, version):
    return version[:12] if app == "omz" else version


def backup_path(path):
    import time
    return path.with_name(path.name + ".sysnest-backup-" + str(time.time_ns()))


def require_account():
    home = Path.home()
    if not home.is_absolute() or home.stat().st_uid != os.getuid():
        raise Error("Run from the target account with its own HOME.", "请用目标账号及其本人的主目录运行。")
    return home
