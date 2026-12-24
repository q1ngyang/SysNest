# SPDX-License-Identifier: GPL-3.0-only
"""App navigation, publisher installs, and removal confined to fixtures."""
from contextlib import ExitStack, redirect_stdout
import gzip
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from sysnest import app_menu, apt, catalog, cli, common, extras, native, omz, provision
from sysnest.catalog import Local
from sysnest.common import AG, CHAT, Busy, Error


class Isolated(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.addCleanup(common.set_language, common.language())
        self.home = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.stack.enter_context(patch.dict(os.environ, HOME=str(self.home), PATH=str(self.bin),
                                           CODEX_HOME="", CODEX_INSTALL_DIR="", ZSH="", ZDOTDIR="",
                                           SYSNEST_IDE_DIR=""))
        self.stack.enter_context(patch.object(provision, "OMZ", self.home / "system/share"))
        self.stack.enter_context(patch.object(cli, "MANIFEST", self.home / "manifest"))
        self.stack.enter_context(patch.object(cli.manager, "command_record", return_value=self.home / "record"))
        self.stack.enter_context(patch.object(cli.self_update, "notify"))
        self.text = self.stack.enter_context(redirect_stdout(StringIO()))
        self.yes = Mock(return_value=True)
        common.set_language("en")


class NavigationTests(Isolated):
    def test_six_pages_local_official_and_actions(self):
        for lang in ("en", "zh"):
            common.set_language(lang)
            with patch.object(catalog, "latest", return_value="2.2.1") as latest, \
                    patch.object(catalog, "detect", return_value=Local("", "Publisher")), \
                    patch.object(cli, "manage") as manage, \
                    patch("builtins.input", side_effect=["a", *[x for i in range(1, 7) for x in (str(i), "0")], "0", "0"]):
                with redirect_stdout(StringIO()) as output:
                    self.assertEqual(cli.menu(cli.parser()), 0)
            self.assertEqual(output.getvalue().isascii(), lang == "en")
            self.assertEqual(output.getvalue().count("2.2.1"), 6)
            self.assertEqual(output.getvalue().count("Not installed" if lang == "en" else "未安装"), 6)
            self.assertEqual([c.args[0] for c in latest.call_args_list], list(app_menu.ORDER))
            manage.assert_not_called()

    def test_action_does_not_jump_to_main_or_install_duplicate(self):
        states = [Local("", "Google"), Local("1.2.3", "Google"), Local("", "Google")]
        with patch.object(catalog, "detect", side_effect=states), patch.object(catalog, "latest", return_value="1.2.3"), \
                patch.object(cli, "dispatch", return_value=0) as action, \
                patch("builtins.input", side_effect=["1", "1", "U", "0"]):
            app_menu.page("agy", cli.parser())
        self.assertEqual([call.args[0].action for call in action.call_args_list], ["install", "uninstall"])
        self.assertIn("No newer version", self.text.getvalue())
        self.assertIn("Uninstall, keep settings", self.text.getvalue())

    def test_offline_language_switch_refresh_and_version_comparison(self):
        with patch.object(catalog, "detect", return_value=Local("1.2.3", "OpenAI")), \
                patch.object(catalog, "latest", side_effect=[Error("offline"), "1.10.0"]) as latest, \
                patch("builtins.input", side_effect=["L", "2", "R", "0"]):
            app_menu.page("codex", cli.parser())
        self.assertEqual(latest.call_count, 2)
        for label in ("Unavailable", "Uninstall", "查询失败", "1.10.0", "可升级", "启动 CLI"):
            self.assertIn(label, self.text.getvalue())

    def test_hold_ambiguous_files_and_failed_detection_never_offer_changes(self):
        for info in [None, Local("1.0", "APT", blocked=("on hold", "锁定")), Local("", "Git", blocked=native.UNKNOWN)]:
            keys = app_menu.render(CHAT, info, "2.0", False, "error")
            self.assertEqual(set(keys), {"r", "0"})

    def test_routes_and_chatgpt_only_backend(self):
        for app in app_menu.ORDER:
            old = Local("1.0.0", "Google")
            actions = app_menu.render(app, old, "1.2.3", False, "")
            self.assertEqual(actions["1"], "update")
            self.assertEqual(actions["u"], "uninstall")
            for action in ("install", "update", "uninstall"):
                parsed = cli.parser().parse_args(app_menu.route(app, action, old))
                self.assertNotEqual(parsed.cmd, "uninstall")
        self.assertNotIn("b", app_menu.render(CHAT, old, "1.0.0", False, ""))
        self.assertEqual(app_menu.render(CHAT, old, "1.0.0", True, "")["b"], "backend")
        with patch.object(catalog, "detect", return_value=old), patch.object(catalog, "latest", return_value="1.0.0"), \
                patch.object(cli, "dispatch", return_value=0) as action, patch.object(app_menu, "CONFIG", cli.MANIFEST), \
                patch("builtins.input", side_effect=["B", "2", "0"]):
            cli.MANIFEST.write_text('{"apps":"chatgpt"}')
            app_menu.page(CHAT, cli.parser())
        self.assertEqual(action.call_args.args[0].cmd, "recover")

    def test_apt_metadata_filters_package_arch_and_uses_dpkg_order(self):
        raw = ("Package: antigravity-app\nVersion: 2.9.0\nArchitecture: amd64\n\n"
               "Package: antigravity-app\nVersion: 2.10.0\nArchitecture: amd64\n\n"
               "Package: antigravity-app\nVersion: 2.99.0\nArchitecture: arm64\n\n"
               "Package: other\nVersion: 6.2.1\nArchitecture: amd64\n").encode()
        with patch.object(apt, "architecture", return_value="amd64"), patch.object(catalog, "metadata") as get:
            get.return_value = raw
            self.assertEqual(catalog.desktop_latest(AG), "2.10.0")
            self.assertTrue(get.call_args.args[0].endswith("/Packages"))
            get.return_value = gzip.compress(raw.replace(b"antigravity-app", b"chatgpt"))
            self.assertEqual(catalog.desktop_latest(CHAT), "2.10.0")
            self.assertTrue(get.call_args.args[0].endswith("/Packages.gz"))
            get.return_value = b"Package: unrelated"
            with self.assertRaises(Error):
                catalog.desktop_latest(AG)


class PublisherTests(Isolated):
    def codex(self):
        root, link = native.locations()
        target = "x86_64-unknown-linux-musl"
        release = root / "releases" / ("0.171.0-" + target)
        (release / "bin").mkdir(parents=True)
        (release / "bin/codex").touch(mode=0o755)
        (release / "codex-package.json").write_text(json.dumps(dict(
            variant="codex", target=target, entrypoint="bin/codex", version="0.171.0")))
        (root / "current").symlink_to(release)
        link.symlink_to(root / "current/bin/codex")
        return root, link

    def test_official_codex_without_sysnest_record_and_uninstall_scope(self):
        root, link = self.codex()
        config = self.home / ".codex/config.toml"
        config.write_text("keep")
        daemon = root.parent / "app-server-daemon"
        daemon.mkdir()
        self.assertEqual(native.local("codex").version, "0.171.0")
        with patch.object(native, "busy", return_value=False), patch.object(native, "installer") as setup:
            native.manage("codex", "install", self.yes)
            setup.assert_not_called()
            with patch.object(subprocess, "run") as call, patch("sys.stdin.isatty", return_value=True):
                native.manage("codex", "login", self.yes)
                call.assert_called_once_with([link, "login", "--device-auth"])
            self.assertEqual(native.manage("codex", "uninstall", Mock(return_value=False)), 1)
            self.assertTrue(link.exists())
            native.manage("codex", "uninstall", self.yes)
        self.assertFalse(os.path.lexists(link))
        self.assertFalse(root.exists())
        self.assertTrue(daemon.is_dir())
        self.assertEqual(config.read_text(), "keep")
        self.assertEqual(len(list(root.parent.glob("standalone.sysnest-backup-*"))), 1)

    def test_custom_paths_verified_and_wrong_installations_not_executed(self):
        os.environ.update(CODEX_HOME=str(self.home / "private"), CODEX_INSTALL_DIR=str(self.bin))
        root, link = self.codex()
        self.assertEqual(native.local("codex").path, root)
        (root / "current/codex-package.json").write_text("{}")
        foreign = self.bin / "agy"
        foreign.write_bytes(b"#!/bin/sh\nexit 1\n")
        foreign.chmod(0o755)
        with patch.object(subprocess, "run") as command:
            for tool in ("codex", "agy"):
                self.assertTrue(native.local(tool).blocked)
                for action in ("update", "uninstall", "install"):
                    with self.assertRaises(Error):
                        native.manage(tool, action, self.yes)
            command.assert_not_called()
        self.assertTrue(foreign.is_file())
        self.assertTrue(link.is_symlink())

    def test_uses_publisher_update_command_and_does_not_change_channel(self):
        _, link = self.codex()
        info = native.local("codex")
        with patch.object(native, "installer") as setup, patch.dict(os.environ, CODEX_RELEASE="0.1.0"):
            native.install("codex", info, "0.180.0")
            tool, env = setup.call_args.args
            self.assertEqual(tool, "codex")
            self.assertNotIn("CODEX_RELEASE", env)
            self.assertEqual(env["CODEX_INSTALL_DIR"], str(link.parent))
            self.assertEqual(env["CODEX_NON_INTERACTIVE"], "1")
        agy = self.bin / "agy"
        with patch.object(native, "run") as run:
            native.install("agy", Local("1.0.0", "Google", agy, (), agy), "1.2.3")
            run.assert_called_once_with([agy, "update"], capture=False, timeout=None)

    def test_npm_stays_in_original_prefix(self):
        pkg = self.bin.parent / "lib/node_modules/@openai/codex"
        (pkg / "bin").mkdir(parents=True)
        (pkg / "bin/codex.js").touch(mode=0o755)
        (pkg / "package.json").write_text('{"name":"@openai/codex","version":"0.170.0"}')
        (self.bin / "codex").symlink_to(pkg / "bin/codex.js")
        info = native.local("codex")
        self.assertEqual((info.source, info.version), ("npm", "0.170.0"))
        with patch.object(native.shutil, "which", return_value="/bin/npm"), patch.object(native, "run") as run:
            native.install("codex", info, "0.180.0")
            self.assertEqual(run.call_args.args[0], ["/bin/npm", "install", "--global", "--prefix", self.bin.parent,
                                                     "@openai/codex@0.180.0"])
            native.remove(info)
            self.assertEqual(run.call_args.args[0][1], "uninstall")

    def test_busy_and_invalid_installer_preserve_current_release(self):
        _, link = self.codex()
        with patch.object(native, "busy", return_value=True), self.assertRaises(Busy):
            native.manage("codex", "uninstall", self.yes)
        with patch.object(catalog, "latest", return_value="0.180.0"), \
                patch.object(native, "installer", side_effect=Error("bad digest")), \
                patch.object(native, "busy", return_value=False), self.assertRaises(Error):
            native.manage("codex", "update", self.yes)
        self.assertTrue(link.exists())

    def test_official_ide_unpack_busy_then_uninstall_preserves_backup(self):
        root = self.home / "Antigravity IDE"
        for directory in ("resources/app", "bin"):
            (root / directory).mkdir(parents=True)
        (root / "resources/app/product.json").write_text('{"applicationName":"antigravity-ide","ideVersion":"2.9.0"}')
        for path in (root / extras.IDE, root / "bin" / extras.IDE):
            path.touch(mode=0o755)
        link = self.bin / extras.IDE
        link.symlink_to(root / "bin" / extras.IDE)
        self.assertEqual(extras.ide_local().version, "2.9.0")
        with patch.object(extras, "running_under", return_value=True), self.assertRaises(Error):
            extras.ide("uninstall", None, self.yes)
        self.assertTrue(link.is_file())
        with patch.object(extras, "running_under", return_value=False):
            extras.ide("uninstall", None, self.yes)
        self.assertFalse(link.is_symlink())
        self.assertTrue(list(self.home.glob("Antigravity IDE.sysnest-backup-*")))

    def test_user_oh_my_zsh_git_is_distinct_from_shared(self):
        root = self.home / ".oh-my-zsh"
        (root / ".git").mkdir(parents=True)
        (root / "oh-my-zsh.sh").touch()
        (root / "custom").mkdir()
        (root / "custom/keep").write_text("keep")
        (self.home / ".zshrc").write_text("original")
        provision.OMZ.mkdir(parents=True)
        with patch.object(omz, "git", side_effect=lambda d, cmd, *args: omz.REPO if cmd == "config" else "f"*40), \
                patch.object(provision, "omz_revision", return_value="a"*40):
            info = omz.local()
            self.assertEqual(info.source, "Git")
            self.assertEqual(omz.local("shared").version, "a"*40)
            self.assertEqual(omz.personal("uninstall", info, self.yes, Mock()), 0)
        self.assertTrue(provision.OMZ.exists())
        self.assertEqual((self.home / ".zshrc").read_text(), "original")
        self.assertEqual(next(self.home.glob(".oh-my-zsh.sysnest-backup-*/custom/keep")).read_text(), "keep")


    def test_update_personal_checkout_preserves_local_modifications(self):
        root = self.home / ".oh-my-zsh"
        info = Local("a"*40, "Git", root)
        with patch.object(omz, "local", return_value=info), patch.object(omz, "git") as git:
            git.side_effect = ["master", " M custom/aliases.zsh"]
            with self.assertRaises(Error):
                omz.personal("update", info, self.yes, Mock())
            self.assertEqual(git.call_count, 2)
            git.reset_mock()
            git.side_effect = ["master", "", "", ""]
            omz.personal("update", info, self.yes, Mock())
            self.assertEqual(git.call_args.args, (root, "merge", "--ff-only", "--quiet", "FETCH_HEAD"))

    def test_official_installer_digest_and_shared_omz_uninstall(self):
        with patch.object(native.shutil, "which", return_value="/usr/bin/curl"), \
                patch.object(extras, "download", side_effect=Error("bad hash")) as download, \
                patch.object(native, "run") as execute:
            for name, (url, digest) in native.SCRIPTS.items():
                with self.assertRaises(Error):
                    native.installer(name, {})
                self.assertEqual(download.call_args.args[0], url)
                self.assertEqual(download.call_args.args[3], digest)
            execute.assert_not_called()
        provision.OMZ.mkdir(parents=True)
        with patch.object(provision, "omz_revision", return_value="f"*40), patch.object(omz, "timer") as timer:
            timer.side_effect = Error("timer")
            with self.assertRaises(Error):
                omz.maintain("uninstall")
            self.assertTrue(provision.OMZ.exists())
            timer.side_effect = None
            omz.maintain("uninstall")
            timer.assert_called_with(False)
            self.assertFalse(provision.OMZ.exists())
            self.assertEqual(len(list(provision.OMZ.parent.glob("share.sysnest-backup-*"))), 1)


class RemovalTests(Isolated):
    def setUp(self):
        super().setUp()
        self.present = self.stack.enter_context(patch.object(apt, "present", return_value=True))
        self.query = self.stack.enter_context(patch.object(apt, "installed", return_value="1.0"))
        self.busy = self.stack.enter_context(patch.object(apt, "antigravity_running", return_value=False))
        self.stack.enter_context(patch.object(apt, "other_account_active", return_value=False))
        self.run = self.stack.enter_context(patch.object(apt, "run"))

    def test_removal_refuses_dependency_cascade_purge_and_activity(self):
        self.busy.return_value = True
        with self.assertRaises(Error):
            apt.remove_client(AG, self.yes)
        for plan in ("Remv antigravity-app\nRemv another", "Purg antigravity-app", "Remv chatgpt\nInst other"):
            self.run.side_effect = ["", plan]
            with self.assertRaises(Error):
                apt.remove_client(CHAT, self.yes)
        self.yes.assert_not_called()

    def test_removal_rechecks_after_confirmation(self):
        for app in (CHAT, AG):
            plan = "Remv " + common.PACKAGE[app] + " [1.0]"
            self.present.side_effect = [True, False]
            self.run.side_effect = ["", plan, "", plan, None]
            self.assertEqual(apt.remove_client(app, self.yes), 0)
            args = self.run.call_args.args[0]
            self.assertIn("APT::Get::AutomaticRemove=false", args)
            self.assertEqual(args[-2:], ["remove", common.PACKAGE[app]])
            self.assertEqual(self.yes.call_args.kwargs["word"], "REMOVE")
        self.present.side_effect = None
        self.run.side_effect = ["", plan, "", plan]
        self.query.side_effect = ["1.0", "2.0"]
        with self.assertRaises(Error):
            apt.remove_client(AG, self.yes)

    def test_uninstalled_app_is_skipped_by_timer_and_other_app_still_checked(self):
        self.present.side_effect = [False, True]
        with patch.object(apt, "STATE", self.home), patch.object(apt, "load_config", return_value={"apps": "all"}), \
                patch.object(apt, "check", return_value="up_to_date") as check:
            self.assertEqual(apt.worker("auto"), 0)
            self.assertEqual(check.call_count, 1)
            self.assertEqual(check.call_args.args[-1], AG)
            self.assertEqual(common.read(apt.status_file(CHAT))["outcome"], "not_installed")
