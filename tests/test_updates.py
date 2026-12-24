# SPDX-License-Identifier: GPL-3.0-only
"""Offline update tests. Never enable host services, refresh APT or contact GitHub."""
from contextlib import ExitStack, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from tools.refresh_installer import refresh
from sysnest import VERSION, bundle, cli, common, manager, schedule, self_update as release, system_updates as packages

ROOT = Path(__file__).resolve().parents[1]
REPO = "example/sysnest"


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.text = (ROOT / "install.sh").read_text()
        self.info = dict(bundle.parse_installer(self.text), repository=REPO)
        self.files = {name: (ROOT / name).read_bytes() for name in bundle.FILES}

    def archive(self, files=None):
        buf = BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for path, data in (files or self.files).items():
                z.writestr("sysnest-master/" + path, data)
            z.writestr("sysnest-master/README.md", b"docs-only change")
            z.writestr("sysnest-master/../escaped", b"ignored")
        return buf.getvalue()

    def test_check_is_data_only_and_uses_no_release_or_api(self):
        with patch.object(bundle, "github") as github, patch.object(subprocess, "run") as launch:
            opener = github.return_value
            opener.open.return_value = BytesIO(b"exit 1\n" + self.text.encode())
            info = release.latest(REPO)
            self.assertEqual(bundle.update_fields(info), bundle.update_fields(self.info))
            self.assertEqual(opener.open.call_args.args[0], f"https://raw.githubusercontent.com/{REPO}/master/install.sh")
            self.assertEqual(opener.open.call_count, 1)
            opener.open.return_value = BytesIO("# Changelog\n## 2.3.0\n\033[31m你好\nOK\007\n## Old\n".encode())
            notes = release.changelog(REPO)
            self.assertIn("你好", notes)
            self.assertNotIn("Old", notes)
            self.assertNotIn("\033", notes)
            self.assertNotIn("\007", notes)
            self.assertTrue(opener.open.call_args.args[0].endswith("/master/CHANGELOG.md"))
            launch.assert_not_called()
            missing = HTTPError("", 404, "", {}, None)
            opener.open.side_effect = [OSError(), missing, BytesIO(b"broken"), BytesIO(b"x" * 65537), BytesIO(b"")]
            for _ in range(5):
                with self.assertRaises(common.Error):
                    release.latest(REPO)
            self.assertTrue(missing.closed)
        with self.assertRaises(common.Error):
            release.latest("")

    def test_metadata_validation_and_revision_refresh(self):
        self.assertGreater(bundle.version("2.10.0"), bundle.version("2.9.11"))
        info = bundle.update_fields(self.info)
        for change in [{"revision": True}, {"revision": 0}, {"revision": 2**60}, {"version": "../bad"},
                       {"source_sha256": "0" * 63}, {"signature": "%"}, {"url": "https://example.invalid"}]:
            line = json.dumps({**info, **change}, separators=(",", ":"))
            with self.assertRaises(common.Error):
                bundle.parse_installer("sysnest_update = " + line)
        for text in (self.text * 2, "sysnest_update = __import__('sys').exit()", '{"tag_name":"v3.0.0"}'):
            with self.assertRaises(common.Error):
                bundle.parse_installer(text)
        prior = dict(info, source_sha256="a" * 64, signature="YQ==")
        old = "sysnest_update = " + json.dumps(prior, separators=(",", ":"))
        new = refresh(old, REPO)
        refreshed = bundle.parse_installer(new)
        self.assertEqual(refreshed, dict(info, revision=prior["revision"] + 1, signature=""))
        self.assertEqual(refresh(new, REPO), new)
        self.assertTrue(release.newer(refreshed, prior))
        self.assertFalse(release.newer(prior, refreshed))
        with self.assertRaises(common.Error):
            release.newer(prior, info)

    def test_notes_match_the_terminal_language(self):
        self.addCleanup(common.set_language, common.language())
        notes = "## 2.3.0\n修复\n### English\nFixes\n## Older\nOld".encode()
        with patch.object(release, "download", return_value=notes):
            common.set_language("en")
            self.assertEqual(release.changelog(REPO), "Fixes")
            common.set_language("zh")
            self.assertEqual(release.changelog(REPO), "2.3.0\n修复")

    def test_ignore_old_release_cache_and_retain_last_good_check_offline(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(schedule, "ROOT", Path(tmp)), \
                patch.object(release, "cache_path", return_value=Path(tmp) / "release.json"), \
                patch.object(schedule, "ensure_dir"), patch.object(release, "download") as download:
            common.write(release.cache_path(), dict(repository=REPO, version="9.0.0", tag="v9.0.0", at=1))
            self.assertEqual(release.cached(REPO), {})
            download.side_effect = [self.text.encode(), common.Error("offline")]
            result = release.check(REPO)
            with self.assertRaises(common.Error):
                release.check(REPO)
            self.assertEqual(release.cached(REPO), result)
            self.assertEqual(release.cached("fork/sysnest"), {})

    def test_archive_must_match_reviewed_runtime_not_branch_tip_or_docs(self):
        with patch.object(bundle, "github") as github:
            opener = github.return_value
            opener.open.return_value = BytesIO(self.archive())
            data = release.fetch(self.info)
            self.assertEqual(data, bundle.build(ROOT, REPO))
            self.assertEqual(opener.open.call_args.args[0],
                             f"https://codeload.github.com/{REPO}/zip/refs/heads/master")
            changed = dict(self.files, **{".vimrc": b"newer branch tip"})
            partial = dict(self.files)
            del partial["sysnest/cli.py"]
            for payload in (self.archive(changed), self.archive(partial), b"broken", b"x" * 4_000_001):
                opener.open.return_value = BytesIO(payload)
                with self.assertRaises(common.Error):
                    release.fetch(self.info)
            opener.open.return_value = BytesIO(self.archive())
            with self.assertRaisesRegex(common.Error, "version mismatch"):
                release.fetch(dict(self.info, version="99.0.0"))
        with patch.object(release, "download") as download, self.assertRaises(common.Error):
            release.fetch(dict(self.info, signature=""), "required")
        download.assert_not_called()

    def test_forward_module_addition_verified_but_not_imported(self):
        files = {**self.files, "sysnest/future.py": b"raise AssertionError('do not execute during preview')"}
        info = dict(self.info, source_sha256=bundle.runtime_digest(files))
        data = bundle.from_archive(self.archive(files), REPO, info)
        self.assertEqual(bundle.inspect(data), info)
        with self.assertRaises(common.Error):
            bundle.from_archive(self.archive(files), REPO, self.info)

    def test_manual_update_and_no_change_use_new_record_not_cached_data(self):
        current = dict(self.info)
        candidate = dict(current, revision=current["revision"] + 1)
        with patch.object(sys, "argv", [str(cli.BIN)]), patch.object(release, "origin", return_value=current), \
                patch.object(release, "preferences", return_value={}), patch.object(cli, "manage") as manage, \
                patch.object(release, "check", side_effect=[current, candidate]), \
                patch.object(release, "download", return_value=self.archive()) as download, redirect_stdout(StringIO()):
            args = cli.parser().parse_args(["upgrade", "-y"])
            self.assertEqual(cli.upgrade(args), 0)
            manage.assert_not_called()
            download.assert_not_called()
            cli.upgrade(args)
            download.assert_called_once_with(REPO, None, 4_000_000, 60)
            self.assertEqual(bundle.inspect(manage.call_args.kwargs["payload"]), candidate)

    @unittest.skipUnless(os.access(release.OPENSSL, os.X_OK), "openssl required")
    def test_real_signature_build_verify_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp)
            key = dest / "test-only.pem"
            subprocess.run([release.OPENSSL, "genpkey", "-algorithm", "RSA", "-pkeyopt",
                            "rsa_keygen_bits:2048", "-out", key], check=True, capture_output=True)
            public = subprocess.check_output([release.OPENSSL, "pkey", "-in", key, "-pubout"])
            with self.assertRaises(common.Error):
                release.public_key(key.read_bytes())
            subprocess.run([sys.executable, "-IB", ROOT / "tools/build.py", dest, "--repository", REPO,
                            "--signing-key", key], check=True, capture_output=True)
            data = (dest / "sysnest.pyz").read_bytes()
            signature = (dest / "sysnest.pyz.sig").read_bytes()
            pem = release.public_key(public)
            release.verify_signature(data, signature, pem)
            with self.assertRaises(common.Error):
                release.verify_signature(data + b"x", signature, pem)
            with self.assertRaises(common.Error):
                release.verify_signature(data, b"", pem)
            text = refresh(self.text, REPO, key)
            info = dict(bundle.parse_installer(text), repository=REPO)
            self.assertEqual(info["revision"], self.info["revision"])
            self.assertEqual(refresh(text, REPO), text)
            with patch.object(release, "download", return_value=self.archive()):
                self.assertEqual(bundle.inspect(release.fetch(info, pem)), info)
            with patch.object(release, "download") as download:
                for change in [{"revision": info["revision"] + 1}, {"version": "99.0.1"},
                               {"source_sha256": "0" * 64}, {"repository": "other/repo"}, {"signature": ""}]:
                    with self.assertRaises(common.Error):
                        release.fetch({**info, **change}, pem)
                download.assert_not_called()

    def test_cancellation_and_first_use_require_trust_before_privilege(self):
        with patch.object(release, "origin", return_value={"repository": REPO, "version": VERSION}), \
                patch.object(release, "preferences", return_value={}), patch.object(cli, "manage") as manage, \
                patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value=""), \
                redirect_stdout(StringIO()):
            self.assertEqual(cli.upgrade(cli.parser().parse_args(["upgrade", "--auto", "on"])), 1)
            with self.assertRaises(common.Error):
                cli.upgrade(cli.parser().parse_args(["upgrade", "--auto", "on", "--yes"]))
            self.assertEqual(cli.apt_updates(cli.parser().parse_args(["apt", "security"])), 1)
            with self.assertRaises(common.Error):
                cli.apt_updates(cli.parser().parse_args(["apt", "check", "05:30"]))
            manage.assert_not_called()

    def test_english_ascii_and_chinese_routes(self):
        self.addCleanup(common.set_language, common.language())
        for lang, label in (("en", "Automatic security"), ("zh", "自动安全更新")):
            common.set_language(lang)
            with patch.object(packages, "status"), patch.object(release, "status"), \
                    patch.object(release, "preferences", return_value={"check": True}), \
                    patch("builtins.input", side_effect=["3", "3", "4", "7"]), redirect_stdout(StringIO()) as out:
                self.assertEqual(cli.submenu("s", {}), ["apt", "security"])
                self.assertEqual(cli.submenu("v", {}), ["upgrade", "--auto", "on"])
                self.assertEqual(cli.submenu("v", {}), ["upgrade", "--auto-check", "off"])
            self.assertIn(label, out.getvalue())
            self.assertEqual(out.getvalue().isascii(), lang == "en")


class TimerTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(redirect_stdout(StringIO()))
        stack.enter_context(patch.multiple(schedule, ROOT=self.root / "state", UNITS=self.root / "units",
                                           trusted=Mock(), ensure_dir=lambda p: p.mkdir(parents=True, exist_ok=True),
                                           state=Mock(return_value="inactive"), run=Mock(return_value=""),
                                           systemd=Mock(return_value=True),
                                           installation=Mock(return_value=dict(repository=REPO, version=VERSION))))
        stack.enter_context(patch.multiple(packages, POLICY=self.root / "apt/99zz-sysnest",
                                           validate=Mock(), dependencies=Mock()))
        stack.enter_context(patch.object(packages.provision, "check_platform"))
        self.systemctl = stack.enter_context(patch.object(manager, "systemctl"))
        stack.enter_context(patch.object(release, "public_key", return_value="trusted"))
        self.cancel = stack.enter_context(patch.object(schedule.subprocess, "run"))

    def test_four_channels_and_restore(self):
        schedule.UNITS.mkdir()
        unrelated = [schedule.UNITS / ("sysnest-" + job + ".timer") for job in ("update", "omz")]
        for p in unrelated:
            p.write_bytes(b"unchanged")
        release.initial_timer(dict(repository=REPO))
        self.assertEqual(release.preferences(), dict(check=True, auto=False, time="03:15"))
        release.configure("auto", True, "key")
        packages.configure("security")
        packages.configure("time", "05:02")
        packages.configure("regular")
        self.assertEqual(schedule.settings("apt"), dict(mode="regular", time="05:02"))
        self.assertIn(b"05:02:00", schedule.units("apt")[1].read_bytes())
        self.assertTrue(release.preferences()["auto"])
        with self.assertRaises(common.Error):
            release.configure("check", False)
        release.configure("auto", False)
        release.configure("check", False)
        self.assertFalse(schedule.units("self")[1].exists())
        self.assertTrue(schedule.units("apt")[1].exists())
        packages.configure("off")
        self.assertIn(b'Unattended-Upgrade "0"', packages.POLICY.read_bytes())
        self.assertFalse(schedule.units("apt")[1].exists())
        packages.configure("restore")
        self.assertFalse(packages.POLICY.exists())
        self.assertFalse(schedule.state_file("apt").exists())
        self.assertFalse(release.preferences()["check"])
        self.assertEqual([p.read_bytes() for p in unrelated], [b"unchanged"] * 2)
        self.assertFalse(any(p.name in str(self.systemctl.call_args_list) for p in unrelated))

    def test_failure_during_activation_reverts_previous_policy(self):
        packages.configure("off")
        saved = packages.POLICY.read_bytes()
        self.systemctl.side_effect = [None, None, common.Error("cannot start"), None]
        with self.assertRaises(common.Error):
            packages.configure("regular")
        self.assertEqual(schedule.settings("apt")["mode"], "off")
        self.assertEqual(packages.POLICY.read_bytes(), saved)
        self.assertFalse(schedule.units("apt")[1].exists())
        self.cancel.assert_called_once()
        schedule.checked("apt", (packages.POLICY,))

    def test_local_changes_preserved_and_jobs_refused(self):
        packages.configure("regular")
        packages.POLICY.write_text("changed locally")
        with self.assertRaises(common.Error):
            packages.configure("restore")
        with self.assertRaises(common.Error):
            packages.daily()
        self.assertEqual(packages.POLICY.read_text(), "changed locally")
        service, timer = schedule.units("self")
        timer.write_text("foreign")
        with self.assertRaises(common.Error):
            release.configure("check", True)
        self.assertFalse(service.exists())
        self.assertEqual(timer.read_text(), "foreign")

    def test_minimal_system_defers_to_menu_and_never_installs_implicitly(self):
        schedule.systemd.return_value = False
        release.initial_timer(dict(repository=REPO))
        self.assertFalse(schedule.state_file("self").exists())
        release.configure("check", True)
        with self.assertRaises(common.Error):
            release.configure("auto", True, "key")
        with self.assertRaises(common.Error):
            packages.configure("security")
        self.assertFalse(packages.POLICY.exists())
        packages.dependencies.assert_not_called()
        self.systemctl.assert_not_called()

    def test_check_only_current_version_and_open_menu_defer_installation(self):
        binary = self.root / "sysnest"
        binary.write_bytes(b"installed")
        release.configure("check", True)
        with patch.object(release, "BIN", binary), patch.object(sys, "argv", [str(binary)]), \
                patch.object(release, "check", return_value={"version": VERSION, "revision": 2, "signature": "YQ=="}) as check, \
                patch.object(release, "fetch", return_value=b"signed") as fetch, patch.object(release, "apply") as apply:
            release.daily()
            fetch.assert_not_called()
            release.configure("auto", True, "key")
            with release.menu_session(), self.assertRaises(common.Busy):
                release.daily()
            apply.assert_not_called()
            release.daily()
            fetch.assert_called_with(check.return_value, "trusted")
            apply.assert_called_once_with(b"signed")
            check.return_value = {"version": VERSION}
            release.daily()
            apply.assert_called_once()

    def test_quick_exit_reaps_background_check_and_throttles_offline_retry(self):
        binary = self.root / "sysnest"
        binary.write_bytes(b"test")
        schedule.systemd.return_value = False
        with patch.object(release, "BIN", binary), patch.object(sys, "argv", [str(binary)]), \
                patch.object(release, "origin", return_value=dict(repository=REPO, version=VERSION)), \
                patch.object(release, "cache_path", return_value=self.root / "release.json"), \
                patch.object(subprocess, "Popen") as start:
            worker = start.return_value
            worker.poll.return_value = None
            with release.menu_session():
                self.assertEqual(start.call_args.args[0][-2:], ["upgrade", "--check"])
                self.assertEqual(start.call_args.kwargs["stdin"], subprocess.DEVNULL)
            worker.terminate.assert_called_once()
            worker.wait.assert_called_once()
            with patch.object(release, "latest", side_effect=common.Error("offline")), self.assertRaises(common.Error):
                release.check(REPO)
            with release.menu_session():
                start.assert_called_once()
            release.configure("check", False)
            (self.root / "attempt.json").unlink()
            with release.menu_session():
                start.assert_called_once()

    def test_failed_dependency_install_leaves_no_apt_policy_or_timer(self):
        packages.dependencies.side_effect = common.Error("installation failed")
        with self.assertRaises(common.Error):
            packages.configure("security")
        self.assertFalse(packages.POLICY.exists())
        self.assertFalse(schedule.state_file("apt").exists())
        self.assertFalse(any(path.exists() for path in schedule.units("apt")))
        self.cancel.assert_not_called()

    def test_daily_apt_obeys_busy_and_revalidates_before_install(self):
        packages.configure("security")
        with patch("sysnest.guard.package_manager_busy", return_value=True) as busy, \
                patch.object(packages, "run") as command:
            with self.assertRaises(common.Busy):
                packages.daily()
            command.assert_not_called()
            busy.return_value = False
            packages.validate.side_effect = [None, common.Error("policy changed")]
            with self.assertRaises(common.Error):
                packages.daily()
            self.assertEqual(command.call_count, 1)
            self.assertIn("update", command.call_args.args[0])
            packages.validate.side_effect = None
            packages.daily()
            self.assertEqual(command.call_args.args[0], [packages.UPDATER, "--verbose"])

    def test_rollback_pauses_only_self_and_restores_preference_if_failed(self):
        release.configure("auto", True, "key")
        packages.configure("security")
        with patch.object(manager, "previous"), patch.object(manager, "rollback", side_effect=[common.Error("fail"), "1.0.0"]):
            with self.assertRaises(common.Error):
                release.rollback()
            self.assertTrue(release.preferences()["auto"])
            release.rollback()
        self.assertFalse(release.preferences()["auto"])
        self.assertTrue(release.preferences()["check"])
        self.assertEqual(schedule.settings("apt")["mode"], "security")


