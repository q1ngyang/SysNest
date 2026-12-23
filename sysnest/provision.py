# SPDX-License-Identifier: GPL-3.0-only
"""Explicit one-shot initialization. Neither systemd nor app upgrades call this code."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import urlopen

from . import bundle
from .bootstrap import Plan, User, local_users
from .common import Error, ensure_dir, trusted

OMZ_REV = "85eb471f60886ff4344dc7ede65b247640ccb287"
OMZ_SHA = "ce7c42a5ae3fdc5fc5942e2eb5cd6934c8263932bd0ce7ea56058285c5faa721"
OMZ = Path("/usr/local/share/sysnest/oh-my-zsh") / OMZ_REV
SKEL = Path("/etc/skel")
DEFAULTS = {Path("/etc/adduser.conf"): "DSHELL", Path("/etc/default/useradd"): "SHELL"}
APT = "/usr/bin/apt-get"


def check_platform():
    if not re.search(r'^ID="?(debian|ubuntu)"?$', Path("/etc/os-release").read_text(), re.M):
        raise Error("初始化仅支持 Debian 和 Ubuntu。")
    if not os.access(APT, os.X_OK):
        raise Error("找不到 apt-get。")


def install_packages(plan):
    # Keep APT's own TTY review. Never approve removals or reinstall existing programs.
    subprocess.run([APT, "-o", "APT::Update::Error-Mode=any", "update"], check=True)
    if plan.packages:
        subprocess.run([APT, "--no-remove", "--no-upgrade", "--no-install-recommends",
                        "install", *plan.packages], check=True)
    if plan.upgrade:
        subprocess.run([APT, "--no-remove", "upgrade"], check=True)


def extract_omz(data, dest):
    if hashlib.sha256(data).hexdigest() != OMZ_SHA:
        raise Error("Oh My Zsh 下载校验失败，未部署。")
    # Only the pinned runtime, built-in git plugin and candy theme are required.
    with tarfile.open(fileobj=BytesIO(data), mode="r:gz") as archive:
        for member in archive:
            parts = Path(member.name).parts
            if not member.isfile() or len(parts) < 2:
                continue
            if parts[0] != "ohmyzsh-" + OMZ_REV or ".." in parts:
                raise Error("Oh My Zsh 归档路径异常。")
            path = Path(*parts[1:])
            if not (parts[1] in ("lib", "tools", "functions", "completions") or
                    path.as_posix() in ("oh-my-zsh.sh", "themes/candy.zsh-theme", "LICENSE.txt") or
                    parts[1:3] == ("plugins", "git")):
                continue
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as src, target.open("xb") as out:
                out.write(src.read())
            target.chmod(0o755 if member.mode & 0o111 else 0o644)
    for item in ("oh-my-zsh.sh", "themes/candy.zsh-theme", "plugins/git/git.plugin.zsh", "LICENSE.txt"):
        if not (dest / item).is_file():
            raise Error(f"Oh My Zsh 缺少 {item}。")
    (dest / ".sysnest-sha256").write_text(OMZ_SHA + "\n")
    dest.chmod(0o755)


def install_omz():
    ensure_dir(OMZ.parent)
    if os.path.lexists(OMZ):
        trusted(OMZ, directory=True)
        marker = OMZ / ".sysnest-sha256"
        trusted(marker)
        if marker.read_text().strip() != OMZ_SHA:
            raise Error(f"已有未知目录 {OMZ}，已停止。")
        for entry in ("oh-my-zsh.sh", "themes/candy.zsh-theme", "plugins/git/git.plugin.zsh"):
            trusted(OMZ / entry)
        print("已存在选定版本的 Oh My Zsh。")
        return
    print(f"正在校验并安装 Oh My Zsh {OMZ_REV[:12]}…", flush=True)
    with urlopen("https://codeload.github.com/ohmyzsh/ohmyzsh/tar.gz/" + OMZ_REV, timeout=60) as response:
        data = response.read(16 * 1024 * 1024)
    with tempfile.TemporaryDirectory(dir=OMZ.parent, prefix=".setup-") as staging:
        dest = Path(staging) / "tree"
        dest.mkdir()
        extract_omz(data, dest)
        dest.rename(OMZ)


def templates(plan):
    result = {}
    if plan.vim:
        result[".vimrc"] = bundle.template(".vimrc")
    if plan.zsh == "plain":
        result[".zshrc"] = bundle.template("sysnest/zshrc")
    elif plan.zsh == "omz":
        result[".zshrc"] = bundle.template("sysnest/omz.zsh").replace(b"@OMZ@", os.fsencode(OMZ))
    return result


def write_config(path, data, overwrite, uid, mode=0o644):
    """Create without clobbering, or back up a verified ordinary file before replacing."""
    previous = None
    if os.path.lexists(path):
        st = path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != uid
                or st.st_size > 4 * 1024 * 1024):
            print(f"跳过链接、非常规文件、归属异常或过大的文件 {path}")
            return False
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as existing:
            if not os.path.samestat(st, os.fstat(fd)):
                raise Error(f"文件在检查时发生变化 {path}")
            previous = existing.read()
        if previous == data:
            print(f"无需更改 {path}")
            return True
        if not overwrite:
            print(f"保留已有配置 {path}")
            return False
        mode = stat.S_IMODE(st.st_mode) & 0o644
    fd, tmp = tempfile.mkstemp(prefix=".sysnest-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            os.fchmod(out.fileno(), mode)
            out.flush()
            os.fsync(out.fileno())
        if previous is None:
            os.link(tmp, path)
        else:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            backup = path.with_name(f"{path.name}.sysnest-{stamp}-{time.time_ns()}.bak")
            with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as out:
                out.write(previous)
                out.flush()
                os.fsync(out.fileno())
            print(f"已备份 {backup}", flush=True)
            current = path.lstat()
            if not os.path.samestat(st, current) or current.st_ctime_ns != st.st_ctime_ns:
                raise Error(f"文件在备份期间已改变 {path}，已保留原件。")
            os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    print(f"已写入 {path}")
    return True


def configure_home(user, files, overwrite):
    home = user.home
    if home.is_symlink() or not home.is_dir() or home.stat().st_uid != user.uid:
        raise Error(f"请检查 {user.name} 的家目录归属和类型。")
    zsh_ok = True
    for name, data in files.items():
        if name == ".vimrc" and not os.path.lexists(home / name):
            others = (home / ".vim/vimrc", home / ".config/vim/vimrc")
            if any(os.path.lexists(p) for p in others):
                print(f"已有其他 Vim 主配置，跳过 {home / name}")
                continue
        ok = write_config(home / name, data, overwrite, user.uid)
        if name == ".zshrc":
            zsh_ok = ok
    return zsh_ok


def as_owner(user, files, overwrite):
    """Drop privileges before reading or writing anything inside another user's home."""
    if user.uid == 0:
        ensure_dir(user.home)
        return configure_home(user, files, overwrite)
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid == 0:
        result = 1
        try:
            os.setgroups([])
            os.setgid(user.gid)
            os.setuid(user.uid)
            result = 0 if configure_home(user, files, overwrite) else 2
        except Exception as exc:
            print(f"{user.name} 配置失败。{exc}", file=sys.stderr)
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(result)
    _, status = os.waitpid(pid, 0)
    code = os.waitstatus_to_exitcode(status)
    if code not in (0, 2):
        raise Error(f"{user.name} 的配置未完成。")
    return code == 0


