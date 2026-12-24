# SPDX-License-Identifier: GPL-3.0-only
"""Explicit, reversible host settings, serialized by the privileged CLI."""
import base64
import os
from pathlib import Path
import re
import socket
import stat
import subprocess

from .common import Error, display, ensure_dir, read, run, tr, trusted, write

STORE = Path("/var/lib/sysnest-settings")
SSH = Path("/etc/ssh/sshd_config")
SSHD = "/usr/sbin/sshd"
SSH_BLOCK = b"""
# BEGIN SysNest temporary root SSH
Match User root
    PermitRootLogin yes
    PasswordAuthentication yes
    PermitEmptyPasswords no
# END SysNest temporary root SSH
"""
BBR = Path("/etc/sysctl.d/99-sysnest-bbr.conf")
TCP = "net.ipv4.tcp_congestion_control"
AVAILABLE = "net.ipv4.tcp_available_congestion_control"
PROC_SYS = Path("/proc/sys")
HOSTNAME = Path("/etc/hostname")
HOSTS = Path("/etc/hosts")


def original(path):
    if not os.path.lexists(path):
        return None, 0o644
    trusted(path)
    return path.read_bytes(), stat.S_IMODE(path.stat().st_mode)


def put(path, data, mode):
    if data is None:
        path.unlink(missing_ok=True)
    else:
        write(path, data, mode)


def conflict(path):
    return Error(f"{path} has other changes. Stopping to preserve them.", f"{path} 存在其他改动，已停止以保留原配置。")


def ssh_effective():
    if not os.access(SSHD, os.X_OK):
        raise Error("Install openssh-server and start ssh first.", "请先安装 openssh-server 并启动 ssh。")
    run([SSHD, "-t", "-f", SSH])
    output = run([SSHD, "-T", "-f", SSH, "-C", "user=root,host=localhost,addr=127.0.0.1"])
    return dict(line.split(" ", 1) for line in output.splitlines() if " " in line)


def password_allowed(config):
    methods = config.get("authenticationmethods", "").split()
    return (config.get("permitrootlogin") == "yes" and config.get("passwordauthentication") == "yes"
            and config.get("permitemptypasswords") == "no"
            and ("any" in methods or "password" in methods))


def reload_ssh(enable):
    effective = ssh_effective()
    if enable and not password_allowed(effective):
        raise Error("SSH policy still blocks root password login. Check earlier Match rules and AuthenticationMethods.",
                    "已有 SSH 策略仍限制 root 密码登录，请检查前面的 Match 规则和 AuthenticationMethods。")
    if Path("/run/systemd/system").is_dir():
        run(["/usr/bin/systemctl", "reload", "ssh.service"])
    else:
        run(["/usr/sbin/service", "ssh", "reload"])


def pending(name):
    return STORE / (name + ".json")


def ssh_root(action):
    record = pending("ssh-root")
    cfg = ssh_effective()
    has_password = run(["/usr/bin/passwd", "-S", "root"]).split()[1] == "P"
    print(tr("Root policy (localhost)", "root 策略（本机来源）"), " ".join(
        f"{k}={cfg.get(k, '?')}" for k in ("permitrootlogin", "passwordauthentication", "authenticationmethods")))
    if not has_password:
        print(tr("Root has no usable password. Set one separately from a trusted console if required.",
                 "root 密码未设置或已锁定。如有需要，请从可信控制台自行设置。"))
    if action == "status":
        print(tr("Restore point available.", "存在可恢复的原配置。") if record.exists()
              else tr("No SysNest changes.", "SysNest 未接管此项。"))
        return
    ensure_dir(STORE)
    current, mode = original(SSH)
    if record.exists():
        trusted(record)
        old = base64.b64decode(read(record)["original"], validate=True)
        if current not in (old, old + SSH_BLOCK):
            raise conflict(SSH)
    elif action == "restore":
        raise Error("No saved SSH settings.", "没有可恢复的 SSH 配置。")
    else:
        if b"# BEGIN SysNest" in current:
            raise conflict(SSH)
        old = current
        if password_allowed(cfg) and has_password:
            print(tr("Root password login is already permitted by this policy.", "当前策略已经允许 root 密码登录。"))
            return
    enable = action == "enable"
    if enable:
        if not has_password:
            raise Error("Root password unavailable. No changes.", "root 密码不可用，未修改 SSH。")
        if not record.exists():
            write(record, {"original": base64.b64encode(old).decode()}, 0o600)
    # Keep Match out of sshd_config.d, where it would affect subsequent global directives.
    try:
        put(SSH, old + SSH_BLOCK if enable else old, mode)
        reload_ssh(enable)
    except BaseException:
        put(SSH, current, mode)
        reload_ssh(False)
        if current == old:
            record.unlink(missing_ok=True)
        raise
    if not enable:
        record.unlink()
    print(tr("SSH reloaded. Keep this connection open and test a second login.",
             "已重载 SSH。请保留当前连接，另开终端验证登录。"))


