# SPDX-License-Identifier: GPL-3.0-only
"""Update the hash of the exact source files used by install.sh."""
import hashlib
from pathlib import Path
import re
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from sysnest.bundle import FILES  # noqa: E402


def runtime_digest():
    checksum = hashlib.sha256()
    for name in sorted(FILES):
        checksum.update(name.encode("ascii") + b"\0" + hashlib.sha256((root / name).read_bytes()).digest())
    return checksum.hexdigest()


if __name__ == "__main__":
    script = root / "install.sh"
    updated, count = re.subn('^expected = "[a-f0-9]{64}"$', f'expected = "{runtime_digest()}"',
                             script.read_text(), flags=re.M)
    if count != 1:
        sys.exit("找不到唯一的安装脚本校验字段。")
    script.write_text(updated)
    print("已更新 install.sh 中的运行文件摘要。")
