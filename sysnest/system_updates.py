# SPDX-License-Identifier: GPL-3.0-only
"""System packages only. The two desktop apps have their own idle checks."""
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

from . import apt, provision, schedule
from .common import PACKAGE, Busy, Error, display, run, tr, trusted

POLICY = Path("/etc/apt/apt.conf.d/99zz-sysnest")
DEFAULTS = POLICY.with_name("20auto-upgrades")
UPDATER = Path("/usr/bin/unattended-upgrade")
APT_CONFIG = "/usr/bin/apt-config"
MODES = ("security", "regular")
DEFAULT_TIME = "04:30"
EXCLUDED = (*PACKAGE.values(), "antigravity-ide")
DISABLED = ("Automatic-Reboot", "Remove-Unused-Dependencies", "Remove-New-Unused-Dependencies",
            "Remove-Unused-Kernel-Packages")


def origins(mode, release=None):
    if release is None:
        release = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
    system, name = (release.get(key, "").strip('"') for key in ("ID", "VERSION_CODENAME"))
    if system not in ("debian", "ubuntu") or not re.fullmatch("[a-z][a-z0-9-]*", name) or mode not in MODES:
        raise Error("Cannot determine trusted distribution update sources.", "无法确定可信的发行版更新来源。")
    if system == "debian":
        sources = [f"origin=Debian,codename={name}{suffix},label=Debian-Security" for suffix in ("", "-security")]
        if mode == "regular":
            sources.extend(f"origin=Debian,codename={name}{suffix},label=Debian" for suffix in ("", "-updates"))
    else:
        sources = [f"origin=Ubuntu,archive={name}-security,label=Ubuntu"]
        if mode == "regular":
            sources.extend(f"origin=Ubuntu,archive={name}{suffix},label=Ubuntu" for suffix in ("", "-updates"))
    return sources


def policy(mode):
    # Suppress only the distro's periodic installer while our schedule owns
    # the job. Keep apt-daily, administrator exclusions and APT sources intact.
    lines = ['// Managed by SysNest', 'APT::Periodic::Unattended-Upgrade "0";']
    if mode in MODES:
        lines += ["#clear Unattended-Upgrade::Allowed-Origins;", "#clear Unattended-Upgrade::Origins-Pattern;"]
        lines += [f'Unattended-Upgrade::Origins-Pattern:: "{src}";' for src in origins(mode)]
        lines += [f'Unattended-Upgrade::Package-Blacklist:: "^{package}$";' for package in EXCLUDED]
        lines += [f'Unattended-Upgrade::{key} "false";' for key in DISABLED]
    elif mode != "off":
        raise Error("Unknown APT update scope.", "未知 APT 更新范围。")
    return ("\n".join(lines) + "\n").encode()


def effective():
    values = {}
    for line in run([APT_CONFIG, "dump"]).splitlines():
        match = re.fullmatch(r'([^ ]+) "(.*)";', line)
        if match and match[2]:
            values.setdefault(match[1].lower(), []).append(match[2])
    return values


def validate(mode):
    cfg = effective()
    valid = cfg.get("apt::periodic::unattended-upgrade") == ["0"]
    if mode in MODES:
        prefix = "unattended-upgrade::"
        blacklist = cfg.get(prefix + "package-blacklist::", [])
        valid &= (cfg.get(prefix + "origins-pattern::") == origins(mode)
                  and not cfg.get(prefix + "allowed-origins::")
                  and all(f"^{app}$" in blacklist for app in EXCLUDED)
                  and all(cfg.get(prefix + key.lower()) == ["false"] for key in DISABLED))
    if not valid:
        raise Error("Another APT setting overrides the requested policy. Review apt-config dump.",
                    "其他 APT 配置覆盖了所选策略。请检查 apt-config dump。")


def dependencies():
    if UPDATER.is_file():
        return
    # On first install the distro may generate 20auto-upgrades, enabling a
    # second schedule. Do not leave that new switch behind after restoration.
    existed = os.path.lexists(DEFAULTS)
    try:
        run([apt.APT_GET, "-o", "APT::Update::Error-Mode=any", "update"], timeout=600, capture=False)
        run([apt.APT_GET, "-y", "--no-remove", "--no-upgrade", "--no-install-recommends",
             "-o", "Dpkg::Options::=--force-confold", "install", "unattended-upgrades"],
            timeout=None, capture=False, env={**os.environ, "DEBIAN_FRONTEND": "noninteractive"})
    finally:
        if not existed and os.path.lexists(DEFAULTS):
            trusted(DEFAULTS)
            if DEFAULTS.read_text().splitlines() == ['APT::Periodic::Update-Package-Lists "1";',
                                                     'APT::Periodic::Unattended-Upgrade "1";']:
                DEFAULTS.unlink()
    if not UPDATER.is_file():
        raise Error("Install unattended-upgrades first.", "请先安装 unattended-upgrades。")


def configure(action, at=None):
    if action != "restore":
        provision.check_platform()
    if at is not None:
        schedule.clock(at)
    record, _ = schedule.checked("apt", (POLICY,))
    old = record.get("settings", {})
    if action == "restore":
        if old:
            with schedule.change("apt", {}, active=False, extra={POLICY: None}):
                pass
        print(tr("Original APT policy restored.", "已恢复系统原有的 APT 更新策略。"))
        return
    if action == "time":
        if not at or old.get("mode") not in MODES:
            raise Error("Enable security or regular updates before setting the time.", "请先开启安全或常规更新，再设置时间。")
        action = old["mode"]
    config = {"mode": action, "time": at or old.get("time", DEFAULT_TIME)}
    with schedule.change("apt", config, active=action in MODES, extra={POLICY: policy(action)}):
        if action in MODES:
            dependencies()
        validate(action)
    status()


