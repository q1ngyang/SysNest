# SPDX-License-Identifier: GPL-3.0-only
import base64
from contextlib import ExitStack, redirect_stdout
import hashlib
from io import StringIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from sysnest import app_menu, apt, catalog, cli, common, guard, manager
from sysnest.common import AG, APPS, CHAT, Error


class SelectionTests(unittest.TestCase):
    def test_selection_requires_explicit_managed_apps(self):
        with self.assertRaises(Error):
            common.managed({})
        self.assertEqual(common.managed({"apps": CHAT}), (CHAT,))
        self.assertEqual(apt.selected({"apps": AG}, "auto"), (AG,))
        self.assertEqual(apt.selected({"apps": "all"}, "auto"), APPS)
        self.assertEqual(apt.selected({"apps": "all"}, "check", AG), (AG,))
        self.assertEqual(apt.selected({"apps": AG}, "update", "all"), (AG,))
        for cfg, choice in [({"apps": CHAT}, AG), ({"apps": AG}, CHAT), ({"apps": "all"}, "unknown")]:
            with self.assertRaises(Error):
                apt.selected(cfg, "check", choice)

    def test_force_and_recover_are_chatgpt_only(self):
        for mode in ("force", "recover"):
            self.assertEqual(apt.selected({"apps": "all"}, mode), (CHAT,))
            for choice in (AG, "all"):
                with self.assertRaises(Error):
                    apt.selected({"apps": "all"}, mode, choice)
            with self.assertRaises(Error):
                apt.selected({"apps": AG}, mode)
            with self.assertRaises(Error):
                apt.check({}, {}, mode, AG)

    def test_scope_and_menu(self):
        parser = cli.parser()
        self.assertEqual(parser.parse_args(["client", AG]).choice, AG)
        self.assertEqual(parser.parse_args(["apps", "all", "--yes"]).choice, "all")
        self.assertEqual(parser.parse_args(["update", "--app", AG]).app, AG)
        with patch.object(Path, "exists", return_value=False), patch("builtins.input", side_effect=["a", "2", "1", "0", "0", "0"]), \
                patch.object(catalog, "detect", return_value=catalog.Local("", "APT")), \
                patch.object(catalog, "latest", return_value="2.0"), \
                patch.object(cli, "client", return_value=0) as client, redirect_stdout(StringIO()):
            self.assertEqual(cli.menu(parser), 0)
            client.assert_called_once_with(AG, None)

    def test_combined_install_only_on_command_line(self):
        self.addCleanup(common.set_language, common.language())
        for lang, label in (("en", "Install ChatGPT and Antigravity App"),
                            ("zh", "安装 ChatGPT 和 Antigravity App")):
            common.set_language(lang)
            with redirect_stdout(StringIO()) as output:
                app_menu.index()
            self.assertNotIn(label, output.getvalue())
            self.assertIn("6  Oh My Zsh", output.getvalue())
            args = cli.parser().parse_args(["client", "all"])
            self.assertEqual(common.targets(args.choice), (CHAT, AG))

    def test_app_installer_cannot_be_forced_by_plain_stdin(self):
        with patch.object(apt, "present", return_value=False), patch.object(apt, "architecture"), \
                patch.object(cli.sys.stdin, "isatty", return_value=False), patch.object(cli.subprocess, "run") as launch, \
                self.assertRaises(Error), redirect_stdout(StringIO()):
            cli.client("all", "/cache")
        launch.assert_not_called()

    def test_already_installed_never_downloads_or_runs_sudo(self):
        with patch.object(apt, "present", return_value=True), patch.object(cli.subprocess, "run") as run, \
                redirect_stdout(StringIO()):
            self.assertEqual(cli.client("all"), 0)
            self.assertTrue(apt.install_client({}, AG, Mock()))
            run.assert_not_called()

    def test_query_failure_is_distinct_from_absent(self):
        for code, out, msg, expected in [(0, "install ok installed", "", True),
                                         (0, "hold ok installed", "", True),
                                         (0, "install ok half-installed", "", True),
                                         (0, "deinstall ok config-files", "", False),
                                         (1, "", "dpkg-query: no packages found matching antigravity-app", False)]:
            with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], code, out, msg)):
                self.assertIs(apt.present(AG), expected)
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 2, "", "invalid")), \
                self.assertRaises(subprocess.CalledProcessError):
            apt.present(CHAT)

    def test_no_dependency_on_chatgpt_for_ag_only(self):
        self.assertNotIn(str(common.CLI).encode(), manager.SERVICE_DATA)
        with patch.object(apt, "ready", side_effect=[Error("absent"), "2.0"]):
            self.assertEqual(cli.available(), (AG,))


