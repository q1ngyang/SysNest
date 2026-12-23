# SPDX-License-Identifier: GPL-3.0-only
"""Shared policy and paths. Only root writes configuration and deployment files."""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import tempfile

NAME = "sysnest"
BIN = Path("/usr/local/bin") / NAME
CONFIG = Path("/etc") / NAME / "config.json"
MANIFEST = CONFIG.with_name("manifest.json")
STATE = Path("/var/lib") / NAME
UNITS = Path("/etc/systemd/system")
SERVICE = UNITS / (NAME + "-update.service")
TIMER = SERVICE.with_suffix(".timer")
MANUAL = SERVICE.stem + "-manual"
PYTHON = "/usr/bin/python3"
SYSTEMCTL = "/usr/bin/systemctl"
ROOT_PATH = "/usr/sbin:/usr/bin:/sbin:/bin"
SOURCE = Path("/etc/apt/sources.list.d/chatgpt.sources")
KEY = Path("/usr/share/keyrings/chatgpt-archive-keyring.gpg")
REPO = "https://persistent.oaistatic.com/codex-app-prod/linux/deb"
APP = Path("/usr/lib/chatgpt/ChatGPT")
CLI = APP.parent / "resources/codex"


CHAT = "chatgpt"
AG = "antigravity"
APPS = (CHAT, AG)
CHOICES = (*APPS, "all")
LABEL = {CHAT: "ChatGPT", AG: "Antigravity App"}
PACKAGE = {CHAT: "chatgpt", AG: "antigravity-app"}
SOURCES = {CHAT: SOURCE, AG: Path("/etc/apt/sources.list.d/antigravity-app.list")}
KEYS = {CHAT: KEY, AG: Path("/etc/apt/keyrings/antigravity-repo-key.gpg")}
REPOS = {CHAT: REPO, AG: "https://us-central1-apt.pkg.dev/projects/antigravity-auto-updater-dev"}
SUITES = {CHAT: "stable", AG: "antigravity-app-debian"}
AG_EXE = Path("/opt/Antigravity/antigravity-app")
EXECUTABLES = {CHAT: (APP, CLI), AG: (AG_EXE, AG_EXE.parent / "resources/bin/language_server")}


class Error(RuntimeError):
    """Expected operator-facing error."""


class Busy(Error):
    pass


def targets(choice):
    if choice not in CHOICES:
        raise Error("请选择 ChatGPT、Antigravity App 或两者。")
    return APPS if choice == "all" else (choice,)


def managed(cfg):
    return targets(cfg.get("apps"))


def run(argv, timeout=30, capture=True, **kwargs):
    # No shell or input inherited by non-interactive workers.
    return subprocess.run([str(a) for a in argv], stdin=subprocess.DEVNULL, check=True,
                          stdout=subprocess.PIPE if capture else None,
                          text=True, timeout=timeout, **kwargs).stdout


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if default is None:
            raise
        return default


def trusted(path, *, directory=False):
    import stat
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if st.st_uid != 0 or st.st_mode & 0o022 or not kind(st.st_mode):
        raise Error(f"拒绝使用非 root 所有、可被其他用户改写或类型异常的路径 {path}")


def ensure_dir(directory):
    """Never follow links or descend into a user-controlled directory as root."""
    if not directory.is_absolute() or ".." in directory.parts:
        raise Error("目录必须为绝对路径，且不能包含 ..")
    for path in [*reversed(directory.parents), directory]:
        path.mkdir(mode=0o755, exist_ok=True)
        trusted(path, directory=True)


def write(path, content, mode=0o644):
    """Replace one regular file atomically from the same directory."""
    if not isinstance(content, bytes):
        content = (json.dumps(content, indent=2, ensure_ascii=False) + "\n").encode()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".sysnest-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(content)
            os.fchmod(out.fileno(), mode)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextlib.contextmanager
