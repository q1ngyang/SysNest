# SPDX-License-Identifier: GPL-3.0-only
from contextlib import ExitStack, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from sysnest import VERSION, apt, bundle, cli, common, manager

ROOT = Path(__file__).resolve().parents[1]


class BundleTests(unittest.TestCase):
    def test_reproducible_self_contained_artifact(self):
        data = bundle.build(ROOT, "example/sysnest")
        self.assertEqual(data, bundle.build(ROOT, "example/sysnest"))
        self.assertEqual(bundle.inspect(data), {"version": VERSION, "repository": "example/sysnest"})
        with tempfile.TemporaryDirectory() as td:
            pyz = Path(td) / "sysnest.pyz"
            pyz.write_bytes(data)
            for arg, expected in [("--version", VERSION), ("--help", "uninstall")]:
                out = subprocess.check_output([common.PYTHON, "-IB", str(pyz), arg], cwd=td, text=True)
                self.assertIn(expected, out)

    def test_invalid_source_and_artifact_rejected(self):
        with self.assertRaises(common.Error):
            bundle.build(ROOT, "../untrusted")
        with self.assertRaises(common.Error):
            bundle.inspect(b"this is not a python zipapp")

    def test_github_release_digest_and_origin(self):
        from io import BytesIO
        data = bundle.build(ROOT, "example/sysnest")
        with patch("urllib.request.build_opener") as create:
            opener = create.return_value
            opener.open.side_effect = [BytesIO(f"{bundle.digest(data)}  sysnest.pyz\n".encode()), BytesIO(data)]
            self.assertEqual(bundle.fetch("example/sysnest"), data)
            opener.open.side_effect = [BytesIO(b"0" * 64 + b"  sysnest.pyz\n"), BytesIO(data)]
            with self.assertRaises(common.Error):
                bundle.fetch("example/sysnest")

    def test_privileged_force_is_not_a_noninteractive_shortcut(self):
        with redirect_stdout(StringIO()), patch.object(cli.sys.stdin, "isatty", return_value=False), \
                patch.object(cli.subprocess, "run") as launch:
            with self.assertRaises(common.Error):
                cli.job("force")
            launch.assert_not_called()

    def test_cancellation_precedes_sudo(self):
        with patch.object(cli.sys.stdin, "isatty", return_value=True), patch("builtins.input", return_value=""), \
                patch.object(cli.subprocess, "run") as launch, redirect_stdout(StringIO()):
            self.assertEqual(cli.job("force"), 1)
            launch.assert_not_called()

    def test_empty_install_menu_and_configured_menu(self):
        for installed, inputs, expected in [
            (False, ["0"], "安装管理器"), (True, ["0"], "升级管理器本身"),
            (True, ["bad", "0"], "请输入菜单中的序号"),
        ]:
            output = StringIO()
            with patch.object(Path, "exists", return_value=installed), patch.object(cli, "status"), \
                    patch.object(manager, "unit_status", return_value="active"), patch("builtins.input", side_effect=inputs), \
                    redirect_stdout(output):
                self.assertEqual(cli.menu(cli.parser()), 0)
            self.assertIn(expected, output.getvalue())

    def test_install_paths_and_units(self):
        self.assertEqual(common.BIN, Path("/usr/local/bin/sysnest"))
        self.assertEqual(common.CONFIG, Path("/etc/sysnest/config.json"))
        self.assertEqual(common.STATE, Path("/var/lib/sysnest"))
        self.assertEqual(common.MANUAL, "sysnest-update-manual")
        self.assertIn(b"/usr/local/bin/sysnest _job auto", manager.SERVICE_DATA)
        self.assertIn(b"Unit=sysnest-update.service", manager.TIMER_DATA)
        self.assertEqual(common.TIMER.name, "sysnest-update.timer")