def shell_path():
    allowed = Path("/etc/shells").read_text().splitlines()
    for path in ("/bin/zsh", "/usr/bin/zsh"):
        if path in allowed and os.access(path, os.X_OK):
            return path
    raise Error("Zsh 尚未安装或未列入 /etc/shells，保留原 Shell。")


def default_content(data, key, shell):
    # Preserve comments. Debian ships some of these keys commented out.
    text = data.decode()
    match = re.compile(r"^[ \t]*" + key + r"[ \t]*=.*$", re.M)
    value = key + "=" + shell
    changed, count = match.subn(value, text)
    if count > 1:
        raise Error(f"存在多个 {key} 设置，需人工核对。")
    if not count:
        changed = text + ("" if text.endswith("\n") else "\n") + value + "\n"
    return changed.encode()


def set_defaults(shell):
    edits = {}
    for path, key in DEFAULTS.items():
        trusted(path.parent, directory=True)
        trusted(path)
        edits[path] = default_content(path.read_bytes(), key, shell)
    for path, content in edits.items():
        if not write_config(path, content, True, 0):
            raise Error(f"未修改新用户默认 Shell，请检查 {path}。")


def configure(plan, users):
    files = templates(plan)
    if not files:
        return
    shell = shell_path() if plan.change_shell or plan.default_shell else None
    if ".zshrc" in files:
        subprocess.run(["/usr/bin/zsh", "-fn"], input=files[".zshrc"], check=True)
    if plan.skeleton:
        skel = User("skel", 0, 0, SKEL, "")
        ready = as_owner(skel, files, plan.overwrite)
        if plan.default_shell:
            if ready:
                set_defaults(shell)
            else:
                print("新用户模板未采用本次 Zsh 配置，保留默认 Shell。")
    for name in plan.users:
        user = users[name]
        if local_users().get(name) != user:
            raise Error(f"账号 {name} 已变化，请重新确认。")
        ready = as_owner(user, files, plan.overwrite)
        if plan.change_shell and user.shell != shell:
            if not ready:
                print(f"{name} 保留原有 Zsh 配置和 Shell。")
                continue
            subprocess.run(["/usr/sbin/usermod", "-s", shell, name], check=True)
            print(f"已切换 {name} 的登录 Shell。原值为 {user.shell}，下次登录生效。")


def apply(raw):
    check_platform()
    plan = Plan.decode(raw)
    users = local_users()
    plan.validate(users)
    try:
        print("正在刷新软件包索引，按 APT 提示检查变更。", flush=True)
        install_packages(plan)
        if plan.zsh == "omz":
            install_omz()
        configure(plan, users)
    except (OSError, subprocess.SubprocessError, tarfile.TarError, Error) as exc:
        raise Error(f"初始化中止，已完成的步骤和备份保留，可检查后重试。{exc}") from exc
    print("所选初始化步骤已执行完毕，请检查上方的保留或跳过提示。")
    return 0
