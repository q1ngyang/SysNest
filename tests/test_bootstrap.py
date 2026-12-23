# SPDX-License-Identifier: GPL-3.0-only
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from sysnest import bootstrap as b, bundle, cli, provision as p
from sysnest.common import Error

ROOT = Path(__file__).resolve().parents[1]


class InitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.user = b.User("alice", os.getuid(), os.getgid(), self.home, "/bin/bash")
        self.users = {"alice": self.user, "root": b.User("root", 0, 0, Path("/root"), "/bin/bash")}
        out = redirect_stdout(StringIO())
        self.output = out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def test_profiles_do_not_implicitly_change_login_or_network(self):
        for profile in b.PROFILES:
            plan = b.defaults(profile, "alice", self.users)
            self.assertEqual(plan, b.Plan.decode(plan.encode()))
            plan.validate(self.users)
            self.assertEqual(plan.users, ("alice",))
            self.assertFalse(plan.skeleton or plan.change_shell or plan.default_shell or plan.overwrite or plan.upgrade)
            self.assertNotIn("network-manager", plan.packages)
            self.assertNotIn("tcpd", plan.packages)
            self.assertFalse(b.defaults(profile, "root", self.users).users)
            if profile != "desktop":
                self.assertEqual(plan.zsh, "off")
                self.assertIn("screen", plan.packages)
        self.assertNotIn("git", b.defaults("public", "", {}).packages)
        self.assertIn("git", b.defaults("company", "", {}).packages)
        self.assertEqual(b.defaults("desktop", "", {}).zsh, "omz")

    def test_unknown_or_incompatible_choices_rejected(self):
        for change in (dict(profile="bad"), dict(extras=("--allow-unauthenticated",)),
                       dict(extras=("network-manager",)), dict(users=("service",)),
                       dict(users=("alice", "alice")), dict(change_shell=True),
                       dict(default_shell=True), dict(zsh="bogus"), dict(overwrite="yes")):
            with self.subTest(change=change), self.assertRaises(Error):
                b.Plan(**dict({"profile": "public"}, **change)).validate(self.users)
        with self.assertRaises(Error):
            b.Plan.decode(json.dumps({"users": "root", "extras": []}))

    def test_local_accounts_require_passwd_interactive_shell_and_uid_range(self):
        passwd = self.home / "passwd"
        login = self.home / "login.defs"
        login.write_text("UID_MIN 1200\nUID_MAX 2000\n")
        passwd.write_text("".join(f"{name}:x:{uid}:455::" + str(self.home) + ":" + shell + "\n"
                                  for name, uid, shell in [("alice", 1200, "/bin/bash"), ("service", 1150, "/bin/sh"),
                                                          ("guest", 1201, "/usr/sbin/nologin"),
                                                          ("disabled", 1300, "/bin/false"), ("other", 4000, "/bin/bash"),
                                                          ("alias", 0, "/bin/zsh")]))
        self.assertEqual(b.local_users(passwd, login), {"alice": b.User("alice", 1200, 455, self.home, "/bin/bash")})

    def test_bulk_never_implies_root_and_reselection_clears_shell_flags(self):
        plan = b.Plan("company", zsh="plain", change_shell=True)
        with patch("builtins.input", return_value="all skel"):
            plan = b.select_targets(plan, self.users)
        self.assertEqual(plan.users, ("alice",))
        self.assertTrue(plan.skeleton)
        self.assertFalse(plan.change_shell)
        with patch("builtins.input", return_value="alice root"):
            plan = b.select_targets(plan, self.users)
        self.assertEqual(plan.users, ("alice", "root"))
        self.assertFalse(plan.skeleton)

    def test_cancel_and_noninteractive_preview_never_elevate(self):
        with patch.object(b, "local_users", return_value=self.users), patch.object(cli, "manage") as manage:
            with patch.object(sys.stdin, "isatty", return_value=False):
                self.assertEqual(cli.dispatch(cli.parser().parse_args(["init", "--dry-run"])), 0)
                with self.assertRaises(Error):
                    b.wizard("desktop", False, "alice", manage)
            with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", side_effect=["2", "", ""]):
                self.assertEqual(b.wizard(None, False, "alice", manage), 0)
            manage.assert_not_called()

    def test_interactive_category_selection_and_confirmation(self):
        inputs = ["3", "3", "4", "alice skel", "5", "6", "7", "9", "git iftop", "", "APPLY"]
        manage = Mock(return_value=0)
        with patch.object(b, "local_users", return_value=self.users), patch.object(sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", side_effect=inputs):
            self.assertEqual(b.wizard(None, False, "alice", manage), 0)
        op, raw = manage.call_args.args
        plan = b.Plan.decode(raw)
        self.assertEqual(op, "init")
        self.assertEqual(plan.profile, "public")
        self.assertEqual(plan.zsh, "plain")
        self.assertEqual(plan.extras, ("git", "iftop"))
        self.assertTrue(plan.overwrite and plan.skeleton and plan.change_shell and plan.default_shell)
        self.assertNotIn("root", plan.users)

    def test_command_available_with_and_without_manager(self):
        for installed in (False, True):
            with patch.object(Path, "exists", return_value=installed), patch.object(cli, "status"), \
                    patch.object(cli.manager, "unit_status", return_value="active"), \
                    patch("builtins.input", side_effect=["i", "", "0"]), patch.object(b, "wizard", return_value=0) as init:
                self.assertEqual(cli.menu(cli.parser()), 0)
                init.assert_called_once()

    def test_new_existing_repeat_and_backup(self):
        files = p.templates(b.Plan("company", zsh="plain"))
        vim = self.home / ".vimrc"
        vim.write_bytes(b"my settings")
        vim.chmod(0o600)
        self.assertTrue(p.configure_home(self.user, files, False))
        self.assertEqual(vim.read_bytes(), b"my settings")
        self.assertEqual((self.home / ".zshrc").read_bytes(), files[".zshrc"])
        self.assertTrue(p.configure_home(self.user, files, True))
        self.assertEqual(vim.read_bytes(), files[".vimrc"])
        self.assertEqual(vim.stat().st_mode & 0o777, 0o600)
        self.assertTrue(p.configure_home(self.user, files, True))
        backups = list(self.home.glob("*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), b"my settings")
        self.assertEqual(backups[0].stat().st_mode & 0o777, 0o600)

    def test_links_and_other_vimrc_never_overwritten(self):
        target = self.home / "unrelated"
        target.write_text("keep")
        (self.home / ".zshrc").symlink_to(target)
        (self.home / ".vimrc").hardlink_to(target)
        self.assertFalse(p.configure_home(self.user, p.templates(b.Plan("desktop", zsh="plain")), True))
        self.assertTrue((self.home / ".zshrc").is_symlink())
        self.assertEqual(target.read_text(), "keep")
        (self.home / ".vimrc").unlink()
        xdg = self.home / ".config/vim/vimrc"
        xdg.parent.mkdir(parents=True)
        xdg.write_text("my XDG settings")
        p.configure_home(self.user, p.templates(b.Plan("desktop")), True)
        self.assertFalse((self.home / ".vimrc").exists())
        self.assertEqual(xdg.read_text(), "my XDG settings")

    def test_apt_no_removals_and_no_implicit_upgrade(self):
        with patch.object(p.subprocess, "run") as run:
            p.install_packages(b.Plan("company"))
            self.assertEqual(run.call_count, 2)
            self.assertIn("update", run.call_args_list[0].args[0])
            args = run.call_args.args[0]
            self.assertIn("--no-remove", args)
            self.assertIn("--no-upgrade", args)
            self.assertNotIn("-y", args)
            self.assertTrue(run.call_args.kwargs["check"])
            p.install_packages(b.Plan("public", upgrade=True))
            self.assertIn("upgrade", run.call_args.args[0])

    def test_failures_stop_later_steps(self):
        with patch.object(p, "check_platform"), patch.object(p, "local_users", return_value=self.users), \
                patch.object(p.subprocess, "run", side_effect=subprocess.CalledProcessError(100, "apt-get")) as run, \
                patch.object(p, "install_omz") as omz, patch.object(p, "configure") as configure:
            with self.assertRaisesRegex(Error, "初始化中止"):
                p.apply(b.defaults("desktop", "alice", self.users).encode())
            self.assertEqual(run.call_count, 1)
            omz.assert_not_called()
            configure.assert_not_called()

    def test_disabled_or_unverified_zsh_does_not_change_login(self):
        plan = b.Plan("desktop", ("alice",), zsh="plain", change_shell=True, skeleton=True, default_shell=True)
        with patch.object(p, "local_users", return_value=self.users), patch.object(p, "as_owner", return_value=False), \
                patch.object(p, "set_defaults") as defaults, patch.object(p, "shell_path", return_value="/bin/zsh"), \
                patch.object(p.subprocess, "run") as run:
            p.configure(plan, self.users)
            defaults.assert_not_called()
            self.assertEqual(run.call_count, 1)
            self.assertIn("-fn", run.call_args.args[0])

    def test_shell_defaults_preserve_comments_and_handle_missing_values(self):
        for key in ("DSHELL", "SHELL"):
            old = f"#{key}=/bin/sh\nOTHER=1".encode()
            expected = old + f"\n{key}=/bin/zsh\n".encode()
            self.assertEqual(p.default_content(old, key, "/bin/zsh"), expected)
            self.assertEqual(p.default_content(expected, key, "/bin/zsh"), expected)
            with self.assertRaises(Error):
                p.default_content(expected + expected, key, "/bin/zsh")

    def test_distribution_pins_omz_and_rejects_invalid_downloads(self):
        data = p.templates(b.Plan("desktop", zsh="omz"))[".zshrc"]
        self.assertIn(p.OMZ_REV.encode(), data)
        self.assertIn(b'ZSH_THEME="candy"', data)
        self.assertIn(b"zstyle ':omz:update' mode disabled", data)
        with self.assertRaisesRegex(Error, "校验失败"):
            p.extract_omz(b"not an archive", self.home)
        self.assertFalse(list(self.home.iterdir()))

    def test_zipapp_contains_templates_and_independent_previews(self):
        pyz = self.home / "sysnest.pyz"
        pyz.write_bytes(bundle.build(ROOT))
        out = subprocess.check_output([sys.executable, "-IB", pyz, "init", "--dry-run"], cwd=self.home, text=True)
        for title, _, _ in b.PROFILES.values():
            self.assertIn(title, out)
        script = ("import sys; sys.path.insert(0, sys.argv[1]); from sysnest import provision,bootstrap;"
                  "t=provision.templates(bootstrap.Plan('desktop',zsh='omz'));"
                  "assert b'candy' in t['.zshrc'];sys.stdout.buffer.write(t['.vimrc'])")
        self.assertEqual(subprocess.check_output([sys.executable, "-IB", "-c", script, pyz], cwd=self.home),
                         (ROOT / ".vimrc").read_bytes())

    @unittest.skipUnless(shutil.which("zsh"), "zsh unavailable")
    def test_shell_syntax(self):
        for kind in ("plain", "omz"):
            subprocess.run(["zsh", "-fn"], input=p.templates(b.Plan("desktop", zsh=kind))[".zshrc"], check=True)

    @unittest.skipUnless(shutil.which("vim"), "vim unavailable")
    def test_vim_filetypes_encoding_and_make_tabs(self):
        (self.home / "sample.txt").write_bytes("中文\n".encode("gb18030"))
        (self.home / "test.vim").write_text("""call assert_equal('', v:errmsg)
edit example.py
call assert_equal('python', &ft)
call assert_equal('', getline(1))
call assert_false(&gdefault)
edit example.sh
call assert_equal('sh', &ft)
call assert_equal('', getline(1))
edit Makefile
call assert_equal('make', &ft)
call assert_false(&expandtab)
edit test.sysnestunknown
call assert_notequal('txt', &ft)
edit sample.txt
call assert_equal('中文', getline(1))
if v:version >= 902
  call assert_match('fuzzy', &completeopt)
endif
if !empty(v:errors)
  call writefile(v:errors, 'errors')
  cquit
endif
qa!
""")
        result = subprocess.run(["vim", "-Nu", ROOT / ".vimrc", "-i", "NONE", "-n", "-es", "-S", "test.vim"],
                                cwd=self.home, env=dict(os.environ, HOME=str(self.home)))
        log = self.home / "errors"
        self.assertEqual(result.returncode, 0, log.read_text() if log.exists() else "Vim startup failed")
