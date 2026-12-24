# SPDX-License-Identifier: GPL-3.0-only
from contextlib import ExitStack, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch

from sysnest import apt, common, extras as e, omz, provision


class OptionalToolsTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.addCleanup(common.set_language, common.language())
        self.root = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.stack.enter_context(redirect_stdout(StringIO()))
        self.page = ("https://edgedl.me.gvt1.com/edgedl/release2/j0qc3/antigravity/stable/"
                     "2.10.0-5643617398816768/linux-x64/Antigravity%20IDE.tar.gz")
        self.build = "2.10.0-5643617398816768"

    def test_ipquality_is_lazy_and_preserves_exit_code(self):
        with patch.object(e, "download") as fetch, patch.object(e, "ip_dependencies", return_value=[]), \
                patch.object(subprocess, "run") as run:
            self.assertEqual(e.ipquality(Mock(return_value=False), Mock()), 1)
            fetch.assert_not_called()
            run.assert_not_called()
            for lang in ("en", "zh"):
                common.set_language(lang)
                run.return_value.returncode = 17
                self.assertEqual(e.ipquality(Mock(return_value=True), Mock()), 17)
                args = run.call_args.args[0]
                self.assertEqual(args[0], "/bin/bash")
                self.assertEqual("-E" in args, lang == "en")
                self.assertIn("-n", args)
                self.assertEqual(fetch.call_args.args[3], e.IP_SHA)
                self.assertFalse(Path(args[1]).parent.exists())

    def test_refused_dependencies_and_corrupt_payload_never_execute(self):
        with patch.object(e, "ip_dependencies", return_value=["jq"]), patch.object(subprocess, "run") as run, \
                patch.object(e, "build_opener") as opener:
            opener.return_value.open.return_value = BytesIO(b"untrusted")
            with self.assertRaises(common.Error):
                e.ipquality(Mock(return_value=True), Mock())
            manage = Mock()
            with patch.object(e, "download"):
                self.assertEqual(e.ipquality(Mock(side_effect=[True, False]), manage), 1)
            manage.assert_not_called()
            run.assert_not_called()

    def test_only_official_ide_for_requested_architecture(self):
        page = self.page.replace("2.10", "2.9") + " " + self.page + " " + self.page.replace("x64", "arm")
        self.assertEqual(e.latest_ide(page, "x64"), (self.build, self.page))
        self.assertEqual(e.latest_ide(page, "arm")[1], self.page.replace("x64", "arm"))
        for bad in (self.page.replace("edgedl.me.gvt1.com", "example.com"), self.page.replace("IDE", "App")):
            with self.assertRaises(common.Error):
                e.latest_ide(bad, "x64")

    def archive(self, dest, bad=None, version="2.10.0"):
        with tarfile.open(dest, "w:gz") as tar:
            for name in ("antigravity-ide", "bin/antigravity-ide", "resources/app/product.json"):
                f = tarfile.TarInfo("Antigravity IDE/" + name)
                raw = json.dumps({"applicationName": "antigravity-ide", "ideVersion": version}).encode()
                f.size, f.mode = len(raw), 0o6755
                tar.addfile(f, BytesIO(raw))
            if bad:
                tar.addfile(bad)

    def test_ide_rejects_escape_links_and_wrong_build(self):
        for kind in ("traversal", "link", "version"):
            tree = self.root / kind
            tree.mkdir()
            path = self.root / "test.tar.gz"
            bad = tarfile.TarInfo("Antigravity IDE/../outside")
            if kind == "link":
                bad.name, bad.type, bad.linkname = "Antigravity IDE/external", tarfile.SYMTYPE, "/outside"
            self.archive(path, bad if kind != "version" else None, "0.0.1" if kind == "version" else "2.10.0")
            with self.assertRaises(common.Error):
                e.extract_ide(path, tree, self.build)
            self.assertFalse((self.root / "outside").exists())

    def test_ide_install_then_verified_update_preserves_previous_and_unmanaged_files(self):
        def fetch(url, path, limit, expected=None):
            if url == e.IDE_PAGE:
                path.write_text(self.page)
            else:
                self.assertRegex(expected, "^[a-f0-9]{64}$")
                self.archive(path, version=self.page.split("/stable/")[1].split("-")[0])
        launcher = self.root / ".local/bin/antigravity-ide"
        with patch.object(e.platform, "machine", return_value="x86_64"), patch.object(Path, "home", return_value=self.root), \
                patch.object(e, "download", side_effect=fetch), patch.object(e, "running_under", return_value=False):
            yes = Mock(return_value=True)
            self.assertEqual(e.ide("check", None, yes), 0)
            self.assertFalse(launcher.exists())
            self.assertEqual(e.ide("install", None, yes), 0)
            old = launcher.resolve(strict=True)
            self.assertEqual(old.stat().st_mode & 0o7777, 0o755)
            self.page = self.page.replace("2.10", "2.11")
            with self.assertRaises(common.Error):
                e.ide("update", None, yes)
            self.assertEqual(old, launcher.resolve())
            self.assertEqual(e.ide("update", "a"*64, yes), 0)
            self.assertTrue(old.is_file())
            self.assertNotEqual(old, launcher.resolve(strict=True))
            launcher.unlink()
            launcher.write_text("custom")
            with self.assertRaises(common.Error):
                e.ide("update", None, yes)
            self.assertEqual(launcher.read_text(), "custom")

    def test_omz_updated_tree_does_not_reinstall_old_pin(self):
        runtime = self.root / "shared"
        runtime.mkdir()
        for rel in ("oh-my-zsh.sh", "themes/candy.zsh-theme", "plugins/git/git.plugin.zsh"):
            item = runtime / rel
            item.parent.mkdir(parents=True, exist_ok=True)
            item.write_text("present")
        (runtime / ".sysnest-revision").write_text("f"*40)
        (runtime / ".sysnest-sha256").write_text("a"*64)
        with patch.object(provision, "OMZ", runtime), patch.object(provision, "trusted"), \
                patch.object(provision, "ensure_dir"), patch.object(provision, "urlopen") as fetch:
            provision.install_omz()
            self.assertEqual(provision.omz_revision(), "f"*40)
            fetch.assert_not_called()

    def test_omz_timer_roundtrip_and_failed_enable(self):
        units = {self.root / p.name: data for p, data in omz.UNITS_DATA.items()}
        timer = self.root / omz.TIMER.name
        with patch.object(omz, "UNITS_DATA", units), patch.object(omz, "TIMER", timer), \
                patch.object(omz, "trusted"), patch.object(omz, "ensure_dir"), \
                patch.object(omz.manager, "verify_command"), patch.object(omz.manager, "verify"), \
                patch.object(Path, "is_dir", return_value=True), patch.object(omz.manager, "systemctl") as ctl:
            omz.timer(True)
            self.assertIn(b"OnCalendar=daily", timer.read_bytes())
            ctl.assert_called_with("enable", "--now", timer.name)
            timer.write_text("custom")
            with self.assertRaises(common.Error):
                omz.timer(False)
            timer.write_bytes(units[timer])
            omz.timer(False)
            self.assertFalse(any(p.exists() for p in units))
            ctl.side_effect = [None, OSError(), None, None]
            with self.assertRaises(OSError):
                omz.timer(True)
            self.assertFalse(any(p.exists() for p in units))

    def test_omz_git_mismatch_preserves_tree(self):
        runtime = self.root / "shared"
        runtime.mkdir()
        (runtime / "keep").touch()
        with patch.object(provision, "OMZ", runtime), patch.object(omz, "git", return_value="b"*40), \
                self.assertRaises(common.Error):
            omz.upgrade("a"*40, "c"*40)
        self.assertEqual([p.name for p in runtime.iterdir()], ["keep"])

    def test_standalone_check_no_install_and_active_update_deferred(self):
        with patch.object(apt, "cache_dir", return_value=self.root / "cache"), patch.object(apt, "ensure_dir"), \
                patch.object(apt, "architecture", return_value="amd64"), patch.object(apt, "present", return_value=True), \
                patch.object(apt, "ready", return_value="1.0"), patch.object(apt, "run") as run, \
                patch.object(apt, "bootstrap_index", return_value=([], "2.0", "hash")), \
                patch.object(apt, "other_account_active", return_value=True):
            self.assertEqual(apt.one_off({}, common.CHAT, "check", Mock()), 0)
            run.assert_not_called()
            with self.assertRaises(common.Error):
                apt.one_off({}, common.CHAT, "update", Mock())
            self.assertEqual(run.call_count, 1)
            self.assertIn("--compare-versions", run.call_args.args[0])
