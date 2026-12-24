# SPDX-License-Identifier: GPL-3.0-only
"""Build an explicit initialization plan. No APT or file changes in this module."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import re
import sys

from .common import Error, ask, display, tr

BASE = ("ca-certificates", "curl", "wget", "unzip", "git", "htop", "screen")
COMPONENTS = (*BASE, "vim", "zsh", "Oh My Zsh")
PROFILES = {
    "personal": (("Personal", "个人"), BASE, "omz"),
    "company": (("Company", "公司"), BASE, "omz"),
}
EXTRAS = ("wget", "unzip", "git", "screen", "iftop", "tcpd", "network-manager")
SHELLS = {"off": ("Off", "不安装"), "plain": ("Basic Zsh", "基础 Zsh"),
          "omz": ("Zsh + Oh My Zsh (candy)", "Zsh + Oh My Zsh（candy）")}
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
    excluded: tuple = ()
    shell_header: bool = False

    @property
    def packages(self):
        names = [x for x in PROFILES[self.profile][1] if x not in self.excluded] if self.base else []
        if self.vim:
            names.append("vim")
        if self.zsh != "off":
            names.append("zsh")
        if self.zsh == "omz":
            names.extend(("ca-certificates", "git"))
        return tuple(dict.fromkeys([*names, *self.extras]))

    def validate(self, users):
        if self.profile not in PROFILES or self.zsh not in SHELLS:
            raise Error("Invalid profile or Zsh option.", "初始化场景或 Zsh 选项无效。")
        for key, value in asdict(self).items():
            if key not in ("users", "extras", "profile", "zsh", "excluded") and type(value) is not bool:
                raise Error("Invalid initialization option.", "初始化选项无效。")
        if (not set(self.users) <= users.keys() or not set(self.extras) <= set(EXTRAS)
                or not set(self.excluded) <= set(BASE) or len(set(self.users)) != len(self.users)):
            raise Error("Invalid account or package selection. Choose again.", "账号或软件选择无效，请重新选择。")
        if self.change_shell and not self.users:
            raise Error("Select existing accounts before changing their login shell.",
                        "请先选择要切换 Shell 的现有账号。")
        if self.default_shell and not self.skeleton:
            raise Error("Select the new user template first.", "请先选中新用户模板。")
        if self.zsh == "off" and (self.change_shell or self.default_shell):
            raise Error("Select Zsh first.", "请先选择 Zsh。")
        if self.shell_header and not self.vim:
            raise Error("Select Vim before enabling script headers.", "请先选择 Vim，再开启脚本头。")
        if self.shell_header and not (self.users or self.skeleton):
            raise Error("Choose 4 to select an account or template for Vim.",
                        "请按 4 为 Vim 选择账号或新用户模板。")
        if not self.packages and not self.upgrade:
            raise Error("No actions selected.", "尚未选择任何操作。")

    def encode(self):
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def decode(cls, raw):
        data = json.loads(raw)
        data.setdefault("excluded", [])
        for key in ("users", "extras", "excluded"):
            if not isinstance(data[key], list) or not all(isinstance(v, str) for v in data[key]):
                raise Error("Invalid initialization parameters.", "初始化参数无效。")
            data[key] = tuple(data[key])
        return cls(**data)


def defaults(profile, current, users):
    selected = (current,) if current != "root" and current in users else ()
    return Plan(profile, selected, zsh=PROFILES[profile][2])


def summary(plan, users):
    def yes(value):
        return tr("yes", "是") if value else tr("no", "否")

    sep = tr(", ", "、")
    none = tr("none", "无")
    targets = [f"{name} ({display(users[name].home)})" for name in plan.users]
    if plan.skeleton:
        targets.append(tr("New user template /etc/skel", "新用户模板 /etc/skel"))
    files = ([".vimrc"] if plan.vim else []) + ([".zshrc"] if plan.zsh != "off" else [])
    title = tr(*PROFILES[plan.profile][0])
    print(tr(f"\n  SysNest | {title} setup plan", f"\n  SysNest · {title}初始化计划"))
    print(tr("  1  Components", "  1  选择组件"), f"{len(selected(plan))}/{len(COMPONENTS)}",
          "   2  Vim", yes(plan.vim), "   3  Shell", tr(*SHELLS[plan.zsh]))
    print(tr("  4  Configure", "  4  配置对象"), sep.join(targets) or tr("No accounts or template", "未选择账号或新用户模板"))
    print(tr("  5  Existing files", "  5  配置冲突"),
          tr("Back up and replace", "备份并替换") if plan.overwrite else tr("Keep", "跳过已有配置"))
    print(tr("  6  Switch selected accounts to Zsh", "  6  将所选账号的登录 Shell 改成 Zsh"), yes(plan.change_shell))
    print(tr("  7  Default to Zsh for new users", "  7  将新用户默认 Shell 改成 Zsh"), yes(plan.default_shell))
    print(tr("  8  Upgrade system packages once", "  8  仅本次升级系统软件包"), yes(plan.upgrade))
    print(tr("  9  Extra packages", "  9  附加包"), " ".join(plan.extras) or none)
    print(tr(" 10  Vim header for new .sh files", " 10  Vim 新建 .sh 自动插入脚本头"), yes(plan.shell_header))
    print(tr("\n  APT plan", "\n  APT 计划"), " ".join(plan.packages) or tr("No new packages", "无新增包"))
    print(tr("  Files to write", "  待写入"), sep.join(files) if targets and files else none)
    if plan.zsh == "omz":
        print(tr("  Keep managed Oh My Zsh or verify and install a pinned copy from GitHub.",
                 "  保留已托管的 Oh My Zsh，首次安装从 GitHub 下载并校验固定版本。"))
    if plan.default_shell:
        print(tr("  Back up and update /etc/adduser.conf and /etc/default/useradd.",
                 "  将备份并更新 /etc/adduser.conf 和 /etc/default/useradd。"))
    if plan.change_shell:
        print(tr("  Current shells", "  现有 Shell"), sep.join(f"{n}={display(users[n].shell)}" for n in plan.users))
    if plan.upgrade:
        print(tr("  Warning! apt-get upgrade may restart services.", "  注意，apt-get upgrade 可能重启系统服务。"))
    if "network-manager" in plan.extras:
        print(tr("  Warning! NetworkManager may interrupt your connection.", "  注意，安装 NetworkManager 可能中断网络连接。"))
    if "root" in plan.users:
        print(tr("  Warning! You selected root explicitly.", "  注意，已明确选择 root 账户。"))


def select_targets(plan, users):
    default = [name for name in users if name != "root"]

    def draw():
        print(tr("Local accounts", "可选本地账号"), " ".join(default) or tr("No regular accounts", "无普通账号"))
        print(tr("Enter names or all for all regular accounts. Add skel for new users. Name root explicitly.",
                 "输入账号名或 all 选择全部普通账号。加 skel 选择新用户模板，root 必须单独写明。"))

    raw = ask("Space-separated names, - to clear, Enter to keep", "用空格分隔，- 清空，回车保留", draw=draw)
    if not raw:
        return plan
    names = [] if raw == "-" else raw.split()
    skeleton = "skel" in names
    chosen = list(dict.fromkeys([n for n in names if n not in ("skel", "all")]
                                + (default if "all" in names else [])))
    if not set(chosen) <= users.keys():
        raise Error("Select local login accounts only. Include root explicitly if needed.",
                    "仅支持本机可登录的普通账号及明确指定的 root。")
    return replace(plan, users=tuple(chosen), skeleton=skeleton, change_shell=False, default_shell=False)


def selected(plan):
    names = set(plan.packages) & set(COMPONENTS)
    if plan.zsh == "omz":
        names.add("Oh My Zsh")
    return names


def components(plan):
    names = selected(plan)
    required = {"ca-certificates", "git", "zsh"}

    def draw():
        print(tr("\n  Components    [x] selected", "\n  组件选择    [x] 已选"))
        for n, name in enumerate(COMPONENTS, 1):
            print(f"  {n:2}  [{'x' if name in names else ' '}] {name}")
        print(tr("  Oh My Zsh needs zsh, git and ca-certificates. Toggling a dependency off disables it.",
                 "  Oh My Zsh 依赖 zsh、git 和 ca-certificates。取消依赖会一并取消 Oh My Zsh。"))
        print(tr("  A  Select all    N  Clear    0  Cancel", "  A  全选    N  全不选    0  放弃修改"))

    while True:
        key = ask("Toggle numbers (e.g. 2 4), Enter to save", "输入编号切换（如 2 4），回车保存", draw=draw).lower()
        if not key:
            mode = "omz" if "Oh My Zsh" in names else "plain" if "zsh" in names else "off"
            return replace(plan, base=bool(names.intersection(BASE)), excluded=tuple(x for x in BASE if x not in names),
                           extras=tuple(x for x in plan.extras if x not in BASE), vim="vim" in names, zsh=mode,
                           shell_header=plan.shell_header and "vim" in names,
                           change_shell=plan.change_shell and mode != "off",
                           default_shell=plan.default_shell and mode != "off")
        if key == "0":
            return plan
        if key in ("a", "n"):
            names = set(COMPONENTS) if key == "a" else set()
            continue
        options = {str(i): x for i, x in enumerate(COMPONENTS, 1)}
        keys = key.replace(",", " ").split()
        if not keys or not set(keys) <= options.keys():
            print(tr("Choose numbers from the list.", "请输入清单中的编号。"))
            continue
        for number in keys:
            item = options[number]
            names.symmetric_difference_update({item})
            if item == "Oh My Zsh" and item in names:
                names.update(required)
            elif not required <= names:
                names.discard("Oh My Zsh")


def edit(plan, users, key):
    if key == "1":
        return components(plan)
    if key == "2":
        return replace(plan, vim=not plan.vim, shell_header=False)
    if key == "10":
        if not plan.vim:
            raise Error("Choose 2 to enable Vim first.", "请先按 2 选择 Vim。")
        return replace(plan, shell_header=not plan.shell_header)
    if key == "3":
        mode = {"off": "omz", "plain": "off", "omz": "plain"}[plan.zsh]
        return replace(plan, zsh=mode, change_shell=False, default_shell=False)
    if key == "4":
        return select_targets(plan, users)
    if key == "9":
        options = EXTRAS
        names = ask("Space-separated packages, - to clear, Enter to keep", "输入包名，用空格分隔，- 清空，回车保留",
                    draw=lambda: print(tr("Available packages", "可选软件"), " ".join(options)))
        if not names:
            return plan
        extra = () if names == "-" else tuple(dict.fromkeys(names.split()))
        if not set(extra) <= set(options):
            raise Error("Choose packages from the list.", "请选择列表中的软件包。")
        return replace(plan, extras=extra)
    flags = {"5": "overwrite", "6": "change_shell",
             "7": "default_shell", "8": "upgrade"}
    if key not in flags:
        raise Error("Enter a number from the menu.", "请输入菜单中的编号。")
    flag = flags[key]
    if key in ("6", "7") and plan.zsh == "off":
        raise Error("Choose 3 to select Zsh first.", "先按 3 选择 Zsh。")
    if (key == "6" and not plan.users) or (key == "7" and not plan.skeleton):
        raise Error("Choose 4 to select existing accounts or skel first.", "先按 4 选择相应的已有账号或 skel。")
    return replace(plan, **{flag: not getattr(plan, flag)})


def profiles():
    print(tr("\n  1  Personal    2  Company    0  Cancel\n  Both start with the same editable selection.",
             "\n  1  个人    2  公司    0  取消\n  两种场景的默认组件相同，下一步可调整。"))


def wizard(profile, dry_run, current, manage, shell_header=False):
    users = local_users()
    if dry_run:
        for name in ([profile] if profile else PROFILES):
            summary(replace(defaults(name, current, users), shell_header=shell_header), users)
        print(tr("\nPreview only. No sudo or changes.", "\n仅预览，未调用 sudo 或执行任何修改。"))
        return 0
    if not sys.stdin.isatty():
        raise Error("Initialization requires a terminal. Use --dry-run for a preview.",
                    "初始化需要交互终端。如只想预览，请加 --dry-run。")
    while not profile:
        key = ask("Select a profile", "请选择场景", draw=profiles)
        if key in ("", "0"):
            return 0
        profile = dict(zip("12", PROFILES)).get(key)
    plan = replace(defaults(profile, current, users), shell_header=shell_header)
    while True:
        key = ask("\nNumber to edit, Enter to review, 0 to cancel", "\n输入编号调整，回车确认计划，0 取消",
                  draw=lambda: summary(plan, users))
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
        if ask("Type APPLY to proceed or press Enter to cancel", "输入 APPLY 执行以上计划，直接回车取消",
               draw=lambda: summary(plan, users)) != "APPLY":
            print(tr("Cancelled.", "已取消。"))
            return 0
        return manage("init", plan.encode())