class GoogleTests(unittest.TestCase):
    def test_exact_source_supported_architectures(self):
        for arch in ("amd64", "arm64"):
            key = f"signed-by={common.KEYS[AG]}"
            line = f"deb [{key}] {common.REPOS[AG]}/ antigravity-app-debian main"
            for fields in [key, f"arch={arch} {key}", f"{key} arch={arch}"]:
                apt.validate_source(arch, "# apt\n" + line.replace(key, fields), AG)
            for changed in [line + "\n" + line, line.replace("https", "http"),
                            line.replace("antigravity-app-debian", "antigravity-debian"),
                            line.replace(key, "trusted=yes " + key), line.replace(key, "signed-by=/wrong"),
                            line.replace(key, f"arch=i386 {key}"), "", line.replace("main", "testing")]:
                with self.assertRaises(Error):
                    apt.validate_source(arch, changed, AG)

    def test_all_helpers_and_deleted_binaries_are_busy(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            directory = root / "112"
            directory.mkdir()
            exe = directory / "exe"
            for path in (common.AG_EXE, common.EXECUTABLES[AG][-1], "/opt/Antigravity/other (deleted)"):
                exe.symlink_to(path)
                self.assertTrue(apt.antigravity_running(root))
                exe.unlink()
            for path in ("/usr/share/antigravity/antigravity", "/opt/Antigravity-other/program", common.CLI):
                exe.symlink_to(path)
                self.assertFalse(apt.antigravity_running(root))
                exe.unlink()
            with patch("os.readlink", side_effect=PermissionError):
                (directory / "comm").write_text("language_server\n")
                self.assertTrue(apt.antigravity_running(root))

    def test_independent_clock_resets_on_open_long_gap_and_reboot(self):
        cfg, status = {"idle_minutes": 30}, {}
        with patch.object(apt, "antigravity_running", return_value=False) as running, \
                patch.object(guard.time, "clock_gettime") as clock, patch.object(guard, "boot_id", return_value="one") as boot:
            for t in range(0, 1801, 60):
                clock.return_value = t
                self.assertEqual(apt.antigravity_ready(cfg, status, False), t == 1800)
            running.return_value = True
            self.assertFalse(apt.antigravity_ready(cfg, status, True))
            self.assertNotIn("idle", status)
            running.return_value = False
            self.assertTrue(apt.antigravity_ready(cfg, status, True))
            for t in (1900, 1960, 2200):
                clock.return_value = t
                self.assertFalse(apt.antigravity_ready(cfg, status, False))
            self.assertEqual(status["idle"]["seconds"], 0)
            boot.return_value = "two"
            clock.return_value += 60
            self.assertFalse(apt.antigravity_ready(cfg, status, False))
            self.assertEqual(status["idle"]["seconds"], 0)

    def test_independent_status_and_retry_on_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(apt, "STATE", Path(tmp)), \
                patch.object(apt, "load_config", return_value={"apps": "all"}), \
                patch.object(apt, "present", return_value=True), \
                patch.object(apt, "check", side_effect=[Error("offline", "网络不可用"), "up_to_date"]) as check, \
                redirect_stdout(StringIO()):
            self.assertEqual(apt.worker("auto"), 1)
            self.assertEqual([c.args[-1] for c in check.call_args_list], list(APPS))
            self.assertEqual(common.read(apt.status_file(CHAT))["error"], "offline")
            self.assertEqual(common.read(apt.status_file(CHAT))["error_zh"], "网络不可用")
            self.assertNotIn("failure_at", common.read(apt.status_file(AG)))
            self.assertEqual(common.read(apt.status_file(AG))["outcome"], "up_to_date")
            check.side_effect = ["waiting_for_idle", "upgraded"]
            self.assertEqual(apt.worker("update"), 75)
            self.assertNotIn("error_zh", common.read(apt.status_file(CHAT)))
            self.assertEqual(common.read(apt.status_file(AG))["last_manual"]["outcome"], "upgraded")

    def test_cache_and_sources_do_not_overlap(self):
        cfg = {"cache_base": "/var/cache", "cache_mount": "/"}
        self.assertNotEqual(apt.cache_dir(cfg, AG), apt.cache_dir(cfg, CHAT))
        for app in APPS:
            opts = apt.options(apt.cache_dir(cfg, app), app)
            self.assertIn("Dir::Etc::sourceparts=-", opts)
            self.assertIn(f"Dir::Etc::sourcelist={common.SOURCES[app]}", opts)
            self.assertIn(f"Dir::State::lists={apt.cache_dir(cfg, app)}/lists", opts)


class AntigravityUpdateTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        cache = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(apt, "check_source", return_value="amd64"))
        stack.enter_context(patch.object(apt, "save"))
        stack.enter_context(patch.object(apt, "prepare", return_value=("amd64", cache)))
        stack.enter_context(patch.object(apt, "probe", side_effect=AssertionError("called Codex")))
        self.running = stack.enter_context(patch.object(apt, "antigravity_running", return_value=False))
        self.installed = stack.enter_context(patch.object(apt, "installed", return_value="2.0"))
        stack.enter_context(patch.object(apt, "candidate", return_value="2.1"))
        self.run = stack.enter_context(patch.object(apt, "run", side_effect=self.command))

    @staticmethod
    def command(argv, **kwargs):
        if "-s" in argv:
            return "Inst antigravity-app [2.0] (2.1 stable [amd64])\nConf antigravity-app (2.1 stable [amd64])"
        return ""

    def installs(self):
        return [item.args[0] for item in self.run.call_args_list if "install" in item.args[0]]

    def test_running_refuses_even_manual(self):
        self.running.return_value = True
        for mode in ("auto", "update"):
            self.assertEqual(apt.check({}, {}, mode, AG), "waiting_for_exit")
        self.assertFalse(self.installs())

    def test_closed_must_wait_before_auto(self):
        self.assertEqual(apt.check({"idle_minutes": 30}, {}, "auto", AG), "waiting_for_idle")
        self.assertFalse(self.installs())

    def test_reopen_during_download_stops_before_dpkg(self):
        self.running.side_effect = [False, True]
        self.assertEqual(apt.check({}, {}, "update", AG), "activity_after_download")
        self.assertFalse(any("--no-download" in a for a in self.installs()))

    def test_manual_can_pin_google_package_and_only_that_package(self):
        self.installed.side_effect = ["2.0", "2.0", "2.1"]
        self.assertEqual(apt.check({}, {}, "update", AG), "upgraded")
        self.assertEqual(self.running.call_count, 2)
        for argv in self.installs():
            for flag in (*apt.OPTIONS, "Dir::Etc::sourceparts=-",
                         "Dir::Etc::sourcelist=/etc/apt/sources.list.d/antigravity-app.list"):
                self.assertIn(flag, argv)
            self.assertEqual(argv[-2:], ["install", "antigravity-app=2.1"])
        self.assertIn("--no-download", self.installs()[-1])

    def test_check_has_no_runtime_or_download_side_effects(self):
        self.assertEqual(apt.check({}, {}, "check", AG), "simulation_ok")
        self.running.assert_not_called()
        self.assertEqual(len(self.installs()), 1)
        self.assertIn("-s", self.installs()[0])


