# SPDX-License-Identifier: GPL-3.0-only
"""Interactive language selection without modifying the host or using sudo."""
import ast
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from sysnest import apt, bootstrap, cli, common, guard

ROOT = Path(__file__).resolve().parents[1]


class LanguageTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(common.set_language, common.language())
        common.set_language("en")

    def run_cli(self, *args, **env):
        settings = dict(os.environ, LANG="C", LC_ALL="C", SYSNEST_LANG="")
        settings.update(env)
        return subprocess.run([sys.executable, "-IB", ROOT, *args], env=settings, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=15)

    def test_locale_precedence_and_encoding(self):
        for env, encoding, expected in [
            ({}, "utf-8", "en"),
            ({"LANG": "C.UTF-8"}, "utf-8", "en"),
            ({"LANG": "en_US.UTF-8"}, "utf-8", "en"),
            ({"LANG": "en_US.UTF-8", "TERM": "xterm-256color"}, "utf-8", "zh"),
            ({"LANG": "C.UTF-8", "TERM": "screen"}, "utf-8", "zh"),
            ({"LANG": "C", "TERM": "xterm"}, "utf-8", "en"),
            ({"LANG": "C.UTF-8", "TERM": "dumb"}, "utf-8", "en"),
            ({"LANG": "zh_CN"}, "utf-8", "en"),
            ({"LANG": "zh_CN.GBK"}, "utf-8", "en"),
            ({"LANG": "zh_CN.UTF-8", "TERM": "linux"}, "utf-8", "en"),
            ({"LANG": "zh_CN.UTF-8"}, "ascii", "en"),
            ({"LANG": "zh_CN.UTF-8"}, None, "en"),
            ({"LANG": "zh_CN.UTF-8"}, "utf-8", "zh"),
            ({"LC_MESSAGES": "C", "LANG": "zh_CN.UTF-8"}, "utf-8", "en"),
            ({"LC_ALL": "POSIX", "LC_MESSAGES": "zh_CN.utf8"}, "utf-8", "en"),
            ({"LC_ALL": "", "LC_MESSAGES": "zh_CN.utf8", "LANG": "en_US.UTF-8"}, "UTF-8", "zh"),
            ({"LC_ALL": "zh_CN.UTF-8", "LC_MESSAGES": "C"}, "utf-8", "zh"),
        ]:
            with self.subTest(env=env, encoding=encoding), patch.dict(os.environ, env, clear=True), \
                    patch.object(sys, "stdout", encoding=encoding), patch.object(subprocess, "run") as locale:
                locale.return_value = subprocess.CompletedProcess([], 0, b"UTF-8\n", b"")
                self.assertEqual(common.detect_language(), expected)

    def test_shell_and_python_agree_on_minimal_utf8_terminal(self):
        for term, expected in (("xterm-256color", "zh"), ("linux", "en"), ("dumb", "en"), ("", "en")):
            env = dict(TERM=term, LC_ALL="C.UTF-8", PATH="/usr/bin:/bin")
            with patch.dict(os.environ, env, clear=True), patch.object(sys, "stdout", encoding="utf-8"):
                self.assertEqual(common.detect_language(), expected)
            for shell in ("/bin/sh", "/bin/bash"):
                text = subprocess.check_output([shell, ROOT / "install.sh", "--help"], env=env)
                self.assertEqual(text.isascii(), expected == "en")

    def test_missing_or_unusable_locale_defaults_to_english(self):
        with patch.dict(os.environ, {"LANG": "zh_CN.UTF-8"}, clear=True), \
                patch.object(sys, "stdout", encoding="utf-8"), patch.object(subprocess, "run") as check:
            check.side_effect = [FileNotFoundError(), subprocess.TimeoutExpired("locale", 2),
                                 subprocess.CompletedProcess([], 0, b"UTF-8", b"unsupported locale"),
                                 subprocess.CompletedProcess([], 0, b"GBK", b""),
                                 subprocess.CompletedProcess([], 1, b"UTF-8", b"")]
            for _ in range(5):
                self.assertEqual(common.detect_language(), "en")

    def test_switch_overrides_environment_and_auto_resets_it(self):
        for args, env, title in [
            ([], "zh", "个人初始化计划"),
            (["--lang", "en"], "zh", "Personal setup plan"),
            (["--lang=zh"], "en", "个人初始化计划"),
            (["--lang", "auto"], "zh", "Personal setup plan"),
            ([], "invalid", "Personal setup plan"),
        ]:
            with self.subTest(args=args, env=env):
                result = self.run_cli(*args, "init", "--dry-run", SYSNEST_LANG=env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(title.encode(), result.stdout)
                if title.isascii():
                    self.assertTrue((result.stdout + result.stderr).isascii())

    def test_localized_help_and_argument_errors(self):
        for lang, usage, error in [("zh", "用法：", "无效选项"), ("en", "usage: ", "invalid choice")]:
            result = self.run_cli("--lang", lang, "init", "--help")
            self.assertEqual(result.returncode, 0)
            self.assertEqual(result.stdout.count(usage.encode()), 1)
            self.assertIn(b"--dry-run", result.stdout)
            bad = self.run_cli("--lang", lang, "init", "--profile", "bogus")
            self.assertEqual(bad.returncode, 2)
            self.assertIn(error.encode(), bad.stderr)
            self.assertNotIn(b"Traceback", bad.stderr)
        self.assertEqual(self.run_cli("--lang", "other").returncode, 2)
        self.assertIn(b"--lang", self.run_cli("--lang", "en").stdout)

    def test_no_terminal_no_elevation(self):
        for args, expected in [(["--lang", "zh"], "交互终端"), (["--lang", "en"], "terminal")]:
            result = self.run_cli(*args, "init")
            self.assertEqual(result.returncode, 1)
            self.assertIn(expected.encode(), result.stderr)

    def test_interrupt_at_menu_returns_130(self):
        with patch.object(sys, "argv", ["sysnest", "--lang", "en"]), \
                patch.object(sys.stdin, "isatty", return_value=True), patch.object(Path, "exists", return_value=False), \
                patch("builtins.input", side_effect=KeyboardInterrupt), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.main(), 130)
        self.assertTrue(out.getvalue().isascii())
        self.assertIn("Exited", out.getvalue())

    def test_process_errors_keep_command_and_status_in_both_languages(self):
        for lang, expected in [("en", "status 100"), ("zh", "退出码 100")]:
            with patch.object(sys, "argv", ["sysnest", "--lang", lang, "doctor"]), \
                    patch.object(cli, "doctor", side_effect=subprocess.CalledProcessError(100, ["apt-get", "update"])), \
                    redirect_stderr(StringIO()) as err:
                self.assertEqual(cli.main(), 1)
            self.assertIn("apt-get update", err.getvalue())
            self.assertIn(expected, err.getvalue())

    def test_manager_menu_still_switches_when_status_is_unavailable(self):
        with patch.object(Path, "exists", return_value=True), \
                patch.object(cli.manager, "unit_status", side_effect=FileNotFoundError), \
                patch.object(cli, "status", side_effect=FileNotFoundError), \
                patch("builtins.input", side_effect=["L", "2", "0"]), redirect_stdout(StringIO()) as out:
            self.assertEqual(cli.menu(cli.parser()), 0)
        self.assertIn("SysNest updates", out.getvalue())
        self.assertIn("SysNest 更新", out.getvalue())
        self.assertIn("系统设置", out.getvalue())

    def test_menu_keeps_language_and_plan_until_explicit_confirmation(self):
        keys = ["l", "2", "i", "2", "3", "9", "git iftop", "L", "1", "", "l", "2", "APPLY", "", "0"]
        out = StringIO()
        with patch.object(sys.stdin, "isatty", return_value=True), patch.object(Path, "exists", return_value=False), \
                patch.object(bootstrap, "local_users", return_value={}), \
                patch.object(cli, "manage", return_value=0) as manage, \
                patch("builtins.input", side_effect=keys) as read, redirect_stdout(out):
            self.assertEqual(cli.menu(cli.parser()), 0)
        self.assertIn("[L] Language", read.call_args_list[0].args[0])
        self.assertIn("公司初始化计划", out.getvalue())
        self.assertIn("Company setup plan", out.getvalue())
        self.assertIn("Basic Zsh", out.getvalue())
        self.assertEqual(common.language(), "zh")
        manage.assert_called_once()
        plan = bootstrap.Plan.decode(manage.call_args.args[1])
        self.assertEqual((plan.profile, plan.zsh, plan.extras), ("company", "plain", ("git", "iftop")))

    def test_switch_cannot_confirm_force_or_uninstall(self):
        with patch.object(sys.stdin, "isatty", return_value=True), redirect_stdout(StringIO()):
            for word in ("UPDATE", "REMOVE"):
                with patch("builtins.input", side_effect=["L", "2", ""]) as get:
                    self.assertFalse(cli.confirm(("Proceed?", "继续吗？"), word=word))
                    self.assertIn("继续吗", get.call_args.args[0])
                    self.assertIn(word, get.call_args.args[0])

    def test_elevation_forwards_only_resolved_language_and_preserves_interactive_input(self):
        with patch.object(os, "getuid", return_value=1000), patch.object(subprocess, "run") as launch:
            common.set_language("zh")
            cli.manage("init", "{}")
            command = launch.call_args.args[0]
            self.assertEqual(command[:2], ["/usr/bin/sudo", "--"])
            self.assertEqual(command[-5:], ["--lang", "zh", "_manage", "init", "{}"])
            self.assertIsNone(launch.call_args.kwargs["input"])
            common.set_language("invalid")
            cli.manage("install-cli", payload=b"archive")
            self.assertIn("en", launch.call_args.args[0])
            self.assertNotIn("invalid", launch.call_args.args[0])
            self.assertEqual(launch.call_args.kwargs["input"], b"archive")

    def test_existing_manager_is_preserved_in_both_languages(self):
        with patch.object(Path, "exists", return_value=True), patch.object(cli.manager, "verify") as verify, \
                patch.object(cli, "manage") as manage:
            for lang, msg in [("zh", "保留原安装"), ("en", "manager preserved")]:
                common.set_language(lang)
                with redirect_stdout(StringIO()) as out:
                    self.assertEqual(cli.dispatch(cli.parser().parse_args(["install-cli"])), 0)
                self.assertIn(msg, out.getvalue())
                self.assertIn("V > 3", out.getvalue())
            manage.assert_not_called()
            self.assertEqual(verify.call_count, 2)

    def test_all_guard_reasons_have_localized_descriptions(self):
        tree = ast.parse(Path(guard.__file__).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and \
                    getattr(node.exc.func, "id", None) == "Defer" and isinstance(node.exc.args[0], ast.Constant):
                self.assertIn(node.exc.args[0].value, cli.DEFERRED)
        for key in [*cli.MESSAGES, *("deferred:" + k for k in cli.DEFERRED),
                    "deferred:command_failed:dpkg:1", "deferred:TimeoutExpired"]:
            record = {"at": 0, "outcome": key}
            common.set_language("en")
            self.assertTrue(cli.describe(record).isascii(), key)
            common.set_language("zh")
            self.assertFalse(cli.describe(record).isascii(), key)
            self.assertEqual(record["outcome"], key)

    def test_status_and_saved_diagnostics_follow_reader_language(self):
        config = {"user": "alice", "uid": os.getuid(), "apps": "all", "cache_base": "/缓存", "idle_minutes": 42}
        record = {"at": 1, "outcome": "up_to_date", "error": "Check failed", "error_zh": "检查失败"}
        runtime = {"last_check": {"at": 0, "outcome": "deferred:queued_work_present"}}
        for lang, expected in [("en", "Check failed"), ("zh", "检查失败")]:
            common.set_language(lang)
            with redirect_stdout(StringIO()) as out, \
                    patch.object(cli, "CLI", Path("/nonexistent/sysnest-fixture")), \
                    patch.object(cli.manager, "unit_status", side_effect=["inactive", "disabled"]), \
                    patch.object(apt, "installed", return_value="1.2"), \
                    patch.object(cli, "read", side_effect=[config, {"version": "2.2.0"}, record, record, runtime]):
                cli.status()
            self.assertIn(expected, out.getvalue())
            self.assertEqual(out.getvalue().isascii(), lang == "en")
