# SPDX-License-Identifier: GPL-3.0-only
"""Refresh install.sh for a branch update, optionally signing the source record."""
import argparse
import base64
import json
from pathlib import Path
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from sysnest import VERSION, bundle  # noqa: E402


def runtime_digest():
    return bundle.runtime_digest({name: (root / name).read_bytes() for name in bundle.FILES})


def refresh(text, repo, signing_key=None):
    info = bundle.parse_installer(text)
    checksum = runtime_digest()
    if (VERSION, checksum) != (info["version"], info["source_sha256"]):
        info.update(version=VERSION, revision=info["revision"] + 1, source_sha256=checksum, signature="")
    if signing_key:
        signature = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(signing_key)],
                                   input=bundle.signed_content(repo, info), stdout=subprocess.PIPE, check=True)
        info["signature"] = base64.b64encode(signature.stdout).decode("ascii")
    line = "sysnest_update = " + json.dumps(bundle.update_fields(info), separators=(",", ":"))
    return bundle.UPDATE_LINE.sub(line, text)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", default="q1ngyang/SysNest", help="owner/repo bound to the signature")
    parser.add_argument("--signing-key", type=Path, help="external PEM private key for signed updates")
    args = parser.parse_args()
    if not bundle.REPOSITORY.fullmatch(args.repository):
        parser.error("Invalid repository name.")
    script = root / "install.sh"
    original = script.read_text(encoding="utf-8")
    updated = refresh(original, args.repository, args.signing_key)
    if original != updated:
        script.write_text(updated, encoding="utf-8")
    record = bundle.parse_installer(updated)
    print("SysNest", bundle.label(record), record["source_sha256"], "signed" if record["signature"] else "unsigned")
