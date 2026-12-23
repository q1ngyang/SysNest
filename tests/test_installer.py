# SPDX-License-Identifier: GPL-3.0-only
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from sysnest import bundle
from tools.refresh_installer import runtime_digest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "install.sh"


class InstallerTests(unittest.TestCase):
    def test_installer_matches_runtime(self):
        self.assertIn(f'expected = "{runtime_digest()}"', SCRIPT.read_text(),
                      "Refresh with python3 -IB tools/refresh_installer.py")
        subprocess.run(["/bin/sh", "-n", SCRIPT], check=True)
        help_text = subprocess.check_output(["/bin/sh", SCRIPT, "--help"], text=True)
        self.assertIn("--no-start", help_text)

    def test_unknown_args_and_missing_terminal_stop_before_apt(self):
        for args in (["--unknown"], []):
            result = subprocess.run(["/bin/sh", SCRIPT, *args], start_new_session=True,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("SysNest", result.stderr)
            self.assertNotIn("APT", result.stdout)

    def download(self, root, changed=None):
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
        code = SCRIPT.read_text().split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        code = code.replace("https://codeload.github.com/q1ngyang/SysNest/zip/refs/heads/master", source.as_uri())
        self.assertNotIn("https://", code)
        return subprocess.run([sys.executable, "-IB", "-", stage], input=code, text=True,
                              capture_output=True, cwd=root)

    def test_verified_sources_match_local_installer_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self.download(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            stage = root / "stage"
            self.assertEqual(bundle.build(stage), bundle.build(ROOT))
            self.assertFalse((root / "escaped").exists())
            self.assertFalse((stage / "README.md").exists())

    def test_failed_digest_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = self.download(root, ".vimrc")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("校验失败", result.stderr)
            self.assertFalse(list((root / "stage").iterdir()))