def sysctl(name, value=None):
    path = PROC_SYS.joinpath(*name.split("."))
    try:
        if value is None:
            return path.read_text().strip()
        path.write_text(value + "\n")
    except OSError as exc:
        raise Error(f"Cannot access {name}. Check host kernel and container permissions. {exc}",
                    f"无法访问 {name}，请检查宿主机内核和容器权限。{exc}") from exc
    if sysctl(name) != value:
        raise Error("Kernel rejected the congestion control setting.", "内核未应用拥塞控制设置。")


def container():
    if any(Path(p).exists() for p in ("/run/systemd/container", "/.dockerenv", "/run/.containerenv")):
        return True
    detect = "/usr/bin/systemd-detect-virt"
    return not os.access(detect, os.X_OK) or subprocess.run([detect, "--container", "--quiet"]).returncode != 1


def bbr(action):
    record = pending("bbr")
    current = sysctl(TCP)
    available = sysctl(AVAILABLE).split()
    print(tr("TCP congestion control", "TCP 拥塞控制"), display(current),
          tr("   Available", "   可用算法"), display(" ".join(available)))
    if action == "status":
        if record.exists():
            print(tr("Original algorithm", "原算法"), display(read(record)["algorithm"]))
        if "bbr" not in available:
            print(tr("BBR is unavailable. Containers need support from their host kernel.",
                     "目前无法使用 BBR。容器需由宿主机内核提供支持。"))
        return
    ensure_dir(STORE)
    ensure_dir(BBR.parent)
    enabled = (TCP + " = bbr\n").encode()
    data, mode = original(BBR)
    enable = action == "enable"
    if record.exists():
        trusted(record)
        old = read(record)["algorithm"]
        if data not in (enabled, None) or current not in (old, "bbr"):
            raise conflict(BBR)
    elif not enable:
        raise Error("No saved algorithm. Existing system policy kept.", "没有保存过原算法，保留系统现有策略。")
    elif data is not None:
        raise conflict(BBR)
    elif current == "bbr":
        print(tr("BBR is already active. Existing settings kept.", "BBR 已开启，保留现有设置。"))
        return
    else:
        old = current
    target = "bbr" if enable else old
    if target not in available:
        if enable and not container() and os.access("/usr/sbin/modprobe", os.X_OK):
            run(["/usr/sbin/modprobe", "tcp_bbr"])
        if target not in sysctl(AVAILABLE).split():
            raise Error(f"{target} unavailable. Check host kernel support.", f"无法使用 {target}，请检查宿主机内核支持。")
    created = not record.exists()
    if created:
        write(record, {"algorithm": old}, 0o600)
    try:
        if current != target:
            sysctl(TCP, target)
        put(BBR, enabled if enable else None, mode)
    except BaseException:
        if sysctl(TCP) != current:
            sysctl(TCP, current)
        if created:
            record.unlink(missing_ok=True)
        raise
    if not enable:
        record.unlink()
    print(tr("Default for new TCP connections", "新 TCP 连接的默认算法"), display(target))


def valid_hostname(name):
    return 0 < len(name) <= 64 and all(re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?", part)
                                      for part in name.split("."))


def local_hosts(data, old, new):
    # Preserve aliases, comments, external addresses and all localhost records.
    lines = data.splitlines(keepends=True)
    for i, line in enumerate(lines):
        content, sep, comment = line.partition(b"#")
        if content.split()[:1] != [b"127.0.1.1"]:
            continue
        names = content.split()[1:]
        if old not in ("localhost", "localhost.localdomain") and old.encode() in names:
            content = re.sub(rb"(?<!\S)" + re.escape(old.encode()) + rb"(?!\S)", new.encode(), content)
            lines[i] = content + sep + comment
            return b"".join(lines)
        if new.encode() in names:
            return data
    return data + (b"\n" if data and not data.endswith(b"\n") else b"") + b"127.0.1.1\t" + new.encode() + b"\n"


def hostname(name):
    if not valid_hostname(name):
        raise Error("Use DNS labels with letters, digits or internal hyphens, at most 64 characters.",
                    "主机名最多 64 个字符。各段使用英文字母、数字和中间的短横线，以点分隔。")
    old = socket.gethostname()
    host, host_mode = original(HOSTNAME)
    hosts, hosts_mode = original(HOSTS)
    entries = local_hosts(hosts or b"", old, name)
    changed = []
    try:
        for path, before, after, mode in ((HOSTNAME, host, name.encode() + b"\n", host_mode),
                                          (HOSTS, hosts, entries, hosts_mode)):
            if before != after:
                put(path, after, mode)
                changed.append((path, before, mode))
        if name != old:
            socket.sethostname(name.encode())
    except BaseException:
        for args in reversed(changed):
            put(*args)
        raise
    print(tr(f"Hostname set to {name}. A container host may override it at boot.",
             f"主机名已改为 {name}。容器重启后宿主机可能覆盖此设置。"))
