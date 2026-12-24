# SPDX-License-Identifier: GPL-3.0-only
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from unittest.mock import patch

from sysnest import guard


def event(kind):
    return json.dumps({"type": "event_msg", "payload": {"type": kind}}).encode() + b"\n"


class SafetyTests(unittest.TestCase):
    def test_active_and_unknown_lifecycles_fail_closed(self):
        for content in [event("task_started"), event("task_complete") + event("user_message"),
                        event("task_complete") + event("task_future_version_state"), b"",
                        b'{"type":"future_schema"}\n', event("user_message")]:
            with self.subTest(content=content), self.assertRaises(guard.Defer):
                guard.lifecycle(content, True)

    def test_completed_aborted_and_initialized_threads_are_readable(self):
        for content in [event("task_started") + event("user_message") + event("task_complete"),
                        event("turn_aborted"), b'{"type":"session_meta"}\n']:
            guard.lifecycle(content, True)

    def test_truncated_tail_requires_a_terminal_event(self):
        with self.assertRaises(guard.Defer):
            guard.lifecycle(b'partial\n{"type":"session_meta"}\n', False)
        guard.lifecycle(b"partial\n" + event("task_complete"), False)

    def test_unrecognized_servers_are_never_targets(self):
        with self.assertRaisesRegex(guard.Defer, "unrecognized"):
            guard.choose_targets([], [{"pid": 22, "start": 200, "ppid": 1}])

    def test_upstream_completed_restart_is_noop(self):
        desktop = {"pid": 10, "start": 100}
        server = {"pid": 11, "start": 110, "ppid": 10, "exe": str(guard.BINARY)}
        with patch.object(guard, "stale", return_value=False):
            self.assertEqual(guard.choose_targets([desktop], [server]), [])

    def test_multiple_desktops_require_review(self):
        with self.assertRaises(guard.Defer):
            guard.choose_targets([{"pid": 1}, {"pid": 2}], [])

    def test_future_native_capability_disables_compatibility(self):
        with tempfile.TemporaryDirectory() as temp:
            app = Path(temp) / "ChatGPT"
            resources = Path(temp) / "resources"
            resources.mkdir()
            (resources / "app.asar").write_bytes(b"getSupportsAutoInstallWhenIdle(){return!0}")
            with patch.object(guard, "APP", app), patch.object(guard, "CODEX", Path(temp) / "codex"):
                with self.assertRaisesRegex(guard.Defer, "official_auto_restart"):
                    guard.native_guardrail()

    def test_official_managed_daemon_takes_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            codex = Path(temp)
            binary = codex / "packages/app-server-daemon/current/bin/codex"
            binary.parent.mkdir(parents=True)
            binary.touch()
            with patch.object(guard, "CODEX", codex):
                with self.assertRaisesRegex(guard.Defer, "official_managed"):
                    guard.native_guardrail()

    def test_pidfd_does_not_signal_a_changed_identity(self):
        proc = subprocess.Popen(["sleep", "30"])
        try:
            row = guard.read_process(proc.pid)
            row["start"] -= 1
            with self.assertRaisesRegex(guard.Defer, "identity_changed"):
                guard.terminate_verified(row)
            self.assertIsNone(proc.poll())
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_read_only_rpc_method_allowlist(self):
        rpc = object.__new__(guard.Rpc)
        for method in ["turn/start", "thread/archive", "thread/unsubscribe"]:
            with self.assertRaisesRegex(guard.Defer, "not_allowed"):
                rpc.call(method, {})

    def test_second_exit_request_requires_force_and_still_stale(self):
        row = dict(pid=100, uid=os.getuid(), start=218, exe=str(guard.BINARY) + " (deleted)",
                   args=["codex", "app-server", "--listen", "unix://"])
        for force in (False, True):
            with self.subTest(force=force), patch.object(guard.os, "pidfd_open", return_value=99), \
                    patch.object(guard.os, "close"), patch.object(guard.signal, "pidfd_send_signal") as sig, \
                    patch.object(guard, "read_process", side_effect=[row, row, FileNotFoundError()]), \
                    patch.object(guard.time, "monotonic", side_effect=[0, 11, 11, 12]), \
                    patch.object(guard.time, "sleep"), patch.object(guard, "stale", return_value=True):
                guard.terminate_verified(row, force=force)
                self.assertEqual(sig.call_count, 2 if force else 1)
                self.assertTrue(all(call.args == (99, signal.SIGTERM) for call in sig.call_args_list))

    def test_package_manager_probe_does_not_take_a_lock(self):
        if not Path("/var/lib/dpkg/lock-frontend").exists():
            self.skipTest("no dpkg lock inode")
        self.assertIsInstance(guard.package_manager_busy(), bool)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.original_listener = guard.remote_listener
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.proc = {"pid": 22, "start": 200, "ppid": 1}
        self.cfg = {"idle_seconds": 60}
        self.stack.enter_context(patch.object(guard, "CODEX", Path("/nonexistent")))
        self.stack.enter_context(patch.object(guard, "desktop_idle_seconds", return_value=3600))
        self.state = {}
        self.pkg = {"version": "test", "fingerprint": "package-a", "installed_at": 1}
        self.clock = self.stack.enter_context(patch.object(guard.time, "time", return_value=2000))
        self.stack.enter_context(patch.object(guard.time, "clock_gettime", side_effect=lambda _: self.clock.return_value))
        self.mocks = {}
        for name, value in {"package_manager_busy": False, "package": self.pkg, "remote_listener": None,
                            "inventory": ({22: self.proc}, [], [self.proc]),
                            "choose_targets": [self.proc], "native_guardrail": None,
                            "idle_fingerprint": {"processes": [[22, 200]]},
                            "desktop_environment": {"DISPLAY": ":0"},
                            "terminate_verified": None, "launch_desktop": None, "dump": None}.items():
            self.mocks[name] = self.stack.enter_context(patch.object(guard, name, return_value=value))

    def ready(self):
        self.assertEqual(guard.evaluate(self.cfg, self.state, False), "waiting_for_stable_idle")
        self.clock.return_value = 2061

    def test_apt_prevents_action(self):
        self.mocks['package_manager_busy'].return_value = True
        with self.assertRaisesRegex(guard.Defer, 'apt_or_dpkg'):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks['inventory'].assert_not_called()
        self.mocks['terminate_verified'].assert_not_called()

    def test_active_work_never_restarts(self):
        self.mocks['idle_fingerprint'].side_effect = guard.Defer('live_thread_not_idle')
        with self.assertRaisesRegex(guard.Defer, 'not_idle'):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks['terminate_verified'].assert_not_called()

    def test_quiet_period_and_dry_run_do_not_stop_processes(self):
        self.ready()
        self.clock.return_value = 2059
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), 'waiting_for_stable_idle')
        self.clock.return_value = 2061
        self.assertEqual(guard.evaluate(self.cfg, self.state, False), 'ready_dry_run')
        self.mocks['terminate_verified'].assert_not_called()

    def test_failed_relaunch_preflight_keeps_old_process(self):
        self.mocks["inventory"].return_value = ({22: self.proc}, [self.proc], [])
        self.ready()
        self.mocks['desktop_environment'].side_effect = guard.Defer('graphical_session_unavailable')
        with self.assertRaisesRegex(guard.Defer, 'graphical_session'):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks['terminate_verified'].assert_not_called()

    def test_activity_race_and_package_race_prevent_signals(self):
        self.ready()
        self.mocks['idle_fingerprint'].side_effect = [{"processes": [[22, 200]]}, {"processes": [[22, 201]]}]
        with self.assertRaisesRegex(guard.Defer, 'activity_changed'):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks['terminate_verified'].assert_not_called()
        self.mocks['idle_fingerprint'].side_effect = None
        self.mocks['package_manager_busy'].side_effect = [False, True]
        with self.assertRaisesRegex(guard.Defer, 'package_changed'):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks['terminate_verified'].assert_not_called()

    def test_recovery_persists_attempt_before_signals_and_does_not_loop(self):
        self.ready()
        self.mocks['inventory'].side_effect = [({22:self.proc}, [self.proc], []), ({22:self.proc}, [self.proc], []), ({}, [], []), ({}, [], [])]
        def stop(proc):
            self.mocks['dump'].assert_called_once()
            self.assertEqual(self.state['attempted_package'], 'package-a')
        self.mocks['terminate_verified'].side_effect = stop
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), 'restarted_waiting_for_runtime_verification')
        self.mocks['launch_desktop'].assert_called_once_with({'DISPLAY': ':0'})
        self.assertIn('completed_action', self.state)
        self.mocks['inventory'].side_effect = None
        with self.assertRaisesRegex(guard.Defer, 'already_attempted'):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks['terminate_verified'].assert_called_once()

    def test_closed_application_is_not_reopened_or_reported_healthy(self):
        self.mocks['inventory'].return_value = ({}, [], [])
        self.mocks['choose_targets'].return_value = []
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), 'app_not_running_no_action')
        self.mocks['launch_desktop'].assert_not_called()

    def test_remote_waits_for_idle_and_sends_only_one_signal(self):
        self.mocks["remote_listener"].return_value = self.proc
        self.mocks["choose_targets"].return_value = []
        self.stack.enter_context(patch.object(guard, "stale", return_value=True))
        self.stack.enter_context(patch.object(guard, "CODEX", Path("/nonexistent")))
        idle = self.mocks["idle_fingerprint"]
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), "waiting_for_stable_idle")
        self.clock.return_value += 61
        idle.side_effect = guard.Defer("live_thread_not_idle")
        with self.assertRaisesRegex(guard.Defer, "live_thread_not_idle"):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks["terminate_verified"].assert_not_called()
        self.state.pop("idle", None)  # main clears the idle interval on every deferral
        idle.side_effect = None
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), "waiting_for_stable_idle")
        self.clock.return_value += 61
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), "remote_listener_retired_waiting_for_client_reconnect")
        with self.assertRaisesRegex(guard.Defer, "already_attempted"):
            guard.evaluate(self.cfg, self.state, True)
        self.mocks["terminate_verified"].assert_called_once_with(self.proc)
        self.mocks["launch_desktop"].assert_not_called()

    def test_apt_probe_never_terminates_or_approves_stale_runtime(self):
        self.ready()
        with self.assertRaisesRegex(guard.Defer, "previous_upgrade"):
            guard.evaluate(self.cfg, self.state, False, for_apt=True)
        self.mocks["terminate_verified"].assert_not_called()

    def test_manual_skips_clock_but_never_interrupts_active_work(self):
        self.mocks["choose_targets"].return_value = []
        self.assertEqual(guard.evaluate(self.cfg, self.state, False, True, manual=True), "apt_ready")
        self.mocks["idle_fingerprint"].side_effect = guard.Defer("live_thread_not_idle")
        with self.assertRaisesRegex(guard.Defer, "live_thread"):
            guard.evaluate(self.cfg, self.state, False, True, manual=True)
        with self.assertRaisesRegex(guard.Defer, "manual_confirmation"):
            guard.evaluate(self.cfg, self.state, True, force=True)
        self.mocks["terminate_verified"].assert_not_called()

    def test_confirmed_force_only_targets_verified_old_listener(self):
        self.proc["exe"] = str(guard.BINARY) + " (deleted)"
        self.mocks["remote_listener"].return_value = self.proc
        self.mocks["choose_targets"].return_value = []
        self.stack.enter_context(patch.object(Path, "read_bytes", return_value=b""))
        self.stack.enter_context(patch.object(guard, "writer_locks", return_value={}))
        stale = self.stack.enter_context(patch.object(guard, "stale", return_value=False))
        rpc = self.stack.enter_context(patch.object(guard, "Rpc"))
        rpc.return_value.pid = self.proc["pid"]
        self.stack.enter_context(patch.object(guard, "command", return_value="codex-cli 2.0"))
        rpc.return_value.server_info = {"userAgent": "codex/2.0 linux"}
        rpc.return_value.call.return_value = {"data": [{"id": "model"}]}
        self.assertEqual(guard.evaluate(self.cfg, self.state, True, manual=True, force=True),
                         "healthy_no_stale_targets")
        self.assertEqual(self.state["remote_verified"]["server"], "2.0")
        self.mocks["terminate_verified"].assert_not_called()
        stale.return_value = True
        rpc.return_value.pid += 1
        with self.assertRaisesRegex(guard.Defer, "control_socket_pid"):
            guard.evaluate(self.cfg, self.state, True, manual=True, force=True)
        self.mocks["terminate_verified"].assert_not_called()
        rpc.return_value.pid = self.proc["pid"]
        self.assertEqual(guard.evaluate(self.cfg, self.state, True, manual=True, force=True),
                         "remote_listener_retired_waiting_for_client_reconnect")
        self.mocks["terminate_verified"].assert_called_once_with(self.proc, force=True)

    def test_apt_probe_requires_30_continuous_minutes_even_without_app(self):
        self.cfg["idle_seconds"] = 1800
        self.mocks["inventory"].return_value = ({}, [], [])
        self.mocks["choose_targets"].return_value = []
        for tick in range(0, 1801, 60):
            self.clock.return_value = 2000 + tick
            expected = "apt_ready" if tick == 1800 else "waiting_for_stable_idle"
            self.assertEqual(guard.evaluate(self.cfg, self.state, False, for_apt=True), expected)
        self.mocks["terminate_verified"].assert_not_called()
        self.mocks["launch_desktop"].assert_not_called()

    def test_boot_gap_and_short_turn_between_polls_reset_quiet_window(self):
        for reason in ["boot", "gap", "turn"]:
            with self.subTest(reason=reason):
                self.state.clear()
                self.clock.return_value = 2000
                self.ready()
                if reason == "gap":
                    self.clock.return_value += 200
                if reason == "boot":
                    self.state["idle"]["candidate"]["boot"] = "another-boot"
                if reason == "turn":
                    self.mocks["idle_fingerprint"].return_value = {"changes": [123, 2]}
                self.assertEqual(guard.evaluate(self.cfg, self.state, True), "waiting_for_stable_idle")
                self.assertEqual(self.state["idle"]["seconds"], 0)
        self.mocks["terminate_verified"].assert_not_called()

    def test_desktop_input_and_codex_clocks_run_concurrently(self):
        self.mocks["inventory"].return_value = ({22: self.proc}, [self.proc], [])
        self.mocks["choose_targets"].return_value = []
        with patch.object(guard, "desktop_idle_seconds", side_effect=[10, 71]):
            self.assertEqual(guard.evaluate(self.cfg, self.state, False, True), "waiting_for_desktop_idle")
            self.clock.return_value += 61
            self.assertEqual(guard.evaluate(self.cfg, self.state, False, True), "apt_ready")

    def test_both_ssh_launchers_and_custom_server_rejection(self):
        row = {**self.proc, "args": ["codex", "-c", "features.code_mode_host=true",
                                    "app-server", "--listen", "unix://"], "exe": str(guard.BINARY) + " (deleted)"}
        for prefix, expected in [(b"nohup codex ", True), (b"(trap '' HUP && exec codex ", True),
                                 (b"exec some-other-program ", False)]:
            payload = prefix + b"-c features.code_mode_host=true app-server --listen unix://"
            env = b"CODEX_HOME=/nonexistent\0SSH_CONNECTION=local\0CODEX_REMOTE_PAYLOAD=" + payload + b"\0PATH=/bin\0"
            with patch.object(Path, "read_bytes", return_value=env), patch.object(
                    guard.shutil, "which", return_value=str(guard.BINARY)), patch.object(Path, "samefile", return_value=True):
                self.assertEqual(bool(self.original_listener([row])), expected)
                self.assertIsNone(self.original_listener([row, row]))

    def test_systemd_handover_requires_matching_cgroup_and_user_manager(self):
        uid = os.getuid()
        p = {**self.proc, "ppid": 122}
        prefix = f"0::/user.slice/user-{uid}.slice/user@{uid}.service/"
        manager = prefix + "init.scope"
        group = prefix + "app.slice/example.service"
        with patch.object(Path, "stat") as stat, patch.object(Path, "read_text") as read:
            stat.return_value.st_uid = uid
            read.side_effect = ["systemd", manager, group, "systemd", manager, "/other", "bash"]
            self.assertTrue(guard.detached_parent(p))
            self.assertFalse(guard.detached_parent(p))
            self.assertFalse(guard.detached_parent(p))
            stat.return_value.st_uid = uid + 1
            self.assertFalse(guard.detached_parent(p))

    def test_new_listener_same_package_gets_own_bounded_attempt(self):
        self.mocks["choose_targets"].return_value = []
        with patch.object(guard, "stale", return_value=True):
            for start in (200, 300, 400):
                proc = {**self.proc, "start": start}
                self.mocks["remote_listener"].return_value = proc
                self.mocks["inventory"].return_value = ({22: proc}, [], [proc])
                self.assertIn("retired", guard.evaluate(self.cfg, self.state, True, manual=True))
            proc = {**self.proc, "start": 500}
            self.mocks["remote_listener"].return_value = proc
            self.mocks["inventory"].return_value = ({22: proc}, [], [proc])
            with self.assertRaisesRegex(guard.Defer, "already_attempted"):
                guard.evaluate(self.cfg, self.state, True, manual=True)
        self.assertEqual(self.mocks["terminate_verified"].call_count, 3)

    def test_reconnect_must_match_cli_and_peer_even_when_prior_check_was_cached(self):
        self.state["awaiting_remote_reconnect"] = {"package": "test"}
        self.state["remote_verified"] = {"process": guard.identity(self.proc), "boot": guard.boot_id(),
                                         "package": "test", "fingerprint": self.pkg["fingerprint"]}
        with patch.object(guard, "Rpc") as connect, patch.object(guard, "command", return_value="codex-cli 2.0"):
            rpc = connect.return_value
            rpc.pid = self.proc["pid"]
            rpc.call.return_value = {"data": [{"id": "model"}]}
            rpc.server_info = {"userAgent": "codex/1.0 linux"}
            with self.assertRaisesRegex(guard.Defer, "unverified_remote"):
                guard.verify_remote(self.proc, self.state, self.pkg)
            self.assertIn("awaiting_remote_reconnect", self.state)
            self.assertNotIn("remote_verified", self.state)
            rpc.server_info = {"userAgent": "codex/2.0 linux"}
            guard.verify_remote(self.proc, self.state, self.pkg)
        self.assertNotIn("awaiting_remote_reconnect", self.state)
        self.assertEqual(self.state["remote_verified"]["server"], "2.0")

    def test_wait_for_missing_peer_and_exact_unix_endpoint(self):
        self.state["awaiting_remote_reconnect"] = {"package": "test"}
        self.mocks["inventory"].return_value = ({}, [], [])
        self.mocks["choose_targets"].return_value = []
        self.assertEqual(guard.evaluate(self.cfg, self.state, True), "waiting_for_client_reconnect")
        self.assertTrue(guard.unix_listener(["codex", "app-server", "--listen=unix://"]))
        self.assertFalse(guard.unix_listener(["codex", "app-server", "--listen=unix:///custom"]))
        self.mocks["terminate_verified"].assert_not_called()

    def test_remote_verification_rejects_another_socket_peer(self):
        with patch.object(guard, "Rpc") as rpc:
            rpc.return_value.pid = 202
            with self.assertRaisesRegex(guard.Defer, "socket_pid"):
                guard.verify_remote(self.proc, self.state, self.pkg)
            rpc.return_value.close.assert_called_once()
        self.assertNotIn("remote_verified", self.state)


if __name__ == "__main__":
    unittest.main()
