# SPDX-License-Identifier: GPL-3.0-only
"""Repository updates, non-blocking menu notifications and opt-in signed upgrades."""
import base64
from contextlib import contextmanager
from datetime import datetime
import fcntl
from http.client import HTTPException
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.error import HTTPError

from . import VERSION, bundle, manager, schedule
from .common import BIN, PYTHON, Busy, Error, display, language, read, tr, write

OPENSSL = "/usr/bin/openssl"
DAY = 86400
DEFAULT_TIME = "03:15"


def public_key(data):
    if not os.access(OPENSSL, os.X_OK):
        raise Error("Install openssl to verify signatures.", "请先安装 openssl 以验证签名。")
    if not data.startswith(b"-----BEGIN PUBLIC KEY-----") or len(data) > 16384:
        raise Error("Provide a trusted PEM public key, never a private key.", "请提供可信 PEM 公钥，切勿使用私钥。")
    result = subprocess.run([OPENSSL, "pkey", "-pubin", "-pubout"], input=data, capture_output=True, timeout=10)
    if result.returncode or not result.stdout:
        raise Error("Invalid update public key.", "更新公钥无效。")
    return result.stdout.decode("ascii")


def verify_signature(data, signature, key):
    pem = public_key(key.encode("ascii"))
    if not 1 <= len(signature) <= 4096:
        raise Error("Missing or oversized signature.", "缺少签名或签名文件过大。")
    with tempfile.TemporaryDirectory(prefix="sysnest-verify-") as tmp:
        path = Path(tmp)
        (path / "key.pem").write_text(pem, encoding="ascii")
        (path / "signature").write_bytes(signature)
        result = subprocess.run([OPENSSL, "dgst", "-sha256", "-verify", path / "key.pem",
                                 "-signature", path / "signature"], input=data, capture_output=True, timeout=15)
    if result.returncode:
        raise Error("Signature verification failed. Kept the installed version.", "签名验证失败，保留已安装版本。")


def origin():
    path = manager.MANIFEST if manager.MANIFEST.exists() else manager.command_record()
    return read(path, {"version": VERSION, "repository": ""})


def download(repo, path, limit, timeout=8):
    opener = bundle.github(repo)
    url = (f"https://raw.githubusercontent.com/{repo}/master/{path}" if path
           else f"https://codeload.github.com/{repo}/zip/refs/heads/master")
    try:
        with opener.open(url, timeout=timeout) as res:
            raw = res.read(limit + 1)
    except HTTPError as exc:
        exc.close()
        if exc.code == 404:
            raise Error("Cannot find the master branch or file. Check the repository.",
                        "未找到 master 分支或所需文件，请核对仓库。") from exc
        raise Error(f"GitHub returned HTTP {exc.code}.", f"GitHub 请求失败，HTTP {exc.code}。") from exc
    except (OSError, HTTPException) as exc:
        raise Error("Cannot reach GitHub. Current version kept.", "无法连接 GitHub，保留当前版本。") from exc
    if not raw or len(raw) > limit:
        raise Error("Empty or oversized GitHub download.", "GitHub 下载内容为空或过大。")
    return raw


def latest(repo):
    raw = download(repo, "install.sh", 65536)
    info = bundle.parse_installer(raw.decode("utf-8", "replace"))
    return dict(info, repository=repo, at=int(time.time()))


def changelog(repo):
    raw = download(repo, "CHANGELOG.md", 512000).decode("utf-8", "replace")
    section = re.split(r"^## ", raw, maxsplit=2, flags=re.M)
    text = section[1] if len(section) > 1 else section[0]
    zh, separator, en = text.partition("\n### English\n")
    if separator:
        text = en if language() == "en" else zh
    return "".join(c for c in text[:12000] if c.isprintable() or c == "\n").strip()


def verify_source(info, key):
    if not info.get("signature"):
        raise Error("Unsigned repository update. Kept the installed version.",
                    "仓库更新未签名，保留已安装版本。")
    content = bundle.signed_content(info["repository"], info)
    verify_signature(content, base64.b64decode(info["signature"], validate=True), key)


def fetch(info, key=None):
    """Bind the archive to the reviewed record, even if master changes during download."""
    if key:
        verify_source(info, key)
    repo = info["repository"]
    return bundle.from_archive(download(repo, None, 4_000_000, 60), repo, info)


