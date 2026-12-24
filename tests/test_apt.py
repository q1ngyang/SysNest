# SPDX-License-Identifier: GPL-3.0-only
from contextlib import ExitStack
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from sysnest import apt


class PackageStatusTests(unittest.TestCase):
    def test_held_or_unconfigured_package_is_not_upgraded(self):
        for status in ("hold ok installed", "install ok half-configured"):
            with patch.object(apt, "run", return_value=status + "\n26.1.0"), self.assertRaisesRegex(apt.Error, "hold"):
                apt.installed()

    def test_failed_probe_is_not_an_idle_signal(self):
        with patch.object(apt, "other_account_active", return_value=False), patch.object(subprocess, "run") as run:
            cfg = dict(uid=1278, gid=5681, user="alice", home="/srv/alice", codex_home="/srv/alice/.codex")
            run.return_value.returncode = 1
            with self.assertRaisesRegex(apt.Error, "User process"):
                apt.probe(cfg)
            self.assertEqual(run.call_args.kwargs["user"], 1278)
            self.assertEqual(run.call_args.kwargs["extra_groups"], [])
            self.assertEqual(run.call_args.args[0][-1], "--apt-ready")


class PackagePolicyTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.cache = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(apt, "check_source", return_value="arm64"))
        self.save = stack.enter_context(patch.object(apt, "save"))
        self.prep = stack.enter_context(patch.object(apt, "prepare", return_value=("arm64", self.cache)))
        self.probe = stack.enter_context(patch.object(apt, "probe", return_value=True))
        self.installed = stack.enter_context(patch.object(apt, "installed", return_value="26.1.0"))
        self.candidate = stack.enter_context(patch.object(apt, "candidate", return_value="26.2.0"))
        self.run = stack.enter_context(patch.object(apt, "run", side_effect=self.command))

    @staticmethod
    def command(argv, **kwargs):
        if "-s" in argv:
            return "Inst chatgpt [26.1.0] (26.2.0 stable [amd64])\nConf chatgpt (26.2.0 stable [amd64])"
        return ""

    def installs(self):
        return [call for call in self.run.call_args_list if "install" in call.args[0]]

    def test_current_package_does_not_mask_pending_reconnect(self):
        self.candidate.return_value = "26.1.0"
        self.probe.return_value = False
        self.assertEqual(apt.check({}, {}, "auto"), "runtime_deferred")
        self.assertEqual(apt.check({}, {}, "recover"), "runtime_deferred")
        self.assertFalse(self.installs())

    def test_busy_never_installs(self):
        self.probe.return_value = False
        self.assertEqual(apt.check({}, {}, "auto"), "waiting_for_idle")
        self.assertFalse(self.installs())

    def test_no_upgrade_still_recovers_external_apt(self):
        self.candidate.return_value = "26.1.0"
        self.assertEqual(apt.check({}, {}, "auto"), "up_to_date")
        self.probe.assert_called_once_with({}, recover=True)
        self.assertFalse(self.installs())

    def test_manual_already_upgraded_still_checks_for_old_servers(self):
        self.candidate.return_value = "26.1.0"
        self.assertEqual(apt.check({}, {}, "update"), "runtime_checked")
        self.probe.assert_called_once_with({}, manual=True, force=False, recover=True)
        self.assertFalse(self.installs())

    def test_manual_rechecks_before_and_switches_after_install(self):
        self.installed.side_effect = ["26.1.0", "26.1.0", "26.2.0"]
        self.assertEqual(apt.check({}, {}, "force"), "upgraded")
        self.assertEqual(self.probe.call_count, 3)
        for call in self.probe.call_args_list[:-1]:
            self.assertEqual(call.kwargs, {"manual": True, "force": True})
        self.assertEqual(self.probe.call_args.kwargs, {"manual": True, "force": True, "recover": True})

    def test_unknown_mode_is_rejected(self):
        with self.assertRaisesRegex(apt.Error, "Unknown operation"):
            apt.check({}, {}, "unknown")
        self.probe.assert_not_called()

    def test_recover_does_not_need_network_or_cache(self):
        self.assertEqual(apt.check({}, {}, "recover"), "runtime_checked")
        self.prep.assert_not_called()
        self.run.assert_not_called()

    def test_dry_run_never_downloads_or_installs(self):
        self.assertEqual(apt.check({}, {}, "check"), "simulation_ok")
        self.assertEqual(len(self.installs()), 1)
        self.assertIn("-s", self.installs()[0].args[0])

    def test_activity_after_download_aborts(self):
        self.probe.side_effect = [True, True, False]
        self.assertEqual(apt.check({}, {}, "auto"), "activity_after_download")
        self.assertTrue(any("--download-only" in call.args[0] for call in self.installs()))
        self.assertFalse(any("--no-download" in call.args[0] for call in self.installs()))

    def test_package_race_aborts(self):
        self.installed.side_effect = ["26.1.0", "26.3.0"]
        self.assertEqual(apt.check({}, {}, "auto"), "package_changed")
        self.assertFalse(any("--no-download" in call.args[0] for call in self.installs()))

    def test_only_pinned_chatgpt_no_remove_no_other_sources(self):
        self.installed.side_effect = ["26.1.0", "26.1.0", "26.2.0"]
        self.assertEqual(apt.check({}, {}, "auto"), "upgraded")
        self.assertEqual(self.probe.call_count, 4)
        actions = self.installs()
        self.assertEqual(len(actions), 4)
        for action in actions:
            argv = action.args[0]
            for flag in ("--only-upgrade", "--no-remove", "--no-install-recommends",
                         "Dir::Etc::sourceparts=-", "Dir::Etc::sourcelist=/etc/apt/sources.list.d/chatgpt.sources"):
                self.assertIn(flag, argv)
            self.assertEqual(argv[-2:], ["install", "chatgpt=26.2.0"])
        self.assertIn("--no-download", actions[-1].args[0])
        self.assertIsNone(actions[-1].kwargs["timeout"])

    def test_any_extra_package_or_unexpected_plan_is_rejected(self):
        for extra in ("Inst other", "Conf other", "Remv other", "Purg other"):
            self.run.side_effect = None
            self.run.return_value = "Inst chatgpt [old] (new)\nConf chatgpt (new)\n" + extra
            with self.assertRaisesRegex(apt.Error, "other packages"):
                apt.plan("26.2.0", [])

    def test_apt_failure_stops_the_upgrade(self):
        self.run.side_effect = subprocess.CalledProcessError(100, "apt-get")
        with self.assertRaises(subprocess.CalledProcessError):
            apt.check({}, {}, "auto")
        self.probe.assert_called_once_with({}, recover=True)

if __name__ == "__main__":
    unittest.main()
