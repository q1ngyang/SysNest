#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-only
# SysNest bootstrap. Only the final line invokes main, including when piped into sh.
set -eu

fail() {
    printf 'SysNest · %s\n' "$*" >&2
    exit 1
}

as_root() {
    if [ "$(id -u)" = 0 ]; then
        "$@"
    else
        sudo -- "$@"
    fi
}

prepare() {
    # shellcheck disable=SC1091
    . /etc/os-release
    case "${ID:-}" in
        debian|ubuntu) ;;
        *) fail '仅支持 Debian 和 Ubuntu。' ;;
    esac
    if [ "$(id -u)" != 0 ] && ! command -v sudo >/dev/null 2>&1; then
        fail '安装需要管理员权限。请用 root 运行，或使用拥有 sudo 权限的账号。'
    fi
    set --
    if [ ! -x /usr/bin/python3 ] || ! /usr/bin/python3 -IB -c 'import ssl, zipfile, sqlite3' 2>/dev/null; then
        set -- "$@" python3
    fi
    if [ ! -s /etc/ssl/certs/ca-certificates.crt ]; then
        set -- "$@" ca-certificates
    fi
    if [ "$#" -gt 0 ]; then
        printf '将通过 APT 补齐依赖 %s\n' "$*"
        as_root /usr/bin/apt-get -o APT::Update::Error-Mode=any update
        as_root /usr/bin/apt-get install -y --no-remove --no-upgrade --no-install-recommends "$@"
    fi
    /usr/bin/python3 -IB -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
        fail '需要系统 Python 3.10 或更高版本，请使用 Debian 12+ 或 Ubuntu 22.04+。'
}

download() {
    /usr/bin/python3 -IB - "$1" <<'PY'
import hashlib
from io import BytesIO
from pathlib import Path
import re
import sys
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

# Keep this in sync with the runtime files, independent of zip timestamps and docs.
expected = "03fd74b313b746533229addc5dcd96d2945fe5dd1a4ede0b2e05c6f64a93271f"
url = "https://codeload.github.com/q1ngyang/SysNest/zip/refs/heads/master"
root = Path(sys.argv[1])
runtime = re.compile(r"SysNest-master/(LICENSE|__main__\.py|\.vimrc|sysnest/(?:[a-z_]+\.py|zshrc|omz\.zsh))")
try:
    with urlopen(url, timeout=60) as response:
        raw = response.read(4_000_001)
    if len(raw) > 4_000_000:
        sys.exit("SysNest 源码包过大，已停止。")
    with ZipFile(BytesIO(raw)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 8_000_000:
            sys.exit("SysNest 解压大小异常，已停止。")
        files = {}
        for item in archive.infolist():
            match = runtime.fullmatch(item.filename)
            if not match:
                continue
            name = match.group(1)
            if name in files:
                sys.exit("SysNest 源码包有重复文件，已停止。")
            files[name] = archive.read(item)
    digest = hashlib.sha256()
    for name in sorted(files):
        digest.update(name.encode("ascii") + b"\0" + hashlib.sha256(files[name]).digest())
    if digest.hexdigest() != expected:
        sys.exit("SysNest 源码校验失败。请检查网络或稍后重新获取最新安装脚本。")
    for name, data in files.items():
        path = root / name
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
except (OSError, BadZipFile, RuntimeError, ValueError) as exc:
    sys.exit(f"获取 SysNest 失败。{exc}")
PY
}

main() {
    [ "$#" -le 1 ] || fail '用法  sh install.sh [--no-start]'
    case "${1:-}" in
        --help|-h) printf '%s\n' 'sh install.sh  安装并打开 SysNest' 'sh install.sh --no-start  仅安装命令'; exit 0 ;;
        --no-start) start=no ;;
        '') start=yes ;;
        *) fail '用法  sh install.sh [--no-start]' ;;
    esac
    if [ "$start" = yes ] && [ ! -t 0 ]; then
        ( : </dev/tty ) 2>/dev/null || fail '请在交互终端运行，或加 --no-start 仅安装命令。'
        exec </dev/tty
    fi
    prepare
    work=$(mktemp -d -t sysnest.XXXXXXXX)
    trap 'rm -rf -- "$work"' EXIT
    trap 'exit 130' INT
    trap 'exit 143' HUP TERM
    printf '%s\n' '正在从 GitHub 下载并校验 SysNest…'
    download "$work"
    /usr/bin/python3 -IB "$work" install-cli
    if [ "$start" = yes ]; then
        if [ -f /etc/sysnest/manifest.json ]; then
            /usr/bin/python3 -IB "$work"
        else
            /usr/bin/python3 -IB /usr/local/bin/sysnest
        fi
    fi
}

main "$@"
