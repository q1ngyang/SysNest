# SPDX-License-Identifier: GPL-3.0-only
"""Exercise both CLI lifecycles entirely in temporary homes, without network or accounts."""
from contextlib import ExitStack, redirect_stdout
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from sysnest import app_menu, bundle, catalog, cli, cli_tools as tools, common


def package(tool, version="1.2.3", *, bad_version=False, target="x86_64-unknown-linux-musl"):
    stream = BytesIO()
    value = "0.0.1" if bad_version else version
    title = ("codex-cli " if tool == "codex" else "") + value
    executable = f"#!/bin/sh\necho '{title}'\n".encode()
    files = {"antigravity": executable}
    if tool == "codex":
        meta = dict(layoutVersion=1, target=target, version=version, entrypoint="bin/codex",
                    execServer="bin/codex-exec-server", variant="codex")
        files = {"bin/codex": executable, "codex-package.json": json.dumps(meta).encode(),
                 "bin/codex-code-mode-host": b"", "codex-path/rg": b"", "codex-resources/bwrap": b"",
                 "bin/codex-exec-server": b""}
    with tarfile.open(fileobj=stream, mode="w:gz") as tar:
        for filename, content in files.items():
            info = tarfile.TarInfo(filename)
            info.size = len(content)
            info.mode = 0o755
            tar.addfile(info, BytesIO(content))
    raw = stream.getvalue()
    algorithm = "sha256" if tool == "codex" else "sha512"
    return tools.Release(version, "https://example.invalid/fixture", hashlib.new(algorithm, raw).hexdigest(),
                         algorithm, target), raw


class ReleaseTests(unittest.TestCase):
    def test_official_linux_manifests(self):
        for arch, target, platform_name in (("amd64", "x86_64", "linux-x64/cli_linux_x64"),
                                           ("arm64", "aarch64", "linux-arm/cli_linux_arm64")):
            name = f"codex-package-{target}-unknown-linux-musl.tar.gz"
            url = f"https://github.com/openai/codex/releases/download/rust-v1.2.3/{name}"
            asset = dict(name=name, browser_download_url=url, digest="sha256:" + "0" * 64)
            data = dict(tag_name="rust-v1.2.3", assets=[asset], draft=False, prerelease=False)
            self.assertEqual(tools.parse_release("codex", arch, data).version, "1.2.3")
            for changes in (dict(draft=True), dict(prerelease=True), dict(tag_name="rust-v1.2.3-rc1"),
                            dict(assets=[asset, asset]), dict(assets=[dict(asset, digest=None)]),
                            dict(assets=[dict(asset, browser_download_url="https://example.invalid")])):
                with self.assertRaises(common.Error):
                    tools.parse_release("codex", arch, {**data, **changes})
            url = f"{tools.AGY_STORAGE}/1.3.4-427/{platform_name}.tar.gz"
            data = dict(version="1.3.4", url=url, sha512="1" * 128)
            self.assertEqual(tools.parse_release("agy", arch, data).algorithm, "sha512")
            for changes in (dict(sha512="1" * 64), dict(version="1.3.5"), dict(url=url + "?next=foo"),
                            dict(url=url.replace("storage.googleapis.com", "example.org"))):
                with self.assertRaises(common.Error):
                    tools.parse_release("agy", arch, {**data, **changes})

    def test_offline_and_malformed_metadata(self):
        with patch.object(tools, "build_opener") as build, patch.object(tools.platform, "machine", return_value="x86_64"):
            missing = HTTPError("", 404, "", {}, None)
            build.return_value.open.side_effect = [OSError(), missing, BytesIO(b"bad"), BytesIO(b"[]"),
                                                   BytesIO(b"x" * 2000001)]
            for _ in range(5):
                with self.assertRaises(common.Error):
                    tools.latest("agy")
            self.assertTrue(missing.closed)
            build.return_value.open.assert_called_with(tools.AGY_API + "/linux_amd64.json", timeout=5)

    def test_unsafe_archives_and_unexpected_platform(self):
        for name, kind in (("../escape", tarfile.REGTYPE), ("/bin/evil", tarfile.REGTYPE),
                           ("bin/link", tarfile.SYMTYPE), ("codex-path/fifo", tarfile.FIFOTYPE),
                           ("unrelated", tarfile.REGTYPE)):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                bad = root / "bad.tar.gz"
                with tarfile.open(bad, "w:gz") as tar:
                    item = tarfile.TarInfo(name)
                    item.type = kind
                    tar.addfile(item)
                with self.assertRaises(common.Error):
                    tools.extract("codex", package("codex")[0], bad, root / "tree")
                self.assertFalse((root / "escape").exists())
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "other.tar.gz"
            archive.write_bytes(package("codex", target="another-platform")[1])
            with self.assertRaises(common.Error):
                tools.extract("codex", package("codex")[0], archive, root / "tree")


class UserInstallTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.addCleanup(common.set_language, common.language())
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.bin = self.home / ".local/bin"
        self.root = self.home / ".local/share/sysnest/cli"
        stack.enter_context(patch.dict(os.environ, HOME=str(self.home), PATH=str(self.bin)))
        stack.enter_context(patch.object(tools, "CLI", self.home / "bundled-codex"))
        self.output = stack.enter_context(redirect_stdout(StringIO()))
        self.latest = stack.enter_context(patch.object(tools, "latest"))
        self.opener = Mock()
        stack.enter_context(patch.object(bundle, "github", return_value=self.opener))
        stack.enter_context(patch.object(tools, "build_opener", return_value=self.opener))
        self.busy = stack.enter_context(patch.object(tools, "running_under", return_value=False))
        self.yes = Mock(return_value=True)

    def release(self, tool, version="1.2.3", *, corrupt=False, bad_version=False):
        info, data = package(tool, version, bad_version=bad_version)
        self.latest.return_value = info
        self.opener.open.side_effect = lambda *a, **kw: BytesIO(data + b"x" if corrupt else data)

    def test_both_lifecycles_preserve_data_and_are_idempotent(self):
        settings = self.home / ".codex/config.toml"
        settings.parent.mkdir()
        settings.write_text("keep")
        for tool in tools.LABEL:
            self.release(tool)
            tools.manage(tool, "install", self.yes)
            link = self.bin / tool
            self.assertTrue(link.is_symlink())
            self.assertIn("1.2.3", subprocess.check_output([link, "--version"], text=True))
            self.opener.open.reset_mock()
            for action in ("status", "install", "update", "check"):
                tools.manage(tool, action, self.yes)
            self.release(tool, "1.1.0")
            tools.manage(tool, "update", self.yes)
            self.opener.open.assert_not_called()
            self.release(tool, "1.10.0")
            tools.manage(tool, "update", self.yes)
            self.assertIn("1.10.0", subprocess.check_output([link, "--version"], text=True))
            tools.manage(tool, "uninstall", self.yes)
            self.assertFalse(link.is_symlink())
            self.assertFalse((self.root / tool).exists())
            self.assertEqual(settings.read_text(), "keep")

    def test_existing_bundled_or_external_command_is_never_shadowed(self):
        self.bin.mkdir(parents=True)
        foreign = self.bin / "agy"
        foreign.write_text("external")
        foreign.chmod(0o755)
        tools.CLI.touch()
        for tool in tools.LABEL:
            self.release(tool)
            tools.manage(tool, "install", self.yes)
            self.assertTrue((self.bin / ("sysnest-" + tool)).is_symlink())
            tools.manage(tool, "uninstall", self.yes)
        self.assertTrue(tools.CLI.exists())
        self.assertFalse((self.bin / "codex").exists())
        self.assertEqual(foreign.read_text(), "external")

    def test_cancel_and_foreign_directories(self):
        self.release("agy")
        self.assertEqual(tools.manage("agy", "install", Mock(return_value=False)), 1)
        self.opener.open.assert_not_called()
        self.assertFalse(self.root.exists())
        (self.root / "agy").mkdir(parents=True)
        for action in ("install", "update", "uninstall"):
            with self.assertRaises(common.Error):
                tools.manage("agy", action, self.yes)

    def test_both_launcher_names_occupied(self):
        self.bin.mkdir(parents=True)
        for name in ("agy", "sysnest-agy"):
            (self.bin / name).write_text("keep")
        with self.assertRaises(common.Error):
            tools.manage("agy", "install", self.yes)
        self.latest.assert_not_called()
        for name in ("agy", "sysnest-agy"):
            self.assertEqual((self.bin / name).read_text(), "keep")

    def test_concurrent_writer_and_http_failure_keep_active_copy(self):
        self.release("agy")
        tools.manage("agy", "install", self.yes)
        self.release("agy", "1.3.0")
        with patch.object(tools.fcntl, "flock", side_effect=BlockingIOError()), self.assertRaises(common.Busy):
            tools.manage("agy", "update", self.yes)
        failed = HTTPError("", 503, "", {}, None)
        self.opener.open.side_effect = failed
        with self.assertRaises(common.Error):
            tools.manage("agy", "update", self.yes)
        self.assertTrue(failed.closed)
        self.assertEqual(tools.installed(self.root / "agy", "agy", verify=True)["version"], "1.2.3")
        self.assertFalse(list(self.root.glob(".cli-*")))

    def test_corrupt_download_bad_version_or_failed_swap_keep_old_copy(self):
        for tool in tools.LABEL:
            self.release(tool)
            tools.manage(tool, "install", self.yes)
            original = (self.bin / tool).read_bytes()
            for options in (dict(corrupt=True), dict(bad_version=True)):
                self.release(tool, "1.3.0", **options)
                with self.assertRaises(common.Error):
                    tools.manage(tool, "update", self.yes)
            self.release(tool, "1.3.0")
            with patch.object(tools, "exchange", side_effect=OSError()), self.assertRaises(OSError):
                tools.manage(tool, "update", self.yes)
            self.assertEqual(original, (self.bin / tool).read_bytes())
            self.assertFalse(list(self.root.glob(".cli-*")))

    def test_busy_or_modified_copy_is_preserved(self):
        self.release("codex")
        tools.manage("codex", "install", self.yes)
        self.release("codex", "2.0.0")
        self.busy.return_value = True
        for action in ("update", "uninstall"):
            with self.assertRaises(common.Busy):
                tools.manage("codex", action, self.yes)
        self.busy.return_value = False
        note = self.root / "codex/note"
        note.write_text("private")
        for action in ("update", "uninstall", "run"):
            with patch.object(sys.stdin, "isatty", return_value=True), self.assertRaises(common.Error):
                tools.manage("codex", action, self.yes)
        self.assertEqual(note.read_text(), "private")

    def test_headless_login_passes_only_official_flags_and_inherits_tty(self):
        for tool in tools.LABEL:
            self.release(tool)
            tools.manage(tool, "install", self.yes)
            with patch.object(sys.stdin, "isatty", return_value=True) as tty, patch.object(subprocess, "run") as run:
                run.return_value.returncode = 0
                tools.manage(tool, "login", self.yes)
                binary = self.root / tool / "bin" / tool
                run.assert_called_once_with([binary, "login", tools.LOGIN[tool]])
                tools.manage(tool, "run", self.yes)
                run.assert_called_with([binary])
                tty.return_value = False
                with self.assertRaises(common.Error):
                    tools.manage(tool, "login", self.yes)
                self.assertEqual(run.call_count, 2)

    def test_bilingual_menu_without_idle_manager_or_sudo(self):
        for lang, tool in (("zh", "codex"), ("en", "agy")):
            common.set_language(lang)
            with redirect_stdout(StringIO()) as menu:
                actions = app_menu.render(tool, catalog.Local("", "Test"), "1.0.0", False, None)
                self.assertEqual(actions["1"], "install")
                self.assertNotIn("u", actions)
            self.assertEqual(menu.getvalue().isascii(), lang == "en")
            with patch.object(cli, "manage") as elevate:
                args = cli.parser().parse_args([tool, "status"])
                self.assertEqual(cli.dispatch(args), 0)
                elevate.assert_not_called()
        self.latest.assert_not_called()
        self.opener.open.assert_not_called()