def status():
    cfg = schedule.settings("apt")
    mode = cfg.get("mode")
    if mode:
        try:
            schedule.checked("apt", (POLICY,))
            validate(mode)
        except (Error, OSError, subprocess.SubprocessError) as exc:
            print(tr("  Cannot verify the active policy.", "  无法核实生效中的策略。"), display(exc))
            return
    if mode in MODES:
        label = tr("Security only", "仅安全更新") if mode == "security" else tr("Security and regular", "安全及常规更新")
        print(tr("  System updates", "  系统更新"), label, tr("  Daily", "  每天"), cfg["time"])
        print(tr("  Timer active", "  定时器运行中") if schedule.running("apt")
              else tr("  Timer inactive", "  定时器未运行"))
        print(tr("  Automatic reboot and package cleanup disabled.", "  不自动重启系统，不自动清理软件包。"))
    elif mode == "off":
        print(tr("  Automatic system package installation disabled.", "  已关闭系统软件包自动安装。"))
    else:
        cfg = effective()
        interval = cfg.get("apt::periodic::unattended-upgrade", ["0"])[0]
        if cfg.get("apt::periodic::enable") == ["0"] or not UPDATER.is_file():
            interval = "0"
        print(tr("  Original APT policy. Install interval in days (0 = off)", "  沿用原 APT 策略。自动安装间隔（天，0 表示关闭）"),
              display(interval))


def daily():
    schedule.installation()
    record, _ = schedule.checked("apt", (POLICY,))
    mode = record.get("settings", {}).get("mode")
    if mode not in MODES:
        return
    validate(mode)
    from .guard import package_manager_busy
    if package_manager_busy():
        raise Busy("APT is busy. Retry later.", "APT 正忙，稍后重试。")
    env = {**os.environ, "DEBIAN_FRONTEND": "noninteractive"}
    try:
        run([apt.APT_GET, "-o", "APT::Update::Error-Mode=any", "-o", "DPkg::Lock::Timeout=60", "update"],
            timeout=900, capture=False, env=env)
        validate(mode)
        run([UPDATER, "--verbose"], timeout=None, capture=False, env=env)
    except subprocess.CalledProcessError as exc:
        if package_manager_busy():
            raise Busy("APT is busy. Retry later.", "APT 正忙，稍后重试。") from exc
        raise


def manual(apply, confirm):
    """Preview all configured APT sources. A pin keeps app updates independent."""
    provision.check_platform()
    print(tr("Checking configured APT sources, including third-party sources. Skipping managed desktop apps.",
             "检查已配置的 APT 源（包括第三方源），跳过单独管理的桌面应用。"), flush=True)
    run([apt.APT_GET, "-o", "APT::Update::Error-Mode=any", "update"], timeout=900, capture=False)
    # Retain local pins as well as preferences.d. Never mutate /etc for a one-off update.
    path = run([APT_CONFIG, "shell", "P", "Dir::Etc::preferences/f"]).strip()
    preferences = Path(shlex.split(path)[0].removeprefix("P=")) if path else Path("/etc/apt/preferences")
    pins = preferences.read_bytes() if preferences.is_file() else b""
    with tempfile.TemporaryDirectory(prefix="sysnest-pins-", dir="/run") as tmp:
        pin = Path(tmp) / "preferences"
        pin.write_bytes(("Package: " + " ".join(EXCLUDED) + "\nPin: version *\nPin-Priority: -1\n\n").encode() + pins)
        args = [apt.APT_GET, "--no-remove", "-o", f"Dir::Etc::preferences={pin}"]

        def preview():
            text = run([*args, "-s", "upgrade"], timeout=180)
            changes = [line for line in text.splitlines() if line.startswith(("Inst ", "Remv ", "Purg "))]
            if any(not line.startswith("Inst ") or line.split()[1].split(":")[0] in EXCLUDED for line in changes):
                raise Error("Unsafe update plan. No packages installed.", "升级计划涉及删除或受管应用，已停止。")
            return changes

        changes = preview()
        if not changes:
            print(tr("No eligible upgrades.", "没有可升级的软件包。"))
            return 0
        print(tr(f"Planned upgrades: {len(changes)}", f"计划升级 {len(changes)} 个软件包"))
        print(display("\n".join(changes)))
        if not apply:
            return 0
        if not confirm(("Apply this plan? Services may restart.", "执行以上升级计划？部分服务可能重启。")):
            return 1
        if preview() != changes:
            raise Error("APT plan changed. Check again.", "APT 计划已变化，请重新检查。")
        subprocess.run([*args, "upgrade"], check=True)
        return 0


def logs():
    path = Path("/var/log/unattended-upgrades/unattended-upgrades.log")
    if path.is_file():
        print(display(run(["/usr/bin/tail", "-n", "30", path])))
    if schedule.systemd():
        return subprocess.run(["/usr/bin/journalctl", "-u", schedule.units("apt")[0].name,
                               "--no-pager", "-n", "30"]).returncode
    if not path.is_file():
        print(tr("No update logs yet.", "尚无更新日志。"))
    return 0