def newer(info, current):
    if (bundle.order(info) == bundle.order(current) and current.get("source_sha256")
            and info.get("source_sha256") != current["source_sha256"]):
        raise Error("Different source at the same revision. Kept the installed version.",
                    "同一修订号对应不同源码，保留已安装版本。")
    return bundle.order(info) > bundle.order(current)


def cache_path():
    if os.getuid() == 0:
        return schedule.ROOT / "release.json"
    return Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache") / "sysnest/release.json"


def cached(repo):
    records = []
    for path in {cache_path(), schedule.ROOT / "release.json"}:
        try:
            item = read(path, {})
            if (item.get("repository") == repo and type(item.get("at")) is int
                    and 0 <= item["at"] <= time.time() + 300):
                bundle.update_fields(item)
                records.append(item)
        except (Error, OSError, ValueError, KeyError, AttributeError):
            continue
    return max(records, key=lambda item: item["at"], default={})


def check(repo):
    try:
        info = latest(repo)
    except Error:
        # Keep the last successful result. Do not retry on every menu launch offline.
        save_cache(cache_path().with_name("attempt.json"), {"repository": repo, "at": int(time.time())})
        raise
    save_cache(cache_path(), info)
    return info


def save_cache(path, info):
    try:
        if os.getuid() == 0:
            schedule.ensure_dir(path.parent)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
        write(path, info)
    except (OSError, Error):
        pass  # A read-only cache must not prevent an explicit version check.


def show(info, current, notes=False):
    available = newer(info, current)
    print(tr("  Installed", "  已安装"), bundle.label(current), "   master", bundle.label(info))
    if available:
        print(tr("  Update available.", "  有更新可用。"))
        if not info.get("signature"):
            print(tr("  Unsigned. Automatic installation will skip this revision.",
                     "  本次更新未签名，自动安装将跳过此修订。"))
    elif bundle.order(info) < bundle.order(current):
        print(tr("  Installed version is newer. Keeping it.", "  已安装版本较新，保持不变。"))
    else:
        print(tr("  Already up to date.", "  已是最新版本。"))
    if notes:
        print(display(changelog(info["repository"])) or tr("No update notes.", "暂无更新说明。"))
    sys.stdout.flush()
    return available


def preferences():
    return {"check": True, "auto": False, "time": DEFAULT_TIME, **schedule.settings("self")}


def status():
    old = origin()
    cfg = preferences()
    repo = old["repository"]
    print(f"  SysNest {bundle.label(old)}    " +
          (display(repo) + " @ master" if repo else tr("Local only", "本地安装，未绑定仓库")))
    if not repo:
        return
    if not cfg["check"]:
        print(tr("  Automatic checks off", "  自动检查已关闭"))
    elif schedule.running("self"):
        print(tr("  Daily check", "  每天检查"), cfg["time"])
    else:
        print(tr("  Check on menu launch (once per day)", "  打开菜单时检查（每天最多一次）"))
    print(tr("  Automatic install enabled (signed only)", "  自动安装已开启（仅签名版本）")
          if cfg["auto"] else tr("  Automatic install off", "  自动安装已关闭"))
    if cfg.get("key") and not cfg["auto"]:
        print(tr("  Manual updates still require a trusted signature.", "  手动更新仍需通过签名验证。"))
    info = cached(repo)
    if info:
        print(tr("  Last checked", "  上次检查"), datetime.fromtimestamp(info["at"]).strftime("%Y-%m-%d %H:%M"),
              "  master", bundle.label(info))


def notify(*, start=False):
    """Never block the interactive menu on a network call, or execute cached data."""
    if Path(sys.argv[0]).resolve() != BIN:
        return
    try:
        old = origin()
        repo = old["repository"]
        if not repo or not preferences()["check"]:
            return
        info = cached(repo)
        if not start and info and newer(info, old):
            print(tr("  [!] SysNest update", "  [!] SysNest 有更新"), bundle.label(info), " [V]")
        if start and not 0 <= time.time() - info.get("at", 0) < DAY:
            attempt = read(cache_path().with_name("attempt.json"), {})
            if attempt.get("repository") == repo and 0 <= time.time() - attempt["at"] < DAY:
                return
            if not schedule.running("self"):
                # Never let a TLS request outlive the Python interpreter in a daemon thread.
                return subprocess.Popen([PYTHON, "-IB", BIN, "upgrade", "--check"],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True)
    except (Error, OSError, KeyError, TypeError, ValueError, AttributeError, subprocess.SubprocessError):
        pass


