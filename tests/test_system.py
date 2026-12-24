# SPDX-License-Identifier: GPL-3.0-only
"""All privileged writes and network effects are redirected to test-owned files."""
from contextlib import ExitStack, redirect_stdout
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sysnest import cli, common, system as s


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(redirect_stdout(StringIO()))
        for key in ("SSH", "STORE", "BBR", "HOSTNAME", "HOSTS", "PROC_SYS"):
            self.stack.enter_context(patch.object(s, key, self.root / key))
        self.stack.enter_context(patch.object(s, "trusted"))
        self.stack.enter_context(patch.object(s, "ensure_dir", lambda d: d.mkdir(parents=True, exist_ok=True)))
        self.stack.enter_context(patch.object(s, "container", return_value=True))
        s.SSH.write_bytes(b"Include /etc/ssh/sshd_config.d/*.conf\nPermitRootLogin prohibit-password\n# local")
        s.SSH.chmod(0o600)
        self.ssh = self.stack.enter_context(patch.object(s, "ssh_effective", return_value={}))
        self.run = self.stack.enter_context(patch.object(s, "run", return_value="root P 1"))
        self.allowed = dict(permitrootlogin="yes", passwordauthentication="yes", permitemptypasswords="no",
                            authenticationmethods="any")
        self.tcp = s.PROC_SYS / "net/ipv4/tcp_congestion_control"
        self.tcp.parent.mkdir(parents=True)
        self.available = self.tcp.with_name("tcp_available_congestion_control")
        self.available.write_text("reno cubic bbr\n")
        self.tcp.write_text("reno\n")

    def test_root_only_block_preserves_exact_original_across_repeat(self):
        original = s.SSH.read_bytes()
        with patch.object(s, "reload_ssh"):
            s.ssh_root("enable")
            s.ssh_root("enable")
            self.assertEqual(s.SSH.read_bytes(), original + s.SSH_BLOCK)
            self.assertIn(b"Match User root", s.SSH_BLOCK)
            self.assertIn(b"PermitEmptyPasswords no", s.SSH_BLOCK)
            self.assertEqual(s.pending("ssh-root").stat().st_mode & 0o777, 0o600)
            s.ssh_root("restore")
        self.assertEqual(s.SSH.read_bytes(), original)
        self.assertEqual(s.SSH.stat().st_mode & 0o777, 0o600)
        self.assertFalse(s.pending("ssh-root").exists())

    def test_no_password_no_changes(self):
        self.run.return_value = "root L 1"
        old = s.SSH.read_bytes()
        with self.assertRaises(common.Error):
            s.ssh_root("enable")
        self.assertEqual(s.SSH.read_bytes(), old)
        self.assertFalse(s.pending("ssh-root").exists())
        self.run.assert_called_once_with(["/usr/bin/passwd", "-S", "root"])

    def test_rejects_conflicting_match_auth_and_reload_failure(self):
        self.assertTrue(s.password_allowed(self.allowed))
        self.assertFalse(s.password_allowed({**self.allowed, "authenticationmethods": "publickey,password"}))
        old = s.SSH.read_bytes()
        with self.assertRaises(common.Error):
            s.ssh_root("enable")
        self.assertEqual(s.SSH.read_bytes(), old)
        with patch.object(s, "reload_ssh", side_effect=[subprocess.CalledProcessError(1, "reload"), None]), \
                self.assertRaises(subprocess.CalledProcessError):
            s.ssh_root("enable")
        self.assertEqual(s.SSH.read_bytes(), old)
        self.assertFalse(s.pending("ssh-root").exists())

    def test_config_edits_block_restore(self):
        with patch.object(s, "reload_ssh"):
            s.ssh_root("enable")
            edited = s.SSH.read_bytes() + b"\n# changed by administrator"
            s.SSH.write_bytes(edited)
            with self.assertRaises(common.Error):
                s.ssh_root("restore")
            self.assertEqual(s.SSH.read_bytes(), edited)
            self.assertTrue(s.pending("ssh-root").exists())

    def test_bbr_persists_and_restores_actual_original(self):
        s.bbr("status")
        self.assertFalse(s.STORE.exists())
        s.bbr("enable")
        s.bbr("enable")
        self.assertEqual(s.sysctl(s.TCP), "bbr")
        self.assertEqual(s.BBR.read_text(), s.TCP + " = bbr\n")
        s.bbr("restore")
        self.assertEqual(s.sysctl(s.TCP), "reno")
        self.assertFalse(s.BBR.exists() or s.pending("bbr").exists())
        self.run.assert_not_called()

    def test_container_does_not_load_modules_or_replace_another_policy(self):
        self.available.write_text("cubic reno")
        with self.assertRaises(common.Error):
            s.bbr("enable")
        self.run.assert_not_called()
        self.assertEqual(s.sysctl(s.TCP), "reno")
        s.BBR.write_text("# administrator policy")
        with self.assertRaises(common.Error):
            s.bbr("enable")
        self.assertEqual(s.BBR.read_text(), "# administrator policy")

    def test_persistence_failure_rolls_back_live_value(self):
        with patch.object(s, "put", side_effect=PermissionError), self.assertRaises(PermissionError):
            s.bbr("enable")
        self.assertEqual(s.sysctl(s.TCP), "reno")
        self.assertFalse(s.pending("bbr").exists())

    def test_refuses_to_guess_original_or_replace_local_changes(self):
        self.tcp.write_text("bbr")
        s.bbr("enable")
        with self.assertRaises(common.Error):
            s.bbr("restore")
        self.assertFalse(s.BBR.exists())
        self.tcp.write_text("cubic")
        s.bbr("enable")
        s.BBR.write_text("# local")
        with self.assertRaises(common.Error):
            s.bbr("restore")
        self.assertEqual(s.BBR.read_text(), "# local")
        self.assertTrue(s.pending("bbr").exists())

    def test_hostname_validates_dns_and_preserves_aliases_and_other_networks(self):
        for name in ("bad\nname", "name;", "", ".bad", "-bad", "a..b", "a-", "a"*64, "a." + "b"*63):
            self.assertFalse(s.valid_hostname(name))
        old = b"127.0.0.1 localhost\n127.0.1.1 old alias # old\n10.0.1.1 old\n"
        s.HOSTS.write_bytes(old)
        s.HOSTNAME.write_text("old\n")
        with patch.object(s.socket, "gethostname", return_value="old"), patch.object(s.socket, "sethostname") as change:
            s.hostname("new-02.example")
            change.assert_called_once_with(b"new-02.example")
        self.assertEqual(s.HOSTNAME.read_bytes(), b"new-02.example\n")
        self.assertEqual(s.HOSTS.read_bytes(), old.replace(b"old alias", b"new-02.example alias"))

    def test_denied_hostname_change_rolls_back_both_files(self):
        s.HOSTS.write_bytes(b"# keep")
        with patch.object(s.socket, "sethostname", side_effect=PermissionError), self.assertRaises(PermissionError):
            s.hostname("test-box")
        self.assertFalse(s.HOSTNAME.exists())
        self.assertEqual(s.HOSTS.read_bytes(), b"# keep")

    def test_cancellation_precedes_privilege_change(self):
        parser = cli.parser()
        with patch.object(cli, "confirm", return_value=False), patch.object(cli, "manage") as run:
            for cmd in ("ssh-root enable", "ssh-root restore", "bbr enable", "bbr restore", "hostname test", "omz on"):
                self.assertEqual(cli.dispatch(parser.parse_args(cmd.split())), 1)
            run.assert_not_called()

    def test_grouped_menu_routes(self):
        for keys, expected in [
            (["s", "1", "3"], ["ssh-root", "restore"]), (["s", "2", "new"], ["hostname", "--", "new"]),
            (["n", "1", "2"], ["bbr", "enable"]), (["n", "2"], ["ipquality"]),
        ]:
            with patch("builtins.input", side_effect=keys[1:]):
                self.assertEqual(cli.submenu(keys[0], {"9": ["upgrade"]}), expected)