class LifecycleTests(unittest.TestCase):
    """Real on-disk transactions. Only service manager, uid checks and package prerequisites are simulated."""
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.root = root
        cfg = root / "etc/sysnest/config.json"
        paths = dict(BIN=root / "bin/sysnest", SERVICE=root / "system/sysnest-update.service",
                     TIMER=root / "system/sysnest-update.timer", UNITS=root / "system",
                     STATE=root / "state", CONFIG=cfg, MANIFEST=cfg.with_name("manifest.json"))
        paths["MANAGED"] = tuple(paths[k] for k in ("BIN", "SERVICE", "TIMER", "CONFIG"))
        stack.enter_context(patch.multiple(manager, **paths))
        self.cfg = dict(uid=os.getuid(), gid=os.getgid(), user="alice", idle_minutes=21, apps=common.CHAT,
                        cache_mount="/", cache_base=str(root / "cache"))
        user = SimpleNamespace(pw_uid=self.cfg["uid"], pw_gid=self.cfg["gid"], pw_dir=str(root / "alice"),
                               pw_name="alice")
        stack.enter_context(patch.object(manager, "account", return_value=user))
        stack.enter_context(patch.object(manager, "platform_check"))
        stack.enter_context(patch.object(manager, "load_config", side_effect=lambda: common.read(cfg)))
        stack.enter_context(patch.object(manager, "trusted"))
        stack.enter_context(patch.object(manager, "ensure_dir", side_effect=lambda p: p.mkdir(parents=True, exist_ok=True)))
        stack.enter_context(patch.object(manager, "unit_status", return_value="not-found"))
        self.control = stack.enter_context(patch.object(manager, "systemctl"))
        self.shell = stack.enter_context(patch.object(manager, "run", side_effect=self.run_command))
        self.old = bundle.build(ROOT)
        # Build a genuine second zipapp with matching code and metadata.
        source = root / "next"
        for path in bundle.FILES:
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((ROOT / path).read_bytes())
        init = source / "sysnest/__init__.py"
        init.write_text(init.read_text().replace(VERSION, "99.0.0"))
        with patch.object(bundle, "VERSION", "99.0.0"):
            self.new = bundle.build(source)

    @staticmethod
    def run_command(args, **kwargs):
        if args[-1] == "--version":
            return common.run(args)
        if args[-1] == "_units":
            common.write(manager.SERVICE, manager.SERVICE_DATA)
            common.write(manager.TIMER, manager.TIMER_DATA)
            return ""
        if "show" in args:
            return ""
        raise AssertionError(args)

    def test_standalone_lifecycle_without_systemd_or_clients(self):
        with patch("sysnest.provision.check_platform"):
            self.assertTrue(manager.install_command(self.old))
            self.assertFalse(manager.install_command(self.old))
            self.assertTrue(manager.install_command(self.new))
            with self.assertRaisesRegex(common.Error, "降级"):
                manager.install_command(self.old)
        self.assertEqual(manager.verify_command()["version"], "99.0.0")
        self.assertEqual(list(manager.BIN.parent.iterdir()), [manager.BIN])
        for path in (manager.MANIFEST, manager.SERVICE, manager.TIMER, manager.CONFIG, manager.STATE):
            self.assertFalse(path.exists())
        manager.uninstall_command()
        self.assertFalse(manager.BIN.exists())
        self.assertFalse(manager.command_record().exists())
        manager.platform_check.assert_not_called()
        self.control.assert_not_called()

    def test_standalone_command_can_enable_idle_updates(self):
        manager.install_command(self.old)
        manager.install(self.old, self.cfg)
        self.assertFalse(manager.command_record().exists())
        self.assertEqual(manager.verify()["version"], VERSION)
        self.control.assert_called_with("enable", "--now", manager.TIMER.name)
        with self.assertRaisesRegex(common.Error, "管理器已安装"):
            manager.install_command(self.new)
        self.assertEqual(manager.BIN.read_bytes(), self.old)
        manager.uninstall()
        self.assertFalse(manager.CONFIG.parent.exists())

    def test_failed_command_upgrade_restores_prior_binary_and_record(self):
        manager.install_command(self.old)
        self.shell.side_effect = subprocess.CalledProcessError(1, "version")
        with self.assertRaises(subprocess.CalledProcessError):
            manager.install_command(self.new)
        self.assertEqual(manager.BIN.read_bytes(), self.old)
        self.assertEqual(manager.verify_command()["version"], VERSION)

    def test_failed_timer_activation_preserves_standalone_command(self):
        manager.install_command(self.old)
        self.control.side_effect = [None, RuntimeError("activation failed"), None]
        with patch.object(manager.subprocess, "run") as run, self.assertRaisesRegex(RuntimeError, "activation"):
            run.return_value.stdout = VERSION
            manager.install(self.old, self.cfg)
        self.assertEqual(manager.verify_command()["version"], VERSION)
        self.assertFalse(manager.MANIFEST.exists())
        self.assertFalse(manager.SERVICE.exists())

    def test_command_never_overwrites_foreign_or_modified_files(self):
        manager.BIN.parent.mkdir()
        manager.BIN.symlink_to("unrelated")
        with self.assertRaisesRegex(common.Error, "已有"):
            manager.install_command(self.old)
        self.assertTrue(manager.BIN.is_symlink())
        manager.BIN.unlink()
        manager.install_command(self.old)
        manager.BIN.write_bytes(b"locally changed")
        for operation in (lambda: manager.install_command(self.new),
                          lambda: manager.install(self.old, self.cfg), manager.uninstall_command):
            with self.assertRaisesRegex(common.Error, "不符"):
                operation()
        self.assertEqual(manager.BIN.read_bytes(), b"locally changed")

    def test_install_reconfigure_upgrade_uninstall(self):
        manager.install(self.old, self.cfg)
        self.assertEqual(list(manager.BIN.parent.iterdir()), [manager.BIN])
        self.assertCountEqual(manager.UNITS.iterdir(), [manager.SERVICE, manager.TIMER])
        self.control.assert_called_with("enable", "--now", manager.TIMER.name)
        self.assertEqual(manager.verify()["version"], VERSION)
        self.assertEqual(manager.BIN.stat().st_mode & 0o777, 0o755)
        self.assertFalse(manager.upgrade(self.old))
        manager.set_idle("42")
        self.control.reset_mock()
        self.assertTrue(manager.upgrade(self.new))
        self.assertEqual(manager.verify()["version"], "99.0.0")
        self.assertEqual(common.read(manager.CONFIG)["idle_minutes"], 42)
        self.control.assert_called_once_with("daemon-reload")
        with self.assertRaisesRegex(common.Error, "降级"):
            manager.upgrade(self.old)
        # Neither an unknown file nor an external target is owned by sysnest.
        note = self.root / "note"
        note.write_text("keep me")
        (manager.STATE / "runtime/state.json").symlink_to(note)
        unknown = manager.STATE / "other"
        unknown.write_text("unrelated")
        manager.uninstall()
        self.assertEqual(note.read_text(), "keep me")
        self.assertTrue(unknown.exists())
        for path in (*manager.MANAGED, manager.MANIFEST):
            self.assertFalse(path.exists())

    def test_configuration_pins_mount_and_account(self):
        cfg = manager.configuration("alice", 30, str(self.root / "cache"))
        self.assertEqual(cfg["home"], str(self.root / "alice"))
        self.assertEqual(cfg["codex_home"], str(self.root / "alice/.codex"))
        with self.assertRaises(common.Error):
            manager.configuration("alice", 0, str(self.root))
        with self.assertRaises(common.Error):
            manager.configuration("alice", 30, "/unsafe/../path")
        with self.assertRaises(common.Error):
            apt.cache_dir(dict(cfg, cache_mount="/does/not/exist"))

    def test_existing_file_or_broken_link_is_untouched(self):
        manager.BIN.parent.mkdir()
        manager.BIN.symlink_to("someone-elses-command")
        with self.assertRaisesRegex(common.Error, "已有"):
            manager.install(self.old, self.cfg)
        self.assertTrue(manager.BIN.is_symlink())
        self.control.assert_not_called()

    def test_local_edits_block_upgrade_and_removal(self):
        manager.install(self.old, self.cfg)
        manager.TIMER.write_text("local modification")
        for operation in (lambda: manager.upgrade(self.new), manager.uninstall):
            with self.assertRaisesRegex(common.Error, "本地修改"):
                operation()
        self.assertEqual(manager.TIMER.read_text(), "local modification")

    def test_upgrade_failure_rolls_back(self):
        manager.install(self.old, self.cfg)
        self.shell.side_effect = subprocess.CalledProcessError(1, "version")
        with patch.object(manager.subprocess, "run"), self.assertRaises(subprocess.CalledProcessError):
            manager.upgrade(self.new)
        self.assertEqual(manager.BIN.read_bytes(), self.old)
        self.assertEqual(manager.verify()["version"], VERSION)

    def test_enable_failure_does_not_leave_partial_install(self):
        self.control.side_effect = [None, RuntimeError("activation failed"), None]
        with patch.object(manager.subprocess, "run") as run, self.assertRaisesRegex(RuntimeError, "activation"):
            run.return_value.stdout = VERSION
            manager.install(self.old, self.cfg)
        for p in (*manager.MANAGED, manager.MANIFEST, manager.STATE):
            self.assertFalse(p.exists())

    def test_change_managed_apps_preserves_other_settings(self):
        manager.install(self.old, self.cfg)
        self.assertEqual(common.managed(common.read(manager.CONFIG)), (common.CHAT,))
        manager.set_apps("all")
        self.assertEqual(common.managed(common.read(manager.CONFIG)), common.APPS)
        self.assertEqual(manager.verify()["version"], VERSION)
        manager.set_apps("antigravity")
        self.assertEqual(common.managed(common.read(manager.CONFIG)), (common.AG,))
        self.assertEqual(common.read(manager.CONFIG)["idle_minutes"], 21)
        with self.assertRaises(common.Error):
            manager.set_apps("antigravity-ide")
        manager.verify()

    def test_antigravity_cache_and_status_removed_without_touching_legacy(self):
        manager.install(self.old, self.cfg)
        ag = apt.cache_dir(self.cfg, common.AG)
        (ag / "archives").mkdir(parents=True)
        (ag / "lists").mkdir()
        mine = ag / "archives/antigravity-app_2.43.0_amd64.deb"
        mine.touch()
        legacy = ag / "archives/antigravity_1.0_amd64.deb"
        legacy.touch()
        index = ag / "lists/us-central1-apt.pkg.dev_projects_antigravity-auto-updater-dev_dists_antigravity-app-debian_InRelease"
        index.touch()
        status = manager.STATE / "antigravity-app.json"
        status.touch()
        with redirect_stdout(StringIO()):
            manager.uninstall()
        self.assertFalse(mine.exists() or index.exists() or status.exists())
        self.assertTrue(legacy.exists())

    def test_does_not_remove_foreign_cache_files(self):
        manager.install(self.old, self.cfg)
        archives = apt.cache_dir(self.cfg) / "archives"
        archives.mkdir(parents=True)
        foreign = archives / "other.deb"
        foreign.write_text("keep me")
        own = archives / "chatgpt_1.0_arm64.deb"
        own.touch()
        with redirect_stdout(StringIO()):
            manager.uninstall()
        self.assertFalse(own.exists())
        self.assertTrue(foreign.exists())


class SourceTests(unittest.TestCase):
    def test_supported_architectures_and_signed_source(self):
        for arch in ("amd64", "arm64"):
            content = (f"Types: deb\nURIs: {common.REPO}\nSuites: stable\nComponents: main\n"
                       f"Architectures: {arch}\nSigned-By: {common.KEY}\n")
            apt.validate_source(arch, content)
            for changed in (content + "Trusted: yes\n", content.replace("https:", "http:"),
                            content + "\n" + content, content.replace("stable", "unstable"),
                            content.replace(str(common.KEY), "/other"), content.replace(arch, "i386")):
                with self.assertRaises(common.Error):
                    apt.validate_source(arch, changed)

    def test_other_account_blocks_apt_even_with_override(self):
        with patch.object(apt, "other_account_active", return_value=True), self.assertRaises(common.Error):
            apt.probe({"uid": 2700}, manual=True, force=True)
