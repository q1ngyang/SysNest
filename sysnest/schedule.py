# SPDX-License-Identifier: GPL-3.0-only
"""Own separate daily jobs without taking over a distribution or app timer."""
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess

from . import bundle, manager
from .common import BIN, PYTHON, SYSTEMCTL, UNITS, Error, ensure_dir, read, run, trusted, write

ROOT = Path("/var/lib/sysnest-updates")


def systemd():
    return Path("/run/systemd/system").is_dir() and Path("/proc/1/comm").read_text().strip() == "systemd"


def installation():
    return manager.verify() if manager.MANIFEST.exists() else manager.verify_command()


def clock(value):
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise Error("Use 24-hour local time, e.g. 04:30.", "请使用 24 小时制本地时间，如 04:30。")
    return value


def units(job):
    if job not in ("self", "apt"):
        raise Error("Unknown timer.", "未知定时器。")
    service = UNITS / f"sysnest-{job}.service"
    return service, service.with_suffix(".timer")


def templates(job, at):
    service, timer = units(job)
    return {service: f"""[Unit]
Description=SysNest {job} updates
After=network-online.target
ConditionPathExists={BIN}

[Service]
Type=exec
ExecStart={PYTHON} -IB {BIN} _manage daily {job}
TimeoutStartSec=infinity
RestartForceExitStatus=75
RestartSec=15min
UMask=0022
Nice=10
""".encode(), timer: f"""[Unit]
Description=Daily SysNest {job} updates

[Timer]
OnCalendar=*-*-* {clock(at)}:00
Persistent=true
AccuracySec=1min
Unit={service.name}

[Install]
WantedBy=timers.target
""".encode()}


def state_file(job):
    units(job)
    return ROOT / (job + ".json")


def settings(job):
    record = state_file(job)
    if not os.path.lexists(record):
        return {}
    return load_record(record, job)["settings"]


def load_record(path, job):
    saved = read(path)
    if (not isinstance(saved, dict) or saved.get("job") != job
            or not isinstance(saved.get("files"), dict) or not isinstance(saved.get("settings"), dict)):
        raise Error(f"Invalid schedule record {path}.", f"定时任务记录无效，已保留 {path}。")
    return saved


def state(timer, verb):
    result = subprocess.run([SYSTEMCTL, verb, timer.name], text=True, capture_output=True, timeout=15)
    return result.stdout.strip()


def running(job):
    return systemd() and state(units(job)[1], "is-active") == "active"


def checked(job, extra=()):
    """Check only fixed paths. Never use a path supplied by a state file."""
    record = state_file(job)
    if os.path.lexists(ROOT):
        trusted(ROOT, directory=True)
    saved = {}
    if os.path.lexists(record):
        trusted(record)
        saved = load_record(record, job)
    files = saved.get("files", {})
    found = {}
    for path in (*units(job), *extra):
        if os.path.lexists(path):
            trusted(path.parent, directory=True)
            trusted(path)
            found[path] = path.read_bytes()
    if {str(p): bundle.digest(data) for p, data in found.items()} != files:
        raise Error(f"Unknown, missing or modified {job} files. Existing settings kept.",
                    f"{job} 的配置文件未托管、缺失或已改动，保留现有设置。")
    return saved, found


@contextmanager
def change(job, config, *, active, extra=None):
    """Publish a group of files, validate it, then activate. Undo failed activation."""
    extra = extra or {}
    record = state_file(job)
    service, timer = units(job)
    saved, old = checked(job, extra)
    old_active = timer in old
    live = systemd()
    if active and not live:
        raise Error("Automatic installation requires systemd as PID 1. Manual actions are available.",
                    "自动安装需要 systemd 作为 PID 1，仍可手动操作。")
    if active and not old_active:
        for unit in (service, timer):
            if run([SYSTEMCTL, "show", "--property=FragmentPath", "--value", unit.name]).strip():
                raise Error(f"Existing system unit {unit.name}.", f"已有同名服务 {unit.name}。")
    files = templates(job, config["time"]) if active else {}
    files.update({p: data for p, data in extra.items() if data is not None})
    enable = live and (active or old_active)
    was_enabled = enable and state(timer, "is-enabled") == "enabled"
    was_running = enable and state(timer, "is-active") == "active"
    if not config and not saved:
        yield
        return
    ensure_dir(ROOT)
    for path in files:
        ensure_dir(path.parent)
    activating = False
    try:
        if live and old_active and not active:
            manager.systemctl("disable", "--now", timer.name)
        for path, data in files.items():
            write(path, data)
        for path in old.keys() - files.keys():
            path.unlink()
        if config:
            write(record, {"job": job, "settings": config,
                           "files": {str(p): bundle.digest(data) for p, data in files.items()}})
        else:
            record.unlink()
        yield
        if enable:
            manager.systemctl("daemon-reload")
            if active:
                activating = True
                manager.systemctl("enable", timer.name)
                manager.systemctl("restart", timer.name)
    except BaseException:
        if activating and not was_enabled:
            try:
                subprocess.run([SYSTEMCTL, "disable", "--now", timer.name], check=False, timeout=30)
            except (OSError, subprocess.SubprocessError):
                pass  # Even a failed service manager must not prevent file restoration.
        for path in files.keys() - old.keys():
            path.unlink(missing_ok=True)
        for path, data in old.items():
            write(path, data)
        if saved:
            write(record, saved)
        else:
            record.unlink(missing_ok=True)
        if enable:
            manager.systemctl("daemon-reload")
            if was_enabled:
                manager.systemctl("enable", timer.name)
            if old_active:
                manager.systemctl("restart" if was_running else "stop", timer.name)
        raise
