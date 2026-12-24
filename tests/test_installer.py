# SPDX-License-Identifier: GPL-3.0-only
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from sysnest import VERSION, bundle
from tools.refresh_installer import refresh, runtime_digest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "install.sh"


class InstallerTests(unittest.TestCase):
    def test_installer_matches_runtime(self):
        text = SCRIPT.read_text()
        info = bundle.parse_installer(text)
        self.assertEqual(info["version"], VERSION)
        self.assertEqual(info["source_sha256"], runtime_digest(), "Refresh with python3 -IB tools/refresh_installer.py")
        self.assertEqual(refresh(text, "q1ngyang/SysNest"), text)
        self.assertEqual(set(bundle.FILES), {p.relative_to(ROOT).as_posix() for p in ROOT.glob("sysnest/*")
                                             if bundle.RUNTIME.fullmatch(p.relative_to(ROOT).as_posix())}
                         | {".vimrc", "__main__.py", "LICENSE"})
        for shell in ("/bin/sh", "/bin/bash"):
            subprocess.run([shell, "-n", SCRIPT], check=True)
            env = dict(os.environ, LC_ALL="C", SYSNEST_LANG="zh")
            help_text = subprocess.check_output([shell, SCRIPT, "--help"], env=env, text=True)
            self.assertIn("仅安装", help_text)
            for option in ("auto", "en"):
                out = subprocess.check_output([shell, "-s", "--", "--lang", option, "--help"],
                                              env=env, input=SCRIPT.read_bytes())
                self.assertTrue(out.isascii())
                self.assertIn(b"--no-start", out)

    def test_truncated_pipe_cannot_start_setup(self):
        script = SCRIPT.read_text()
        # Even a cut in the final invocation must not call main.
        for shell in ("/bin/sh", "/bin/bash"):
            for end in (script.index("main()"), script.rindex("exit 0;"), script.rindex("}")):
                result = subprocess.run([shell, "-s", "--", "--help"], input=script[:end],
                                        text=True, capture_output=True, start_new_session=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")

    def test_unknown_args_and_missing_terminal_stop_before_apt(self):
        for args in (["--unknown"], ["--lang"], ["--lang", "invalid"], []):
            result = subprocess.run(["/bin/sh", SCRIPT, *args], start_new_session=True,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SysNest", result.stderr)
            self.assertNotIn("APT", result.stdout)

    def download(self, root, changed=None, lang="en", payload=None):
        # Run only the exact download/check block against a local archive. No sudo or network.
        source = root / "snapshot.zip"
        stage = root / "stage"
        stage.mkdir()
        with zipfile.ZipFile(source, "w") as archive:
            for path in bundle.FILES:
                data = b"modified" if path == changed else (ROOT / path).read_bytes()
                archive.writestr("SysNest-master/" + path, data)
            archive.writestr("SysNest-master/README.md", "documentation only")
            archive.writestr("SysNest-master/../../escaped", "never extract arbitrary files")
        if payload is not None:
            source.write_bytes(payload)
        code = SCRIPT.read_text().split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        code = code.replace("https://codeload.github.com/q1ngyang/SysNest/zip/refs/heads/master", source.as_uri())
        self.assertNotIn("https://", code)
        return subprocess.run([sys.executable, "-IB", "-", stage, lang], input=code, text=True,
                              capture_output=True, cwd=root)

    def test_verified_sources_match_local_installer_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self.download(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            stage = root / "stage"
            self.assertEqual(bundle.build(stage), bundle.build(ROOT))
            self.assertEqual((stage / "sysnest.pyz").read_bytes(), bundle.build(ROOT, "q1ngyang/SysNest"))
            self.assertFalse((root / "escaped").exists())
            self.assertFalse((stage / "README.md").exists())

    def test_failed_digest_writes_nothing(self):
        for lang, expected in (("en", "verification failed"), ("zh", "校验失败")):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                result = self.download(root, ".vimrc", lang)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.assertFalse(list((root / "stage").iterdir()))

    def test_empty_invalid_and_oversized_archive(self):
        for payload in (b"", b"PK truncated", b"x" * 4_000_001):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                result = self.download(root, payload=payload)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(result.stderr.isascii())
                self.assertNotIn("Traceback", result.stderr)
                self.assertFalse(list((root / "stage").iterdir()))