def exclusive():
    # /run is root-owned. Avoid a writable /run/lock on shared hosts.
    path = Path("/run") / (NAME + ".lock")
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Busy("另一项检查或安装正在运行，请稍候再试。") from exc
        yield
    finally:
        os.close(fd)


def minutes(value):
    if not re.fullmatch(r"[0-9]{1,4}", str(value)) or not 1 <= int(value) <= 1440:
        raise Error("空闲时长须为 1 至 1440 的整数分钟。")
    return int(value)


def account(name):
    try:
        user = pwd.getpwnam(name)
    except KeyError as exc:
        raise Error(f"系统用户不存在 {name}") from exc
    if user.pw_uid == 0 or user.pw_gid == 0 or user.pw_dir in ("/", "/nonexistent") or not Path(user.pw_dir).is_dir():
        raise Error("请选择日常使用客户端的普通用户，不能使用 root。")
    return user


def load_config():
    trusted(CONFIG.parent, directory=True)
    trusted(CONFIG)
    cfg = read(CONFIG)
    if cfg.get("schema") != 1 or cfg.get("project") != NAME:
        raise Error("配置版本不兼容，请先检查配置。")
    user = account(cfg["user"])
    if (user.pw_uid, user.pw_gid, user.pw_dir) != (cfg["uid"], cfg["gid"], cfg["home"]):
        raise Error("配置中的用户、用户组或主目录已经改变，请重新配置。")
    minutes(cfg["idle_minutes"])
    managed(cfg)
    return cfg