@contextmanager
def menu_session():
    """Defer unattended replacements while a menu can still load code from the installed zipapp."""
    if Path(sys.argv[0]).resolve() != BIN:
        yield
        return
    with BIN.open("rb") as entry:
        fcntl.flock(entry, fcntl.LOCK_SH)
        checker = notify(start=True)
        try:
            yield
        finally:
            if checker is not None:
                if checker.poll() is None:
                    checker.terminate()
                checker.wait()


def configure(kind, enabled, key=None):
    old = schedule.installation()
    cfg = preferences()
    if enabled and not old["repository"]:
        raise Error("Unbound installation. Use the official installer or a repository-bound package.",
                    "未绑定更新仓库，请使用官方安装器或绑定仓库的安装包。")
    if kind == "auto":
        if enabled:
            if not schedule.systemd():
                raise Error("Automatic installation needs systemd.", "自动安装需要 systemd。")
            cfg["key"] = public_key((key or cfg.get("key", "")).encode("ascii"))
            cfg["check"] = True
        cfg["auto"] = enabled
    elif kind == "check":
        if not enabled and cfg["auto"]:
            raise Error("Turn off automatic installation first.", "请先关闭 SysNest 自动安装。")
        cfg["check"] = enabled
    else:
        raise Error("Unknown update preference.", "更新选项无效。")
    with schedule.change("self", cfg, active=cfg["check"] and schedule.systemd()):
        pass


def initial_timer(meta):
    """A standalone install must still work on minimal images without systemd."""
    if meta.get("repository") and schedule.systemd() and not schedule.state_file("self").exists():
        try:
            configure("check", True)
        except (Error, OSError, subprocess.SubprocessError) as exc:
            print(tr("Daily timer unavailable. Will check on menu launch.",
                     "每日定时器不可用，改为打开菜单时检查。"), display(exc))


def daily():
    old = schedule.installation()
    record, _ = schedule.checked("self")
    cfg = record.get("settings", {})
    if not cfg.get("check"):
        return
    info = check(old["repository"])
    if not show(info, old) or not cfg.get("auto"):
        return
    if not cfg.get("key"):
        raise Error("Missing trusted update key.", "缺少可信更新公钥。")
    data = fetch(info, cfg["key"])
    with BIN.open("rb") as entry:
        try:
            fcntl.flock(entry, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Busy("Menu in use. Retry later.", "菜单使用中，稍后重试。") from exc
        if apply(data):
            print(tr("Installed SysNest", "已安装 SysNest"), bundle.label(info))


def apply(data):
    changed = manager.upgrade(data) if manager.MANIFEST.exists() else manager.install_command(data)
    if changed:
        initial_timer(schedule.installation())
    return changed


def rollback():
    schedule.installation()
    saved = manager.previous()
    legacy = not saved.get("supports_updates")
    if legacy and schedule.state_file("apt").exists():
        raise Error("The previous version cannot manage APT. Run sysnest apt restore before rolling back.",
                    "上一版不支持管理 APT，请先执行 sysnest apt restore，再回退。")
    if legacy:
        schedule.checked("self")
    cfg = preferences()
    if cfg["auto"]:
        configure("auto", False)
    try:
        version = manager.rollback()
    except BaseException:
        if cfg["auto"]:
            configure("auto", True)
        raise
    if legacy:
        remove()
    print(tr(f"Restored SysNest {version}. Automatic installation paused.",
             f"已回退到 SysNest {version}，自动安装已暂停。"))


def remove():
    if schedule.state_file("self").exists():
        with schedule.change("self", {}, active=False):
            pass
    for name in ("release.json", "attempt.json"):
        cache = schedule.ROOT / name
        if cache.exists():
            schedule.trusted(schedule.ROOT, directory=True)
            schedule.trusted(cache)
            cache.unlink()
    manager.clean_empty((schedule.ROOT,))
