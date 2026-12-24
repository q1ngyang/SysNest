# SPDX-License-Identifier: GPL-3.0-only
"""Unprivileged process and activity checks for a single desktop account."""
import base64
from contextlib import closing, nullcontext
import fcntl
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import time

from . import VERSION
from .common import APP, CLI as BINARY, NAME, STATE as SYSTEM_STATE, load_config, read

ROOT = Path.home()
CODEX = ROOT / ".codex"
STATE = SYSTEM_STATE / "runtime"
TERMINAL = {"task_complete", "turn_aborted"}
MAX_SAMPLE_GAP = 180
CONTROL = CODEX / "app-server-control/app-server-control.sock"
DESKTOP_ENV_KEYS = {"DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR",
                    "DBUS_SESSION_BUS_ADDRESS", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"}


class Defer(RuntimeError):
    pass


def dump(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = path.with_name(path.name + f".{os.getpid()}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def command(args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=15)
    if p.returncode:
        raise Defer(f"command_failed:{Path(args[0]).name}:{p.returncode}")
    return p.stdout.strip()


def read_process(pid):
    p = Path("/proc") / str(pid)
    st = (p / "stat").read_text().rsplit(")", 1)[1].split()
    args = [x.decode(errors="replace") for x in (p / "cmdline").read_bytes().split(b"\0") if x]
    return {"pid": pid, "ppid": int(st[1]), "start": int(st[19]), "tty": int(st[4]),
            "uid": p.stat().st_uid, "exe": os.readlink(p / "exe"), "args": args}


def identity(p):
    return [p["pid"], p["start"]]


def inventory():
    if b"sandbox" in Path("/proc/1/cmdline").read_bytes().split(b"\0")[0]:
        raise Defer("host_process_namespace_required")
    all_processes, desktops, servers = {}, [], []
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            if p.stat().st_uid != os.getuid():
                continue
            row = read_process(int(p.name))
        except (FileNotFoundError, ProcessLookupError):
            continue
        except (OSError, ValueError, IndexError):
            if (p / "comm").read_text().strip() in {"codex", "ChatGPT"}:
                raise Defer("runtime_inaccessible")
            continue
        if row["uid"] != os.getuid():
            continue
        all_processes[row["pid"]] = row
        args = row["args"]
        if not args:
            continue
        if args[0] == str(APP) and not any(x.startswith("--type=") for x in args):
            desktops.append(row)
        if "app-server" in args and Path(row["exe"].removesuffix(" (deleted)")).name == "codex":
            servers.append(row)
    return all_processes, desktops, servers


def package():
    status = command(["dpkg-query", "-W", "-f=${Status}\n${Version}", "chatgpt"]).splitlines()
    if len(status) != 2 or status[0] != "install ok installed":
        raise Defer("package_not_fully_configured")
    files = [APP, BINARY, APP.parent / "resources/app.asar", Path("/var/lib/dpkg/info/chatgpt.list")]
    facts = [(str(p), p.stat().st_dev, p.stat().st_ino, p.stat().st_size, p.stat().st_mtime_ns) for p in files]
    return {"version": status[1], "fingerprint": hashlib.sha256(json.dumps(facts).encode()).hexdigest(),
            "installed_at": files[-1].stat().st_mtime}


def package_manager_busy():
    # Kernel inventory needs no root access to dpkg's private lock files.
    # Merely stat the inode; never acquire, unlink, or rewrite a package lock.
    keys = set()
    for path in ["/var/lib/dpkg/lock", "/var/lib/dpkg/lock-frontend"]:
        try:
            st = Path(path).stat()
        except FileNotFoundError:
            continue  # A fresh image may not have run dpkg yet.
        keys.add(f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}")
    return any(keys.intersection(line.split()) for line in Path("/proc/locks").read_text().splitlines())


def native_guardrail(desktop=True):
    if (CODEX / "packages/app-server-daemon/current/bin/codex").exists():
        raise Defer("official_managed_daemon_present")
    if desktop:
        # Both the old fixed false and the newer Mac/Windows-only capability
        # have been observed in packaged releases. Reject unknown implementations.
        with (APP.parent / "resources/app.asar").open("rb") as f, \
                mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
            markers = (
                b'getSupportsAutoInstallWhenIdle(){return!1}',
                b'getSupportsAutoInstallWhenIdle(){return this.hasUpdater()&&"allowed"===this.inAppUpdatesLaunchPolicy'
                b'&&!1!==this.latestInAppUpdatesEnabled&&("darwin"===process.platform||"win32"===process.platform)}',
            )
            if not any(data.find(marker) >= 0 for marker in markers):
                raise Defer("official_auto_restart_or_unknown_app_capability")
    for suffix in ["preinst", "postinst", "prerm", "postrm"]:
        p = Path(f"/var/lib/dpkg/info/chatgpt.{suffix}")
        if p.exists() and re.search(r"\b(?:systemctl|invoke-rc\.d|start-stop-daemon|pkill|killall)\b|app-server\s+daemon\s+(?:restart|update|stop)", p.read_text()):
            raise Defer("official_package_lifecycle_management_present")


def stale(p):
    expected = APP if p["args"][0] == str(APP) else BINARY
    if p["exe"].removesuffix(" (deleted)") != str(expected):
        raise Defer("non_package_runtime_present")
    actual, disk = Path(f"/proc/{p['pid']}/exe").stat(), expected.stat()
    return (actual.st_dev, actual.st_ino) != (disk.st_dev, disk.st_ino)


def choose_targets(desktops, servers):
    if len(desktops) > 1:
        raise Defer("multiple_desktop_instances")
    desktop_ids = {p["pid"] for p in desktops}
    for server in servers:
        if server["ppid"] not in desktop_ids:
            raise Defer("unrecognized_independent_backend")
        if server["exe"].removesuffix(" (deleted)") != str(BINARY):
            raise Defer("custom_desktop_backend")
    if not desktops:
        return []
    # The desktop owns its stdio backends. Restart the group if either
    # executable was replaced, even when the desktop inode itself is current.
    if stale(desktops[0]) or any(stale(server) for server in servers):
        return [*servers, *desktops]
    return []


class Rpc:
    """Read-only subset of the documented app-server Unix WebSocket protocol."""
    def __init__(self):
        self.sock = socket.socket(socket.AF_UNIX)
        try:
            self._initialize()
        except BaseException:
            self.sock.close()
            raise

    def _initialize(self):
        self.sock.settimeout(5)
        self.sock.connect(str(CONTROL))
        self.pid, uid, _ = struct.unpack("3i", self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid():
            raise Defer("wrong_control_socket_owner")
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall(("GET / HTTP/1.1\r\nHost: localhost\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                           f"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\n\r\n").encode())
        header = bytearray()
        while not header.endswith(b"\r\n\r\n"):
            header.extend(self.read(1))
            if len(header) > 16384:
                raise Defer("invalid_websocket_handshake")
        expected = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        if b" 101 " not in header.split(b"\r\n")[0] or expected not in header:
            raise Defer("invalid_websocket_handshake")
        self.number = 0
        self.server_info = self.call("initialize", {"clientInfo": {"name": NAME, "version": VERSION},
                                 "capabilities": {"experimentalApi": True}})
        self.send({"method": "initialized"})

    def close(self):
        self.sock.close()

    def read(self, size):
        result = bytearray()
        while len(result) < size:
            data = self.sock.recv(size - len(result))
            if not data:
                raise Defer("control_socket_closed")
            result.extend(data)
        return bytes(result)

    def frame(self, data, opcode=1):
        mask = os.urandom(4)
        n = len(data)
        head = bytes([128 | opcode, 128 | n]) if n < 126 else bytes([128 | opcode, 254]) + struct.pack("!H", n)
        self.sock.sendall(head + mask + bytes(x ^ mask[i % 4] for i, x in enumerate(data)))

    def send(self, obj):
        self.frame(json.dumps(obj).encode())

    def receive(self):
        buf = bytearray()
        while True:
            first, second = self.read(2)
            opcode, size = first & 15, second & 127
            if size == 126:
                size = struct.unpack("!H", self.read(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self.read(8))[0]
            if size + len(buf) > 16 * 1024 * 1024:
                raise Defer("control_response_too_large")
            mask = self.read(4) if second & 128 else None
            data = self.read(size)
            if mask:
                data = bytes(x ^ mask[i % 4] for i, x in enumerate(data))
            if opcode == 9:
                self.frame(data, 10)
                continue
            if opcode == 10:
                continue
            if opcode not in (0, 1):
                raise Defer("unexpected_websocket_frame")
            buf.extend(data)
            if first & 128:
                return json.loads(buf)

    def call(self, method, params):
        if method not in {"initialize", "thread/loaded/list", "thread/read", "model/list"}:
            raise Defer("rpc_method_not_allowed")
        self.number += 1
        self.send({"id": self.number, "method": method, "params": params})
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            msg = self.receive()
            if msg.get("id") == self.number:
                if "error" in msg:
                    raise Defer("read_only_rpc_rejected")
                return msg["result"]
        raise Defer("rpc_timeout")

    def idle(self):
        cursor, ids, cursors = None, [], set()
        while True:
            if cursor in cursors or len(cursors) >= 100:
                raise Defer("invalid_thread_pagination")
            cursors.add(cursor)
            page = self.call("thread/loaded/list", {"cursor": cursor, "limit": 100})
            for tid in page["data"]:
                row = self.call("thread/read", {"threadId": tid, "includeTurns": False})["thread"]
                status = row.get("status", {})
                if status.get("type") not in {"idle", "notLoaded"} or status.get("activeFlags"):
                    raise Defer("live_thread_not_idle")
                ids.append(tid)
            cursor = page.get("nextCursor")
            if cursor is None:
                return sorted(ids)


def writer_locks(pids=None):
    inodes = {}
    for line in Path("/proc/locks").read_text().splitlines():
        bits = line.split()
        if len(bits) >= 8 and bits[1] == "FLOCK" and (pids is None or int(bits[4]) in pids):
            inodes[bits[5]] = int(bits[4])
    result = {}
    for path in (CODEX / "thread-writer-locks").glob("*.lock"):
        st = path.stat()
        key = f"{os.major(st.st_dev):02x}:{os.minor(st.st_dev):02x}:{st.st_ino}"
        if key in inodes:
            result[path.stem] = inodes[key]
    return result


def lifecycle(data, complete_file):
    last = None
    initialization_only = True
    records = 0
    for line in data.splitlines()[0 if complete_file else 1:]:
        row = json.loads(line)
        records += 1
        initialization_only = initialization_only and row.get("type") == "session_meta"
        payload = row.get("payload", {})
        if row.get("type") == "event_msg":
            kind = payload.get("type")
            if kind in TERMINAL | {"task_started"}:
                last = kind
            elif kind == "user_message" or (isinstance(kind, str) and kind.startswith(("task_", "turn_"))):
                last = "pending_or_unknown_activity"
    if last in TERMINAL:
        return
    if complete_file and last is None and initialization_only and records:
        return  # An initialized, never-started prewarm thread.
    raise Defer("rollout_running_or_unknown")


def desktop_idle_seconds():
    # Do not assume that the desktop is idle if a graphical session fails
    # to publish a usable input clock. An explicit manual check is still possible.
    if shutil.which("gdbus"):
        try:
            raw = command(["gdbus", "call", "--session", "--dest", "org.gnome.Mutter.IdleMonitor",
                           "--object-path", "/org/gnome/Mutter/IdleMonitor/Core",
                           "--method", "org.gnome.Mutter.IdleMonitor.GetIdletime"])
            match = re.fullmatch(r"\(uint64 (\d+),\)", raw)
            if match:
                return int(match[1]) // 1000
        except Defer:
            pass
    raise Defer("desktop_input_clock_unavailable")


def idle_fingerprint(all_processes, desktops, servers):
    roots = {p["pid"] for p in desktops + servers}
    for pid, p in all_processes.items():
        if pid not in roots and Path(p["exe"].removesuffix(" (deleted)")).name == "codex":
            raise Defer("other_codex_process_present")
    descendants = set(roots)
    for _ in range(len(all_processes) + 1):
        new = {p["pid"] for p in all_processes.values() if p["ppid"] in descendants}
        if new <= descendants:
            break
        descendants.update(new)
    for pid in descendants - roots:
        p = all_processes[pid]
        if ("exec-server" in p["args"] or p["tty"] or (p["args"] and "codex-linux-sandbox" in p["args"][0])
                or Path(p["exe"]).name in {"sh", "dash", "bash", "zsh", "fish", "ssh", "tmux"}):
            raise Defer("background_terminal_sandbox_or_cloud_executor_present")
    # Before first launch there is neither a queue nor a history database.
    # Partial/existing data must still pass all schema checks.
    if not roots and not CODEX.exists():
        return {"uninitialized": True}
    if not roots and not any(CODEX.glob("*.sqlite")) and not writer_locks():
        return {"uninitialized": True}
    with closing(sqlite3.connect((CODEX / "queue_1.sqlite").as_uri() + "?mode=ro", uri=True)) as con:
        if con.execute("SELECT count(*) FROM queued_items").fetchone()[0]:
            raise Defer("queued_work_present")
        queue_revision = con.execute("SELECT max(revision) FROM queued_thread_revisions").fetchone()[0]
    live_ids = []
    for p in servers:
        env = dict(x.split(b"=", 1) for x in Path(f"/proc/{p['pid']}/environ").read_bytes().split(b"\0") if b"=" in x)
        if env.get(b"CODEX_HOME", str(CODEX).encode()) != str(CODEX).encode():
            raise Defer("different_codex_home")
        if "unix://" in p["args"] or "--listen=unix://" in p["args"]:
            rpc = Rpc()
            try:
                if rpc.pid != p["pid"]:
                    raise Defer("control_socket_pid_changed")
                live_ids.extend(rpc.idle())
            finally:
                rpc.close()
    held = writer_locks()
    if set(held.values()) - {p["pid"] for p in servers}:
        raise Defer("unknown_writer_lock_owner")
    stamps = []
    threads = sorted(set(held) | set(live_ids))
    # A cold SSH listener creates the history database lazily.
    history_db = (CODEX / "thread_history_1.sqlite").as_uri() + "?mode=ro"
    with closing(sqlite3.connect((CODEX / "state_5.sqlite").as_uri() + "?mode=ro", uri=True)) as con, \
            (closing(sqlite3.connect(history_db, uri=True)) if threads else nullcontext()) as history:
        # A short turn can start and finish between polls, even on another
        # thread. Include the indexed high-water marks in the idle sample.
        changes = con.execute("SELECT (SELECT max(updated_at_ms) FROM threads),"
                              "(SELECT max(rowid) FROM threads)").fetchone()
        for tid in threads:
            row = con.execute("SELECT rollout_path, history_mode FROM threads WHERE id=?", (tid,)).fetchone()
            if not row:
                raise Defer("missing_thread_metadata")
            path = Path(row[0])
            if not path.is_relative_to(CODEX / "sessions") and not path.is_relative_to(CODEX / "archived_sessions"):
                raise Defer("unexpected_history_location")
            st = path.stat()
            turn = history.execute(
                "SELECT rollout_ordinal, status, completed_at FROM thread_turns WHERE thread_id=? "
                "ORDER BY rollout_ordinal DESC LIMIT 1", (tid,)).fetchone()
            if row[1] == "paginated" and turn:
                if turn[1] not in {"completed", "interrupted", "failed"} or not turn[2]:
                    raise Defer("persisted_turn_not_idle")
            elif row[1] in {"legacy", "paginated"}:
                with path.open("rb") as f:
                    start = max(0, st.st_size - 8 * 1024 * 1024)
                    f.seek(start)
                    lifecycle(f.read(), start == 0)
            else:
                raise Defer("unknown_history_format")
            stamps.append([tid, st.st_size, st.st_mtime_ns, turn])
    return {"processes": sorted(identity(p) for p in desktops + servers), "locks": held, "history": stamps,
            "changes": changes, "queue": queue_revision, "loaded": sorted(live_ids)}


def terminate_verified(p, force=False):
    # pidfd prevents PID reuse from redirecting a signal to another process.
    fd = os.pidfd_open(p["pid"])
    try:
        now = read_process(p["pid"])
        if identity(now) != identity(p) or now["uid"] != os.getuid() or now["exe"] != p["exe"]:
            raise Defer("process_identity_changed")
        signal.pidfd_send_signal(fd, signal.SIGTERM)
        started = time.monotonic()
        deadline = started + (45 if force else 30)
        while time.monotonic() < deadline:
            try:
                current = read_process(p["pid"])
                if identity(current) != identity(p):
                    return
                # Only an explicitly confirmed manual update may request the
                # app-server's second-signal exit during a stuck turn.
                if force and time.monotonic() - started >= 10:
                    if (current["uid"] != os.getuid() or current["exe"] != p["exe"] or
                            "app-server" not in current["args"] or not stale(current)):
                        raise Defer("process_identity_changed")
                    signal.pidfd_send_signal(fd, signal.SIGTERM)
                    force = False
            except (FileNotFoundError, ProcessLookupError):
                return
            time.sleep(0.25)
        raise Defer("graceful_exit_timeout_no_force_kill")
    finally:
        os.close(fd)


def desktop_environment(cfg):
    # Refresh from the current login session instead of retaining old display IDs.
    current = dict(line.split("=", 1) for line in command(["systemctl", "--user", "show-environment"]).splitlines() if "=" in line)
    env = {k: v for k, v in current.items() if k in DESKTOP_ENV_KEYS}
    if set(env) - DESKTOP_ENV_KEYS or not (env.get("DISPLAY") or env.get("WAYLAND_DISPLAY")):
        raise Defer("desktop_environment_unavailable")
    if command(["systemctl", "--user", "is-active", "graphical-session.target"]) != "active":
        raise Defer("graphical_session_unavailable")
    runtime = Path(env.get("XDG_RUNTIME_DIR", "/nonexistent"))
    if not runtime.is_dir() or runtime.stat().st_uid != os.getuid():
        raise Defer("desktop_runtime_unavailable")
    if env.get("XAUTHORITY") and not os.access(env["XAUTHORITY"], os.R_OK):
        raise Defer("desktop_authority_unavailable")
    if not shutil.which("systemd-run") or not os.access("/usr/bin/chatgpt", os.X_OK):
        raise Defer("desktop_launcher_unavailable")
    return env


def launch_desktop(env):
    # Separate systemd unit: the app must outlive this one-shot check.
    args = ["systemd-run", "--user", "--collect", "--quiet", "--service-type=exec",
            f"--unit=chatgpt-upgrade-relaunch-{int(time.time())}"]
    args.extend(f"--setenv={key}={value}" for key, value in env.items())
    args.append("/usr/bin/chatgpt")
    command(args)


def detached_parent(p):
    if p["ppid"] == 1:
        return True
    # The SSH launcher can be reparented to the per-user systemd manager.
    # Require that manager's own cgroup, as well as checking the SSH payload,
    # selected binary, home, socket owner and socket peer separately.
    parent = Path("/proc") / str(p["ppid"])
    uid = os.getuid()
    prefix = f"0::/user.slice/user-{uid}.slice/user@{uid}.service/"
    return (parent.stat().st_uid == uid and (parent / "comm").read_text().strip() == "systemd"
            and (parent / "cgroup").read_text().strip() == prefix + "init.scope"
            and Path(f"/proc/{p['pid']}/cgroup").read_text().strip().startswith(prefix + "app.slice/"))


def unix_listener(args):
    flags = args[1:]
    if flags[:2] == ["-c", "features.code_mode_host=true"]:
        flags = flags[2:]
    return flags in (["app-server", "--listen", "unix://"], ["app-server", "--listen=unix://"])


def remote_listener(servers):
    """Only the SSH bootstrap of the bundled CLI with its default user socket."""
    listeners = [p for p in servers if p["exe"].removesuffix(" (deleted)") == str(BINARY)
                 and unix_listener(p["args"]) and detached_parent(p)]
    if len(listeners) != 1:
        return None
    p = listeners[0]
    env = dict(x.split(b"=", 1) for x in Path(f"/proc/{p['pid']}/environ").read_bytes().split(b"\0") if b"=" in x)
    payload = env.get(b"CODEX_REMOTE_PAYLOAD", b"")
    launch = rb"(?:nohup|exec) codex (?:-c features\.code_mode_host=true )?app-server --listen[ =]unix://(?:\s|$)"
    match = re.search(launch, payload)
    if not env.get(b"SSH_CONNECTION") or not match or (match[0].startswith(b"exec") and b"trap '' HUP" not in payload):
        return None
    launcher = shutil.which("codex", path=os.fsdecode(env.get(b"PATH", b"")))
    if (env.get(b"CODEX_HOME", os.fsencode(ROOT / ".codex")) != os.fsencode(CODEX)
            or not launcher or not BINARY.samefile(launcher)):
        raise Defer("remote_launcher_or_home_changed")
    return p


def verify_remote(listener, state, pkg):
    """Record the actual socket peer and its picker, once per new process."""
    verified = state.get("remote_verified", {})
    if (verified.get("process") == identity(listener) and verified.get("package") == pkg["version"]
            and verified.get("boot") == boot_id() and verified.get("fingerprint") == pkg["fingerprint"]
            and not state.get("awaiting_remote_reconnect")):
        return
    state.pop("remote_verified", None)
    rpc = Rpc()
    try:
        if rpc.pid != listener["pid"]:
            raise Defer("control_socket_pid_changed")
        models = rpc.call("model/list", {"limit": 100, "includeHidden": False})["data"]
        version = command([str(BINARY), "--version"]).removeprefix("codex-cli ")
        if f"/{version} " not in rpc.server_info["userAgent"] or not models:
            raise Defer("unverified_remote_version_or_models")
        state["remote_verified"] = {"process": identity(listener), "package": pkg["version"],
                                    "boot": boot_id(), "server": version, "fingerprint": pkg["fingerprint"], "at": time.time(),
                                    "models": [m["id"] for m in models if not m.get("hidden")]}
        state.pop("awaiting_remote_reconnect", None)
    finally:
        rpc.close()


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def stable_idle(state, sample, seconds):
    # Use a monotonic interval on one boot. No credit for a sleeping or
    # disabled timer, missed samples, or a clock adjustment.
    now = time.clock_gettime(time.CLOCK_BOOTTIME)
    digest = hashlib.sha256(json.dumps(sample, sort_keys=True).encode()).hexdigest()
    candidate = {"boot": boot_id(), "digest": digest}
    old = state.get("idle", {})
    if old.get("candidate") != candidate or not 0 <= now - old.get("last", -1e10) <= MAX_SAMPLE_GAP:
        old = {"candidate": candidate, "since": now}
    old.update(last=now, seconds=int(now - old["since"]))
    state["idle"] = old
    return old["seconds"] >= seconds


def inspect_runtime(cfg, state, pkg, verify, force=False):
    processes, desktops, servers = inventory()
    state.pop("runtime", None)
    listener = remote_listener(servers)
    others = [p for p in servers if p is not listener]
    outdated = listener is not None and stale(listener)
    if outdated or not listener:
        state.pop("remote_verified", None)
    elif verify:
        verify_remote(listener, state, pkg)
    targets = choose_targets(desktops, others)
    if outdated:
        targets = [listener, *targets]
    if (CODEX / "packages/app-server-daemon/current/bin/codex").exists():
        raise Defer("official_managed_daemon_present")
    state["runtime"] = {"package": pkg["version"], "desktop": len(desktops), "servers": len(servers),
                        "remote_pid": listener["pid"] if listener else None, "stale_pids": [p["pid"] for p in targets]}
    if force:
        # Consent overrides activity, never identity, package or ownership.
        for server in servers:
            if server["exe"].removesuffix(" (deleted)") != str(BINARY):
                raise Defer("non_package_runtime_present")
            env = Path(f"/proc/{server['pid']}/environ").read_bytes().split(b"\0")
            if any(s.startswith(b"CODEX_HOME=") and s != b"CODEX_HOME=" + os.fsencode(CODEX) for s in env):
                raise Defer("different_codex_home")
        if listener:
            with closing(Rpc()) as rpc:
                if rpc.pid != listener["pid"]:
                    raise Defer("control_socket_pid_changed")
        if set(writer_locks().values()) - {p["pid"] for p in servers}:
            raise Defer("unknown_writer_lock_owner")
        sample = {"processes": sorted(identity(p) for p in desktops + servers)}
    else:
        sample = idle_fingerprint(processes, desktops, servers)
    return desktops, servers, listener, targets, sample


def evaluate(cfg, state, apply, for_apt=False, *, manual=False, force=False):
    if force and not manual:
        raise Defer("manual_confirmation_required")
    if package_manager_busy():
        raise Defer("apt_or_dpkg_running")
    pkg = package()
    state["package"] = pkg
    desktops, servers, listener, targets, sample = inspect_runtime(cfg, state, pkg, not for_apt, force)
    if force:
        state.pop("idle", None)
    quiet = manual or stable_idle(state, sample, cfg["idle_seconds"])
    # Both clocks run concurrently.
    if not manual and desktops and desktop_idle_seconds() < cfg["idle_seconds"]:
        return "waiting_for_desktop_idle"
    if for_apt:
        if targets and not manual:
            raise Defer("previous_upgrade_not_recovered")
        if not quiet:
            return "waiting_for_stable_idle"
        native_guardrail(bool(desktops))
        if desktops:
            desktop_environment(cfg)
        if package_manager_busy() or package()["fingerprint"] != pkg["fingerprint"]:
            raise Defer("package_changed_during_check")
        return "apt_ready"

    if not targets:
        if state.get("awaiting_remote_reconnect"):
            return "waiting_for_client_reconnect"
        if desktops or servers:
            state["verified_runtime"] = {"at": time.time(), "package": pkg["version"],
                                         "processes": [identity(p) for p in desktops + servers]}
        if not desktops and not servers:
            return "app_not_running_no_action"
        return "healthy_no_stale_targets"
    # A later SSH reconnect may expose a different old process for the same package.
    boot = boot_id()
    attempts = []
    if state.get("attempted_package") == pkg["fingerprint"] and state.get("attempted_boot", boot) == boot:
        attempts = state.get("attempts", [])
        if not attempts:  # migrate the previous single-attempt record
            previous = state.get("pending_action") or state.get("completed_action") or {}
            attempts = [previous.get("targets", [])]
        if not force and (len(attempts) >= 3 or not all(attempts) or
                          any(identity(p) in group for group in attempts for p in targets)):
            raise Defer("already_attempted_this_package_review_required")
    if not quiet:
        return "waiting_for_stable_idle"

    remote_target = listener is not None and listener in targets
    launch = any(p in desktops for p in targets)
    native_guardrail(bool(launch))
    launch_env = desktop_environment(cfg) if launch else None
    if not apply:
        return "ready_dry_run"

    # Repeat the full inspection immediately before signalling. Never add a
    # process to the target set after the observed idle interval.
    if package_manager_busy() or package()["fingerprint"] != pkg["fingerprint"]:
        raise Defer("package_changed_during_check")
    _, _, _, current, now = inspect_runtime(cfg, state, pkg, False, force)
    if now != sample or current != targets or (not manual and desktops and desktop_idle_seconds() < cfg["idle_seconds"]):
        raise Defer("activity_changed_before_restart")
    if package_manager_busy() or package()["fingerprint"] != pkg["fingerprint"]:
        raise Defer("package_changed_during_check")
    state["attempted_package"] = pkg["fingerprint"]
    state["attempted_boot"] = boot
    state["attempts"] = [*attempts, [identity(p) for p in targets]][-3:]
    state["pending_action"] = {"package": pkg, "targets": [identity(p) for p in targets], "at": time.time()}
    state.pop("idle", None)
    if remote_target:
        state["awaiting_remote_reconnect"] = {"at": time.time(), "package": pkg["version"]}
    dump(STATE / "state.json", state)
    for p in targets:
        if p in desktops:
            _, _, current_servers = inventory()
            if any(server["ppid"] == p["pid"] for server in current_servers):
                raise Defer("desktop_backend_reappeared_native_recovery_may_be_active")
        if force and p in servers:
            terminate_verified(p, force=True)
        else:
            terminate_verified(p)
    if launch:
        _, remaining_desktops, remaining_servers = inventory()
        if not remaining_desktops:
            if any(s != listener for s in remaining_servers):
                raise Defer("another_backend_appeared_before_launch")
            launch_desktop(launch_env)
    state["completed_action"] = state.pop("pending_action")
    if remote_target:
        return "remote_listener_retired_waiting_for_client_reconnect"
    return "restarted_waiting_for_runtime_verification"


def worker(args):
    global CODEX, CONTROL
    cfg = load_config()
    if os.getuid() == 0 or os.getuid() != cfg["uid"] or ROOT != Path(cfg["home"]):
        raise SystemExit("wrong_guard_identity")
    CODEX = Path(cfg["codex_home"])
    CONTROL = CODEX / "app-server-control/app-server-control.sock"
    cfg["idle_seconds"] = cfg["idle_minutes"] * 60
    if STATE.stat().st_uid != os.getuid() or STATE.is_symlink():
        raise SystemExit("wrong_runtime_owner")
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (STATE / "guard.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 75
        state = read(STATE / "state.json", {})
        try:
            outcome = evaluate(cfg, state, args.apply, args.apt_ready, manual=args.manual, force=args.force)
        except (Defer, OSError, ValueError, KeyError, IndexError, TypeError, sqlite3.Error, subprocess.SubprocessError) as exc:
            # A short package transaction can overlap a timer tick. The next
            # sample must still match and arrive within MAX_SAMPLE_GAP.
            if str(exc) != "apt_or_dpkg_running":
                state.pop("idle", None)
            outcome = "deferred:" + (str(exc) if isinstance(exc, Defer) else type(exc).__name__)
        check = {"at": time.time(), "outcome": outcome, "apply": args.apply, "manual": args.manual, "force": args.force}
        state["last_probe" if args.apt_ready else "last_check"] = check
        if args.manual:
            state["last_manual"] = check
        dump(STATE / "state.json", state)
        print(json.dumps(check, ensure_ascii=False))
        if args.apt_ready and outcome != "apt_ready":
            return 75
        # A current package does not imply that a reconnected client uses it.
        if args.apply and outcome not in ("healthy_no_stale_targets", "app_not_running_no_action"):
            return 75
        return 0