class BootstrapTests(unittest.TestCase):
    def test_packaged_public_keyring_digests(self):
        for app, expected in ((AG, "a22e1a7885381e4005b61884a5205892c39d15f5c262555e38b4fe5402ca8895"),
                              (CHAT, "23e2cfbdef6afe95505f9e95a2cb63585da7ffe9b06a51ec08a32407c847d596")):
            self.assertEqual(hashlib.sha256(base64.b64decode(common.PUBLIC_KEYS[app], validate=True)).hexdigest(),
                             expected)

    def test_temporary_source_is_scoped_and_explicit(self):
        with tempfile.TemporaryDirectory() as td, patch.object(apt, "directories"), \
                patch.object(apt, "refresh"), patch.object(apt, "candidate", return_value="2.1"), \
                patch.object(apt, "run") as shell:
            cache = Path(td)
            for app in APPS:
                shell.return_value = "Architecture: arm64\nSHA256: " + "e" * 64 + "\n"
                opts, ver, checksum = apt.bootstrap_index(cache, app, "arm64")
                self.assertIn(f"Dir::Etc::sourcelist={cache}/vendor.list", opts)
                self.assertIn("Dir::Etc::sourceparts=-", opts)
                self.assertEqual((cache / "vendor.list").read_text(),
                                 f"deb [arch=arm64 signed-by={cache}/vendor.gpg] "
                                 f"{common.REPOS[app]}/ {common.SUITES[app]} main\n")
                self.assertEqual((ver, checksum), ("2.1", "e" * 64))
                shell.return_value = "Architecture: amd64\n"
                with self.assertRaises(Error):
                    apt.bootstrap_index(cache, app, "arm64")

    def test_wrong_download_or_package_rejected(self):
        with tempfile.TemporaryDirectory() as td, patch.object(apt, "trusted"), patch.object(apt, "run") as shell:
            cache = Path(td)
            (cache / "app.deb").write_bytes(b"data")
            with self.assertRaisesRegex(Error, "SHA-256"):
                apt.download_client(cache, AG, "amd64", [], "2.1", "1" * 64)
            shell.side_effect = ["", "antigravity-app", "2.1", "arm64"]
            with self.assertRaisesRegex(Error, "Architecture"):
                apt.download_client(cache, AG, "amd64", [], "2.1", hashlib.sha256(b"data").hexdigest())

    def test_only_new_deps_and_exact_version(self):
        good = "Inst other (1 stable)\nInst chatgpt (2.0 local)\nConf other (1)\nConf chatgpt (2.0)\n"
        self.assertEqual(apt.new_packages(good, CHAT, "2.0"), {"other": "1", "chatgpt": "2.0"})
        for bad in [good.replace("2.0", "1.0"), good.replace("other (1 stable)", "other [0] (1 stable)"),
                    good + "Remv app", good + "Purg app", good + "Conf pending", good.replace("Conf ", "Skip ")]:
            with self.assertRaises(Error):
                apt.new_packages(bad, CHAT, "2.0")

    def test_cancel_recheck_and_success(self):
        good = "Inst antigravity-app (2.1 local)\nConf antigravity-app (2.1 local)\n"
        changed = good + "Inst new (1 local)\nConf new (1 local)\n"
        for confirm, second in [(False, good), (True, changed), (True, good)]:
            with ExitStack() as stack:
                tmp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
                stack.enter_context(redirect_stdout(StringIO()))
                stack.enter_context(patch.object(apt, "SOURCES", {AG: tmp / "none"}))
                stack.enter_context(patch.object(apt, "KEYS", {AG: tmp / "missing"}))
                for name, value in (("present", False), ("installed", "2.1"), ("ready", "2.1"),
                                    ("architecture", "amd64"), ("cache_dir", tmp / "cache"), ("ensure_dir", None),
                                    ("bootstrap_index", ([], "2.1", "abcd")), ("download_client", tmp / "client.deb")):
                    stack.enter_context(patch.object(apt, name, return_value=value))
                shell = stack.enter_context(patch.object(apt, "run", side_effect=["", good, second, ""]))
                if second == changed:
                    with self.assertRaisesRegex(Error, "plan changed"):
                        apt.install_client({}, AG, lambda _: confirm)
                else:
                    self.assertIs(apt.install_client({}, AG, lambda _: confirm), confirm)
                writes = [call for call in shell.call_args_list if "-y" in call.args[0]]
                self.assertEqual(len(writes), int(confirm and second == good))
                self.assertEqual(list(tmp.iterdir()), [])
