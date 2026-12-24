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
            self.assertEqual(plan.zsh, "omz")
            self.assertIn("screen", plan.packages)
        self.assertEqual(tuple(b.PROFILES), ("personal", "company"))
        self.assertEqual(b.defaults("company", "", {}).packages, b.defaults("personal", "", {}).packages)

    def test_all_components_default_and_reversible_exclusions(self):
        original = b.defaults("personal", "alice", self.users)
        self.assertEqual(len(b.selected(original)), 10)
        with patch("builtins.input", side_effect=["2,3 7", "3", ""]):
            plan = b.edit(original, self.users, "1")
        self.assertEqual(plan.excluded, ("curl", "screen"))
        self.assertNotIn("curl", plan.packages)
        self.assertIn("wget", plan.packages)
        self.assertEqual(b.Plan.decode(plan.encode()), plan)
        with patch("builtins.input", side_effect=["n", "a", ""]):
            self.assertEqual(b.components(plan), original)
        with patch("builtins.input", side_effect=["n", "0"]):
            self.assertEqual(b.components(plan), plan)

    def test_omz_dependencies_are_visible_and_reversible(self):
        plan = b.defaults("company", "alice", self.users)
        with patch("builtins.input", side_effect=["5", ""]):
            reduced = b.components(plan)
        self.assertEqual(reduced.zsh, "plain")
        self.assertNotIn("git", reduced.packages)
        with patch("builtins.input", side_effect=["10", ""]):
            self.assertEqual(b.components(reduced), plan)
        with patch("builtins.input", side_effect=["n", ""]):
            empty = b.components(plan)
        self.assertEqual(empty.packages, ())
        with self.assertRaises(Error):
            empty.validate(self.users)

    def test_unknown_or_incompatible_choices_rejected(self):
        for change in (dict(profile="bad"), dict(extras=("--allow-unauthenticated",)),
                       dict(excluded=("unknown",)), dict(users=("service",)),
                       dict(users=("alice", "alice")), dict(change_shell=True),
                       dict(default_shell=True), dict(zsh="bogus"), dict(overwrite="yes")):
            with self.subTest(change=change), self.assertRaises(Error):
                b.Plan(**dict({"profile": "company"}, **change)).validate(self.users)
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
                    b.wizard("personal", False, "alice", manage)
            with patch.object(sys.stdin, "isatty", return_value=True), patch("builtins.input", side_effect=["2", "", ""]):
                self.assertEqual(b.wizard(None, False, "alice", manage), 0)
            manage.assert_not_called()

    def test_interactive_category_selection_and_confirmation(self):
        inputs = ["2", "3", "4", "alice skel", "5", "6", "7", "9", "git iftop", "", "APPLY"]
        manage = Mock(return_value=0)
        with patch.object(b, "local_users", return_value=self.users), patch.object(sys.stdin, "isatty", return_value=True), \
                patch("builtins.input", side_effect=inputs):
            self.assertEqual(b.wizard(None, False, "alice", manage), 0)
        op, raw = manage.call_args.args
        plan = b.Plan.decode(raw)
        self.assertEqual(op, "init")
        self.assertEqual(plan.profile, "company")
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
        self.assertFalse(p.configure_home(self.user, p.templates(b.Plan("personal", zsh="plain")), True))
        self.assertTrue((self.home / ".zshrc").is_symlink())
        self.assertEqual(target.read_text(), "keep")
        (self.home / ".vimrc").unlink()
        xdg = self.home / ".config/vim/vimrc"
        xdg.parent.mkdir(parents=True)
        xdg.write_text("my XDG settings")
        p.configure_home(self.user, p.templates(b.Plan("personal")), True)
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
            p.install_packages(b.Plan("company", upgrade=True))
            self.assertIn("upgrade", run.call_args.args[0])

    def test_failures_stop_later_steps(self):
        with patch.object(p, "check_platform"), patch.object(p, "local_users", return_value=self.users), \
                patch.object(p.subprocess, "run", side_effect=subprocess.CalledProcessError(100, "apt-get")) as run, \
                patch.object(p, "install_omz") as omz, patch.object(p, "configure") as configure:
            with self.assertRaisesRegex(Error, "Initialization stopped"):
                p.apply(b.defaults("personal", "alice", self.users).encode())
            self.assertEqual(run.call_count, 1)
            omz.assert_not_called()
            configure.assert_not_called()

    def test_disabled_or_unverified_zsh_does_not_change_login(self):
        plan = b.Plan("personal", ("alice",), zsh="plain", change_shell=True, skeleton=True, default_shell=True)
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
        data = p.templates(b.Plan("personal", zsh="omz"))[".zshrc"]
        self.assertIn(p.OMZ_REV.encode(), data)
        self.assertIn(b'ZSH_THEME="candy"', data)
        self.assertIn(b"zstyle ':omz:update' mode disabled", data)
        with self.assertRaisesRegex(Error, "verification failed"):
            p.extract_omz(b"not an archive", self.home)
        self.assertFalse(list(self.home.iterdir()))

    def test_zipapp_contains_templates_and_independent_previews(self):
        pyz = self.home / "sysnest.pyz"
        pyz.write_bytes(bundle.build(ROOT))
        for i, lang in enumerate(("en", "zh")):
            out = subprocess.check_output([sys.executable, "-IB", pyz, "--lang", lang, "init", "--dry-run"],
                                          cwd=self.home, text=True)
            for titles, _, _ in b.PROFILES.values():
                self.assertIn(titles[i], out)
            if lang == "en":
                self.assertTrue(out.isascii())
        script = ("import sys; sys.path.insert(0, sys.argv[1]); from sysnest import provision,bootstrap;"
                  "t=provision.templates(bootstrap.Plan('personal',zsh='omz'));"
                  "assert b'candy' in t['.zshrc'];sys.stdout.buffer.write(t['.vimrc'])")
        self.assertEqual(subprocess.check_output([sys.executable, "-IB", "-c", script, pyz], cwd=self.home),
                         (ROOT / ".vimrc").read_bytes())

    @unittest.skipUnless(shutil.which("zsh"), "zsh unavailable")
    def test_shell_syntax(self):
        for kind in ("plain", "omz"):
            subprocess.run(["zsh", "-fn"], input=p.templates(b.Plan("personal", zsh=kind))[".zshrc"], check=True)

    def test_shell_header_is_opt_in_and_requires_vim(self):
        original = b.defaults("personal", "alice", self.users)
        self.assertFalse(original.shell_header)
        plan = b.edit(original, self.users, "10")
        plan.validate(self.users)
        self.assertEqual(b.Plan.decode(plan.encode()), plan)
        self.assertTrue(plan.shell_header)
        self.assertEqual(b.edit(plan, self.users, "10"), original)
        self.assertFalse(b.edit(plan, self.users, "2").shell_header)
        with patch("builtins.input", side_effect=["8", ""]):
            self.assertFalse(b.components(plan).shell_header)
        with self.assertRaises(Error):
            b.edit(b.Plan("personal", vim=False), self.users, "10")
        with self.assertRaises(Error):
            b.Plan("personal", ("alice",), vim=False, shell_header=True).validate(self.users)
        with patch.object(b, "local_users", return_value=self.users), \
                patch.object(cli, "default_user", return_value="alice"), patch.object(cli, "manage") as manage:
            self.assertEqual(cli.dispatch(cli.parser().parse_args(["init", "--shell-header", "--dry-run"])), 0)
            manage.assert_not_called()
        vimrc = self.home / ".vimrc"
        p.configure_home(self.user, p.templates(original), False)
        p.configure_home(self.user, p.templates(plan), False)
        self.assertEqual(vimrc.read_bytes(), (ROOT / ".vimrc").read_bytes())
        p.configure_home(self.user, p.templates(plan), True)
        self.assertIn("let g:sysnest_shell_header = 1", vimrc.read_text())
        self.assertEqual(next(self.home.glob(".vimrc.sysnest-*.bak")).read_bytes(), (ROOT / ".vimrc").read_bytes())

    def check_vim(self, commands, *, header=False):
        (self.home / ".vimrc").write_bytes(p.templates(b.Plan("personal", shell_header=header))[".vimrc"])
        (self.home / "test.vim").write_text("""call assert_equal('', v:errmsg)
set noconfirm
""" + commands + """
call writefile(v:errors, 'results')
if !empty(v:errors)
  cquit
endif
qa!
""")
        result = subprocess.run(["vim", "-Nu", ".vimrc", "-i", "NONE", "-n", "-es", "-S", "test.vim"],
                                cwd=self.home, env=dict(os.environ, HOME=str(self.home), USER="alice"),
                                timeout=15, input=b"\r", capture_output=True)
        log = self.home / "results"
        self.assertTrue(log.exists(), "Vim did not finish the test script")
        self.assertEqual(result.returncode, 0, log.read_text() or result.stderr.decode(errors="replace"))
        self.assertEqual(log.read_text(), "")

    @unittest.skipUnless(shutil.which("vim"), "vim unavailable")
    def test_vim_filetypes_encoding_and_make_tabs(self):
        (self.home / "sample.txt").write_bytes("中文\n".encode("gb18030"))
        (self.home / "bom.txt").write_bytes("中文\n".encode("utf-8-sig"))
        self.check_vim("""
edit example.py
call assert_equal('python', &ft)
call assert_equal('', getline(1))
call assert_equal(4, &shiftwidth)
edit example.sh
call assert_equal('sh', &ft)
call assert_equal('', getline(1))
edit Makefile
call assert_equal('make', &ft)
call assert_false(&expandtab)
edit main.c
call assert_true(&cindent)
edit test.sysnestunknown
call assert_notequal('txt', &ft)
edit sample.txt
call assert_equal('中文', getline(1))
edit bom.txt
call assert_equal('中文', getline(1))
call assert_true(&bomb)
""")

    @unittest.skipUnless(shutil.which("vim"), "vim unavailable")
    def test_vim_original_keys_search_and_completion(self):
        self.check_vim(r"""
call assert_true(&gdefault)
call assert_true(&ignorecase)
call assert_false(&smartcase)
call assert_match('h,l', &whichwrap)
call assert_equal('all', &foldclose)
call assert_equal(3, &foldlevel)
call assert_match('strftime', &statusline)
call assert_true('x-y' =~# '^\k\+$')
for opt in ['menu', 'preview', 'longest']
  call assert_match(opt, &completeopt)
endfor
call assert_equal(v:version >= 902, &completeopt =~# 'fuzzy')
if v:version >= 902
  call assert_match('pum', &wildoptions)
endif
call setline(1, ['foo foo', 'foo foo'])
silent 1s/foo/bar/
silent 2s/foo/bar/g
call assert_equal(['bar bar', 'bar foo'], getline(1,2))
doautocmd InsertLeave
call assert_false(&cursorline)
doautocmd InsertEnter
call assert_true(&cursorline)
call feedkeys("\<F9>", 'xt')
call assert_true(&paste)
call feedkeys("\<F9>", 'xt')
call assert_false(&paste)
""")

    @unittest.skipUnless(shutil.which("vim"), "vim unavailable")
    def test_vim_header_scoped_to_empty_new_shell_buffers(self):
        (self.home / "old.sh").write_text("echo hello\n")
        (self.home / "empty.sh").touch()
        self.check_vim("""
source .vimrc
edit old.sh
call assert_equal(['echo hello'], getline(1, '$'))
edit empty.sh
call assert_equal([''], getline(1, '$'))
edit main.py
call assert_equal([''], getline(1, '$'))
edit test.sh
call assert_equal('#!/bin/bash', getline(1))
call assert_equal('#Author:alice', getline(2))
call assert_equal('#Name:test.sh', getline(4))
call assert_equal(7, line('$'))
doautocmd BufNewFile test.sh
call assert_equal(7, line('$'))
let g:sysnest_header_author = 'Dev'
let g:sysnest_header_blog = 'https://example.org'
edit! another.sh
call assert_equal(['#Author:Dev', '#Blog:https://example.org'], getline(2, 3))
call assert_equal('#Name:another.sh', getline(5))
call assert_equal('', getline('$'))
""", header=True)
        self.assertFalse((self.home / "test.sh").exists())
        self.assertFalse((self.home / "another.sh").exists())