# Public APT verification keyrings from the vendor Debian packages. Used only
# for initial downloads in a temporary, source-specific Signed-By scope.
# OpenAI chatgpt 26.1209.32027 and Google antigravity-app 2.43.0.
PUBLIC_KEYS = {
    CHAT: (
        "mQINBGpypFUBEACi1Vvzq9pIpA6lj7chbqELuxJtVuzUzxrasa6ZU0yF4yhq7jf83YkJRHwbezBKeQyzJ5lkX0Eh"
        "XS8aXxUhMAm3PFpAlwcInfKzmV7atJwvaxIw6RmdGYe9fBWKjTN/SmPIjtyxrTznZY97+TfD1AeGZpLaJ8fsnhrC"
        "+HkiN2TACiTocgpehFiP0OWK7mWZeTWnY2scpIYXP1Ro7nQv4KacmY4JacTQ7m/HM0Qej/3olhuEv2CwlMVWw57/"
        "oHhmTllfLDQOogFQyIVqaaR98y/Eu6cAabSfcsqAAZ2A8vfHYD27z28JvLO2PZEJd5ThlnX4Zqv0eIpZdBj//8Sl"
        "/MSqTshFZ1NDsRoqwdqw284X5MpnOJ4k4Sc2Se8tJxt/nCeibH3dJ504Fb1X/mnOqhCAQ6pVJz4RB5HRlFPSkxVP"
        "yag1v1m/7T4vie+OR4eqFQNz6mudrOoMmeVIfyL5fbe4cOr4fk/FyvEE2xMgkFatPqXn7vM9og+zremPCfwRAFpB"
        "PyX74VowFY7llcdaj/w8K5T8PzM14Hb3E4ZKizMluKmTvTq9WE1/eSQJLLQqXD5VmtmdUaC/VyE/1ZlIxcA1LWqv"
        "EQ327UXREvX/nHsrkKrl956WjzkiHFUTsD1NJ0dMfs+csOt8Furb5jZj+HsMmCm9jLdfz5b/4WKLPbvxIwARAQAB"
        "tBZDb2RleCBMaW51eCBSZXBvc2l0b3J5iQJRBBMBCgA7FiEEO/oOSui4zBai2bpoSjtKVmxGYOQFAmpypFUCGwMF"
        "CwkIBwICIgIGFQoJCAsCBBYCAwECHgcCF4AACgkQSjtKVmxGYORlCQ/9FyikZo8HQcJBP9E/oXVPds/fQnIFB2qJ"
        "R2z3DrfYEonNt/evSAySkPPq4/mEOjaI0pFlDDGSaps+FTcJFgoVRTasBIF7JJivvjW9ap8iWEbhhVLeIrFLbMLp"
        "UcTRntUx7R4fVMJ/1/cGn+NWZmNwS9ORorzSyCH0IAgCw1Xc3ZrjuMbFVjdToMC1TiXXCEmlYpQakmQ3Ay1cH0FH"
        "C2BBNn1MNVkJdPhpZIZCdhaMPHfYFpyopg8wFvZ5iIcvlbMgyuy8CPJVRWUcYy2dOhEOGnYJnXRPkE3E1hf8YOHN"
        "zRlduH896lT9qcEK2+fpLfrVGoc4zscLZ+Ey+Ko6iQRdVE1j67+wNR3hX8ukue574v1N/xxui575jumSE19lEj1s"
        "H4+P4gFHOtTbF0JhKKzLctbga0IAwTPKhnt3qzj1U5Yj/MZSuEVjrLhdRauOuFBXUclgyVf2w/lE85UUOdlcolls"
        "YA6Huq7xDamqf8SslZQGre3EI+lhpqJR1cOwDMUzzcl40uTyhrxXXd/bk4QSlhZbwHR25Pnt+ZMtWavlQWS0eDEV"
        "8djuXAURCmx5WOqAFB/TJe1mn5EvyWg4VFzrY/NVNOpzgY5+Xp7J28z7f637r712Eu9j4imVcdPigwS+jf/0f81i"
        "2o9b82Y26TN8+EtDLCY841MJ1lrjDrX/dno="
    ),
    AG: (
        "xsBNBGCRt7MBCADkYJHHQQoL6tKrW/LbmfR9ljz7ib2aWno4JO3VKQvLwjyUMPpq/SXXMOnx8jXwgWizpPxQYDRJ"
        "0SQXS9ULJ1hXRL/OgMnZAYvYDeV2jBnKsAIEdiG/e1qm8P4W9qpWJc+hNq7FOT13RzGWRx57SdLWSXo0KeY38r9l"
        "vjjOmT/cuOcmjwlDT9XYf/RSO+yJ/AsyMdAr+ZbDeQUd9HYJiPdI04lGaGM02MjDMnx+monc+y54t+Z+ry1WtQdz"
        "oQt9dHlIPlV1tR+xV5DHHsejCZxu9TWzzSlL5wfBBeEz7R/OIzivGJpWQdJzd+2QDXSRg9q2XYWP5ZVtSgjVVJjN"
        "lb6ZABEBAAHNVEFydGlmYWN0IFJlZ2lzdHJ5IFJlcG9zaXRvcnkgU2lnbmVyIDxhcnRpZmFjdC1yZWdpc3RyeS1y"
        "ZXBvc2l0b3J5LXNpZ25lckBnb29nbGUuY29tPsLAjgQTAQoAOBYhBDW6oLM+nrOW9ZyoOMC6XObcYxWjBQJgkbez"
        "AhsDBQsJCAcCBhUKCQgLAgQWAgMBAh4BAheAAAoJEMC6XObcYxWj+igIAMFh6DrAYMeq9sbZ1ZG6oAMrinUheGQb"
        "Eqe76nIDQNsZnhDwZ2wWqgVC7DgOMqlhQmOmzm7M6Nzmq2dvPwq3xC2OeI9fQyzjT72deBTzLP7PJok9PJFOMdLf"
        "ILSsUnmMsheQt4DUO0jYAX2KUuWOIXXJaZ319QyoRNBPYa5qz7qXS7wHLOY89IDqfHt6Aud8ER5zhyOyhytcYMea"
        "GC1g1IKWmgewnhEq02FantMJGlmmFi2eA0EPD02GC3742QGqRxLwjWsm5/TpyuU24EYKRGCRm7QdVIo3ugFSetKr"
        "n0byOxWGBvtu4fH8XWvZkRT+u+yzH1s5yFYBqc2JTrrJvRU="
    ),
}
