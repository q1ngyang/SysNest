# SPDX-License-Identifier: GPL-3.0-only
"""Build an explicit initialization plan. No APT or file changes in this module."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import re
import sys

from .common import Error

PROFILES = {
    "desktop": ("桌面", ("ca-certificates", "curl", "wget", "unzip", "git", "htop"), "omz"),
    "company": ("公司服务器", ("ca-certificates", "curl", "wget", "unzip", "git", "htop", "screen"), "off"),
    "public": ("公网服务器", ("ca-certificates", "curl", "htop", "screen"), "off"),
}
EXTRAS = ("wget", "unzip", "git", "screen", "iftop", "tcpd", "network-manager")
SHELLS = {"off": "不安装", "plain": "基础 Zsh", "omz": "Zsh + Oh My Zsh（candy）"}
INTERACTIVE = {"bash", "sh", "dash", "zsh", "fish", "ksh", "tcsh", "csh"}


@dataclass(frozen=True)
class User:
    name: str
    uid: int
    gid: int
    home: Path
    shell: str


def local_users(passwd=Path("/etc/passwd"), login=Path("/etc/login.defs")):
    """Use only local interactive accounts. Never infer a login from a directory name."""
    limits = dict(UID_MIN=1000, UID_MAX=60000)
    if login.is_file():
        for key, value in re.findall(r"^(UID_MIN|UID_MAX)\s+(\d+)", login.read_text(), re.M):
            limits[key] = int(value)
    result = {}
    for line in passwd.read_text().splitlines():
        fields = line.split(":")
        if len(fields) != 7:
            continue
        name, _, uid, gid, _, home, shell = fields
        path = Path(home)
        if (not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*", name)
                or not uid.isdecimal() or not gid.isdecimal() or not path.is_absolute()
                or path == Path("/") or ".." in path.parts or not path.is_dir() or path.is_symlink()
                or Path(shell).name not in INTERACTIVE):
            continue
        if name == "root":
            if int(uid) != 0 or int(gid) != 0 or path != Path("/root"):
                continue
        elif not (0 < int(uid) and limits["UID_MIN"] <= int(uid) <= limits["UID_MAX"]):
            continue
        result[name] = User(name, int(uid), int(gid), path, shell)
    return result


@dataclass(frozen=True)
class Plan:
    profile: str
    users: tuple = ()
    base: bool = True
    vim: bool = True
    zsh: str = "off"
    extras: tuple = ()
    skeleton: bool = False
    overwrite: bool = False
    change_shell: bool = False
    default_shell: bool = False
    upgrade: bool = False

    @property
    def packages(self):
        names = list(PROFILES[self.profile][1]) if self.base else []
        if self.vim:
            names.append("vim")
        if self.zsh != "off":
            names.append("zsh")
        if self.zsh == "omz":
            names.extend(("ca-certificates", "git"))
        return tuple(dict.fromkeys([*names, *self.extras]))

    def validate(self, users):
        if self.profile not in PROFILES or self.zsh not in SHELLS:
            raise Error("初始化场景或 Zsh 选项无效。")
        for key, value in asdict(self).items():
            if key not in ("users", "extras", "profile", "zsh") and type(value) is not bool:
                raise Error("初始化选项无效。")
        if (not set(self.users) <= users.keys() or not set(self.extras) <= set(EXTRAS)
                or len(set(self.users)) != len(self.users)):
            raise Error("账号或软件选择无效，请重新选择。")
        if self.profile != "desktop" and "network-manager" in self.extras:
            raise Error("服务器场景不安装 NetworkManager。")
        if self.change_shell and not self.users:
            raise Error("请先选择要切换 Shell 的现有账号。")
        if self.default_shell and not self.skeleton:
            raise Error("请先选中新用户模板。")
        if self.zsh == "off" and (self.change_shell or self.default_shell):
            raise Error("请先选择 Zsh。")
        if not self.packages and not self.upgrade:
            raise Error("尚未选择任何操作。")

    def encode(self):
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def decode(cls, raw):
        data = json.loads(raw)
        for key in ("users", "extras"):
            if not isinstance(data[key], list) or not all(isinstance(v, str) for v in data[key]):
                raise Error("初始化参数无效。")
            data[key] = tuple(data[key])
        return cls(**data)


def defaults(profile, current, users):
    selected = (current,) if current != "root" and current in users else ()
    return Plan(profile, selected, zsh=PROFILES[profile][2])


def summary(plan, users):
    def yes(value):
        return "是" if value else "否"

    targets = [f"{name} ({users[name].home})" for name in plan.users]
    if plan.skeleton:
        targets.append("新用户模板 /etc/skel")
    files = ([".vimrc"] if plan.vim else []) + ([".zshrc"] if plan.zsh != "off" else [])
    print(f"\n  SysNest · {PROFILES[plan.profile][0]}初始化计划")
    print("  1  常用包", yes(plan.base), "   2  Vim", yes(plan.vim), "   3  Zsh", SHELLS[plan.zsh])
    print("  4  配置对象", "、".join(targets) or "未选择账号或新用户模板")
    print("  5  配置冲突", "备份并替换" if plan.overwrite else "跳过已有配置")
    print("  6  将所选账号的登录 Shell 改成 Zsh", yes(plan.change_shell))
    print("  7  将新用户默认 Shell 改成 Zsh", yes(plan.default_shell))
    print("  8  系统整体升级", yes(plan.upgrade))
    print("  9  附加包", " ".join(plan.extras) or "无")
    print("\n  APT 计划", " ".join(plan.packages) or "无新增包")
    print("  待写入", "、".join(files) if targets and files else "无")
    if plan.zsh == "omz":
        print("  将从 GitHub 下载固定版本的 Oh My Zsh 到 /usr/local/share/sysnest/，校验后部署。")
    if plan.default_shell:
        print("  将备份并更新 /etc/adduser.conf 和 /etc/default/useradd。")
    if plan.change_shell:
        print("  现有 Shell", "、".join(f"{n}={users[n].shell}" for n in plan.users))
    if plan.upgrade:
        print("  注意，apt-get upgrade 可能重启系统服务。")
    if "network-manager" in plan.extras:
        print("  注意，安装 NetworkManager 可能中断网络连接。")
    if "root" in plan.users:
        print("  注意，已明确选择 root 账户。")


def select_targets(plan, users):
    default = [name for name in users if name != "root"]
    print("可选本地账号", " ".join(default) or "无普通账号")
    print("输入账号名或 all 选择全部普通账号。加 skel 选择新用户模板，root 必须单独写明。")
    raw = input("用空格分隔，- 清空，回车保留  ").strip()
    if not raw:
        return plan
    names = [] if raw == "-" else raw.split()
    skeleton = "skel" in names
    chosen = list(dict.fromkeys([n for n in names if n not in ("skel", "all")]
                                + (default if "all" in names else [])))
    if not set(chosen) <= users.keys():
        raise Error("仅支持本机可登录的普通账号及明确指定的 root。")
    return replace(plan, users=tuple(chosen), skeleton=skeleton, change_shell=False, default_shell=False)


def edit(plan, users, key):
    if key == "3":
        mode = {"off": "plain", "plain": "omz", "omz": "off"}[plan.zsh]
        return replace(plan, zsh=mode, change_shell=False, default_shell=False)
    if key == "4":
        return select_targets(plan, users)
    if key == "9":
        options = EXTRAS if plan.profile == "desktop" else EXTRAS[:-1]
        print("可选软件", " ".join(options))
        names = input("输入包名，用空格分隔，- 清空，回车保留  ").strip()
        if not names:
            return plan
        extra = () if names == "-" else tuple(dict.fromkeys(names.split()))
        if not set(extra) <= set(options):
            raise Error("请选择列表中的软件包。")
        return replace(plan, extras=extra)
    flags = {"1": "base", "2": "vim", "5": "overwrite", "6": "change_shell",
             "7": "default_shell", "8": "upgrade"}
    if key not in flags:
        raise Error("请输入菜单中的编号。")
    flag = flags[key]
    if key in ("6", "7") and plan.zsh == "off":
        raise Error("先按 3 选择 Zsh。")
    if (key == "6" and not plan.users) or (key == "7" and not plan.skeleton):
        raise Error("先按 4 选择相应的已有账号或 skel。")
    return replace(plan, **{flag: not getattr(plan, flag)})


def wizard(profile, dry_run, current, manage):
    users = local_users()
    if dry_run:
        for name in ([profile] if profile else PROFILES):
            summary(defaults(name, current, users), users)
        print("\n仅预览，未调用 sudo 或执行任何修改。")
        return 0
    if not sys.stdin.isatty():
        raise Error("初始化需要交互终端。如只想预览，请加 --dry-run。")
    while not profile:
        print("\n  1  桌面（常用软件、Vim、Oh My Zsh）\n  2  公司服务器（常用软件、Vim、screen）"
              "\n  3  公网服务器（精简软件、Vim、screen）\n  0  取消")
        key = input("请选择场景  ").strip()
        if key in ("", "0"):
            return 0
        profile = dict(zip("123", PROFILES)).get(key)
    plan = defaults(profile, current, users)
    while True:
        summary(plan, users)
        key = input("\n输入编号调整，回车确认计划，0 取消  ").strip()
        try:
            if key in ("0", "q"):
                return 0
            if key:
                plan = edit(plan, users, key)
                continue
            plan.validate(users)
        except Error as exc:
            print(exc)
            continue
        if input("输入 APPLY 执行以上计划，直接回车取消  ").strip() != "APPLY":
            print("已取消。")
            return 0
        return manage("init", plan.encode())