class SystemPolicyTests(unittest.TestCase):
    def test_dependency_install_removes_only_new_generated_switches(self):
        generated = b'APT::Periodic::Update-Package-Lists "1";\nAPT::Periodic::Unattended-Upgrade "1";\n'
        for prior, output in ((True, generated), (False, generated), (False, b"custom")):
            with tempfile.TemporaryDirectory() as tmp:
                config = Path(tmp) / "20auto-upgrades"
                program = Path(tmp) / "unattended-upgrade"
                if prior:
                    config.write_bytes(output)

                def apt(args, **kwargs):
                    if "install" in args:
                        program.touch()
                        if not config.exists():
                            config.write_bytes(output)

                with patch.multiple(packages, DEFAULTS=config, UPDATER=program, run=apt, trusted=Mock()):
                    packages.dependencies()
                self.assertEqual(config.exists(), prior or output != generated)

    def test_scopes_are_distribution_specific(self):
        for name in ("bookworm", "trixie", "jammy", "noble", "resolute"):
            release_info = {"ID": "debian" if name in ("bookworm", "trixie") else "ubuntu",
                            "VERSION_CODENAME": name}
            security = packages.origins("security", release_info)
            regular = packages.origins("regular", release_info)
            self.assertTrue(all("security" in src.lower() and name in src for src in security))
            self.assertTrue(set(security) < set(regular))
            self.assertTrue(any(name + "-updates" in src for src in regular))
            self.assertFalse(any("backports" in src or "proposed" in src for src in regular))

    def test_effective_apt_settings_and_overrides(self):
        with tempfile.TemporaryDirectory() as tmp:
            part = Path(tmp) / "policy"
            for mode in ("security", "regular", "off"):
                part.write_bytes(packages.policy(mode))
                # Read a private file with the distribution parser. No APT writes.
                with patch.object(packages, "run", side_effect=lambda args: common.run([*args, "-c", part])):
                    packages.validate(mode)
                    with part.open("a") as stream:
                        stream.write('APT::Periodic::Unattended-Upgrade "1";\n')
                    with self.assertRaises(common.Error):
                        packages.validate(mode)

    def test_unsafe_or_changed_plan_is_never_applied(self):
        with tempfile.TemporaryDirectory() as tmp:
            real = tempfile.TemporaryDirectory
            with patch.object(packages.provision, "check_platform"), \
                    patch.object(tempfile, "TemporaryDirectory", side_effect=lambda **kwargs: real(dir=tmp)), \
                    patch.object(packages, "run") as run, patch.object(subprocess, "run") as apply, \
                    redirect_stdout(StringIO()):
                for plan in ("Remv base", "Inst chatgpt", "Inst antigravity-app:amd64", "Inst antigravity-ide",
                             "Inst safe"):
                    run.side_effect = ["", "P=" + tmp + "/prefs", plan, "Inst other"]
                    with self.assertRaises(common.Error):
                        packages.manual(True, lambda _: True)
                run.side_effect = ["", "P=" + tmp + "/prefs", "Inst safe"]
                self.assertEqual(packages.manual(True, lambda _: False), 1)
                apply.assert_not_called()

    def test_clock_and_retry_service(self):
        for wrong in ("4:00", "05:60", "24:15", "now", "01:32\nRestart=always"):
            with self.assertRaises(common.Error):
                schedule.clock(wrong)
        for job in ("self", "apt"):
            service, timer = schedule.templates(job, "00:01").values()
            self.assertIn(b"RestartForceExitStatus=75", service)
            self.assertNotIn(b"Type=oneshot", service)
            self.assertIn(b"Persistent=true", timer)
