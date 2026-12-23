# SPDX-License-Identifier: GPL-3.0-only
"""Create a self-contained installer/updater and a matching SHA-256 file."""
import argparse
import gzip
from io import BytesIO
import tarfile
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from sysnest import VERSION
from sysnest.bundle import FILES, build, digest  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("out", type=Path, help="output directory outside the repository")
parser.add_argument("--repository", default="", help="GitHub owner/repo for opt-in script upgrades")
parser.add_argument("--source", action="store_true", help="also package the corresponding source")
args = parser.parse_args()
data = build(root, args.repository)
args.out.mkdir(parents=True, exist_ok=True)
asset = args.out / "sysnest.pyz"
asset.write_bytes(data)
asset.chmod(0o755)
asset.with_suffix(".pyz.sha256").write_text(f"{digest(data)}  sysnest.pyz\n")
print(asset)

if args.source:
    prefix = f"sysnest-{VERSION}"
    source = args.out / f"{prefix}.tar.gz"
    paths = set(FILES) | {"README.md", "CHANGELOG.md", "CONTRIBUTING.md", ".gitignore", "install.sh", "tools/build.py",
                          "tools/refresh_installer.py"}
    for pattern in ("tests/test_*.py", "docs/*.md", ".github/workflows/*.yml"):
        paths.update(p.relative_to(root).as_posix() for p in root.glob(pattern))
    with source.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as stream, \
            tarfile.open(mode="w", fileobj=stream) as tar:
        for name in sorted(paths):
            payload = (root / name).read_bytes()
            info = tarfile.TarInfo(f"{prefix}/{name}")
            info.mode = 0o755 if name == "install.sh" else 0o644
            info.size = len(payload)
            tar.addfile(info, BytesIO(payload))
    checksum = digest(source.read_bytes())
    source.with_suffix(".gz.sha256").write_text(f"{checksum}  {source.name}\n")
    print(source)
