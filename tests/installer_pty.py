# SPDX-License-Identifier: GPL-3.0-only
"""Drive both README pipelines in a disposable Docker image from the CI runner."""
import os
from pathlib import Path
import pty
import sys

URL = "https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh"
ARCHIVE = "https://codeload.github.com/q1ngyang/SysNest/zip/refs/heads/master"


def prepare(stage):
    # Use the checked-out revision for both downloads, including on pull requests.
    script = Path("install.sh").read_text().replace(ARCHIVE, "file:///setup/source.zip")
    (stage / "install.sh").write_text(script)
    (stage / "bad.sh").write_text(script.replace("file:///setup/source.zip", "file:///setup/install.sh"))
    lines = Path("README.md").read_text().splitlines()
    curl = next(line for line in lines if line.startswith("curl -fsSL "))
    wget = next(line for line in lines if line.startswith("wget -O- "))
    fallback = next(line for line in lines if line.startswith("apt-get update && "))
    assert curl == f"curl -fsSL {URL} | bash" and fallback.endswith(curl)
    (stage / "first.sh").write_text(fallback.replace(URL, "file:///setup/install.sh") + "\n")
    (stage / "second.sh").write_text(wget.replace(URL, "http://127.0.0.1:8190/install.sh") + "\n")


CHECK = """
test -f /.dockerenv
for file in git python3 curl sudo; do test ! -x /usr/bin/$file; done
echo keep > /root/.vimrc
bash -eo pipefail /setup/first.sh
test ! -x /usr/bin/git
test ! -e /etc/systemd/system/sysnest-update.timer
test ! -e /etc/systemd/system/sysnest-apt.timer
test ! -e /etc/apt/apt.conf.d/99zz-sysnest
test -f /etc/sysnest/command.json
sysnest --lang en upgrade --status | grep 'q1ngyang/SysNest @ master'
sysnest --lang zh apt status | grep '原 APT 策略'
test "$(sysnest version)" = "$(sysnest --version)"
sysnest --lang en init --dry-run | grep 'Company setup plan'
sysnest --lang zh init --dry-run | grep '公司初始化计划'
sysnest --lang en init --dry-run --shell-header | grep 'Vim header for new .sh files yes'
sysnest --lang zh codex status | grep 'Codex CLI'
sysnest --lang en agy status | grep 'Antigravity CLI'
sha256sum /usr/local/bin/sysnest /etc/sysnest/command.json > /root/saved
sh /setup/install.sh --no-start
if sh /setup/bad.sh --no-start; then exit 1; fi
sha256sum -c /root/saved
# Emulate two GitHub responses while using the installed program and real
# privileged subprocess. No release, tag, Git client or network is needed.
python3 -IB - <<'PY'
from io import BytesIO
import json
from pathlib import Path
import sys
from unittest.mock import patch
from zipfile import ZipFile

entry = "/usr/local/bin/sysnest"
sys.path.insert(0, entry)
sys.argv = [entry, "--lang", "en", "upgrade", "--yes"]
from sysnest import bundle, cli, manager
original = manager.verify_command()
info = bundle.update_fields(original)
with ZipFile(entry) as archive:
    files = {p: archive.read(p) for p in bundle.FILES}
files[".vimrc"] += b'" Test revision'
info.update(revision=info["revision"] + 1, source_sha256=bundle.runtime_digest(files), signature="")
line = "sysnest_update = " + json.dumps(info, separators=(",", ":"))
buf = BytesIO()
with ZipFile(buf, "w") as archive:
    for name, data in files.items():
        archive.writestr("SysNest-master/" + name, data)
buf.seek(0)
with patch.object(bundle, "github") as github:
    github.return_value.open.side_effect = [BytesIO(line.encode()), buf]
    assert cli.main() == 0
assert manager.verify_command()["revision"] == info["revision"]
PY
sysnest --lang zh upgrade --rollback --yes
sha256sum -c /root/saved
sysnest uninstall --yes
test ! -e /usr/local/bin/sysnest
test ! -e /etc/sysnest/command.json
grep -Fx keep /root/.vimrc

apt-get install -y --no-install-recommends sudo wget
useradd -m -s /bin/bash nestuser
echo 'nestuser ALL=(ALL:ALL) NOPASSWD: ALL' > /etc/sudoers.d/nestuser
chmod 440 /etc/sudoers.d/nestuser
python3 -IB -m http.server 8190 --bind 127.0.0.1 --directory /setup &
server=$!
trap 'kill "$server"' EXIT
curl --retry 5 --retry-connrefused -fsS http://127.0.0.1:8190/install.sh -o /dev/null
runuser -u nestuser -- env SYSNEST_LANG=zh bash -eo pipefail /setup/second.sh
runuser -u nestuser -- sysnest --lang en uninstall --yes
test ! -e /usr/local/bin/sysnest
test ! -e /etc/sysnest/command.json
"""


def exercise(command):
    steps = [
        ("Select  [L] Language", "L"), ("[0] Back", "2"),
        ("请选择  [L] Language", "I"), ("请选择场景", "2"),
        ("回车确认计划", "1"), ("输入编号切换", "3 7"), ("输入编号切换", "3"),
        ("输入编号切换", ""), ("9/10", "3"), ("基础 Zsh", "L"), ("[0] Back", "1"),
        ("Basic Zsh", "0"), ("Press Enter to return", ""), ("Select  [L] Language", "V"),
        ("Roll back one version", "0"), ("Select  [L] Language", "S"), ("System packages (APT)", "3"),
        ("Restore original policy", "0"), ("System packages (APT)", "0"), ("Select  [L] Language", "0"),
        ("请选择  [L] Language", "0"),
    ]
    seen = bytearray()

    def read_menu(fd):
        data = os.read(fd, 4096)
        seen.extend(data)
        if steps and steps[0][0].encode() in seen:
            _, reply = steps.pop(0)
            os.write(fd, (reply + "\n").encode())
            seen.clear()
        return data

    result = pty.spawn(command, master_read=read_menu)
    if os.waitstatus_to_exitcode(result) or steps:
        raise SystemExit(f"Container test failed, remaining steps: {steps}")


if __name__ == "__main__":
    stage = Path(sys.argv[1])
    prepare(stage)
    exercise(["docker", "run", "--rm", "-it", "-e", "DEBIAN_FRONTEND=noninteractive", "-e", "LANG=C",
              "-v", f"{stage}:/setup:ro", os.environ["IMAGE"], "bash", "-euo", "pipefail", "-c", CHECK])
