# SPDX-License-Identifier: GPL-3.0-only
"""Interactive menu, explicit CLI subcommands and systemd entry points."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import zipfile

from . import VERSION, apt, bundle, manager
from .common import (AG, APPS, BIN, CHAT, CHOICES, CLI, CONFIG, LABEL, MANIFEST, MANUAL, NAME,
                     PACKAGE, PYTHON, REPOS, ROOT_PATH, SERVICE, load_config, managed, targets,
                     STATE, TIMER, Busy, Error, exclusive, minutes, read, write)

MESSAGES = {
    "up_to_date": "已是源内最新版本",
    "waiting_for_exit": "请先退出 Antigravity App 和随包后台",
    "waiting_for_idle": "等待空闲",
    "installing": "正在安装",
    "upgraded": "已安装新版",
    "activity_after_download": "下载期间出现新任务，已推迟安装",
    "package_changed": "软件包已被其他操作修改，已推迟安装",
    "runtime_checked": "已完成后台检查",
    "runtime_deferred": "后台切换推迟",
    "upgraded_runtime_deferred": "已安装新版，后台切换推迟",
    "simulation_ok": "升级模拟通过，未安装",
    "deferred_error": "检查或安装失败，请查看服务日志",
    "retry_later": "上次操作失败，等待重试",
    "waiting_for_stable_idle": "等待连续空闲",
    "waiting_for_desktop_idle": "桌面近期有输入",
    "deferred:desktop_input_clock_unavailable": "无法确认桌面输入状态，可关闭桌面应用后再试",
    "deferred:live_thread_not_idle": "有对话正在运行或等待输入",
    "deferred:persisted_turn_not_idle": "持锁对话尚未结束",
    "deferred:queued_work_present": "有排队任务",
    "deferred:background_terminal_sandbox_or_cloud_executor_present": "仍有后台命令、终端或执行器",
    "deferred:other_codex_process_present": "有独立 Codex 进程",
    "deferred:apt_or_dpkg_running": "APT 或 dpkg 正忙",
    "deferred:unrecognized_independent_backend": "存在未识别的独立后台，需人工核查",
    "deferred:already_attempted_this_package_review_required": "本版本已尝试切换，请检查日志",
    "waiting_for_client_reconnect": "等待客户端重连",
    "remote_listener_retired_waiting_for_client_reconnect": "旧后台已退出，请重新连接远程设备",
    "restarted_waiting_for_runtime_verification": "已请求重启桌面，等待核验",
    "app_not_running_no_action": "应用未运行，保持关闭",
    "healthy_no_stale_targets": "没有遗留的旧进程",
    "apt_ready": "可以安装",
}
FAILURES = (OSError, Error, subprocess.SubprocessError, ValueError, KeyError,
            TypeError, IndexError, zipfile.BadZipFile, SyntaxError)


def describe(record):
    if not record:
        return "暂无记录"
    when = datetime.fromtimestamp(record["at"]).strftime("%m-%d %H:%M")
    key = record["outcome"]
    return f"{when}  {MESSAGES.get(key, key)}"


def timer_text():
    running = manager.unit_status("is-active")
    enabled = manager.unit_status("is-enabled")
    if (enabled, running) == ("enabled", "active"):
        return "运行中"
    if (enabled, running) == ("disabled", "inactive"):
        return "已暂停"
    return f"{running} / {enabled}"


def status(details=True):
    cfg = read(CONFIG)
    print(f"  SysNest {read(MANIFEST)['version']}    {timer_text()}    连续空闲 {cfg['idle_minutes']} 分钟")
    print(f"  目标用户 {cfg['user']}")
    for app in managed(cfg):
        system = read(apt.status_file(app), {})
        try:
            installed = apt.installed(app)
        except FAILURES:
            installed = "未安装或已锁定"
        print(f"  {LABEL[app]}  {installed}    候选 {system.get('candidate', '待检查')}")
        print("    最近检查  " + describe(system))
        if not details:
            continue
        if system.get("error"):
            print("    诊断  " + system["error"])
        if system.get("last_manual"):
            print("    手动操作  " + describe(system["last_manual"]))
        if app == AG:
            if system.get("running"):
                print("    上次采样时应用或随包后台仍在运行，不会自动关闭。")
            elif "idle" in system:
                print(f"    连续观测到应用已退出 {system['idle']['seconds']} 秒")
    if not details:
        return
    if CHAT in managed(cfg) and os.getuid() == cfg["uid"]:
        user = read(STATE / "runtime/state.json", {})
        print("  用户后台  " + describe(user.get("last_check")))
        if user.get("last_probe"):
            print("  安装条件  " + describe(user["last_probe"]))
        if "idle" in user:
            print(f"  已观测任务空闲 {user['idle']['seconds']} 秒")
        if user.get("last_manual"):
            print("  手动检查  " + describe(user["last_manual"]))
        remote = user.get("remote_verified")
        if remote:
            print(f"  上次核验的远程 CLI {remote['server']}    对应软件包 {remote['package']}")
            print("  当时可选模型  " + ", ".join(remote.get("models", [])))
        if user.get("awaiting_remote_reconnect"):
            print("  重新连接后会再次核验远程 CLI 和模型列表。")
    print(f"  缓存目录  {Path(cfg['cache_base']) / NAME}")


def doctor():
    print("系统检查 · 只读")
    try:
        arch = manager.platform_check()
    except Error as exc:
        if MANIFEST.exists():
            raise
        from .provision import check_platform
        check_platform()
        if manager.command_record().exists():
            manager.verify_command()
        print("  通过  可独立执行系统初始化")
        print(f"  闲时更新暂不可用。{exc}")
        return 0
    print(f"  通过  systemd、pidfd、APT 和系统架构 {arch}")
    selected = managed(read(CONFIG)) if MANIFEST.exists() else ()
    failed = False
    for app in APPS:
        if not apt.present(app):
            print(f"  {LABEL[app]} 未安装，可选菜单 A")
            failed |= app in selected
            continue
        try:
            version = apt.ready(app)
            print(f"  通过  {PACKAGE[app]} {version}，程序和源配置正常")
        except FAILURES as exc:
            print(f"  需处理  {LABEL[app]}  {exc}")
            failed |= not selected or app in selected
            continue
        if app == CHAT:
            launcher = shutil.which("codex")
            if launcher and CLI.samefile(launcher):
                print("  通过  当前 shell 的 codex 指向 ChatGPT 包内版本")
            else:
                print("  提示  当前 shell 的 codex 未指向包内 CLI。独立 CLI 不会被本工具重启。")
    legacy = subprocess.run(["/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", "antigravity"],
                            text=True, capture_output=True, timeout=10)
    if legacy.stdout.startswith("installed "):
        print(f"  提示  另有旧包 antigravity {legacy.stdout.split()[-1]}，不受管理。新版启动命令为 antigravity-app。")
    if MANIFEST.exists():
        manager.verify()
        print("  通过  已安装的管理器文件与清单一致")
        status()
    elif manager.command_record().exists():
        manager.verify_command()
        print("  通过  独立命令已安装，未启用闲时更新")
    else:
        print("  管理器尚未安装")
    return int(failed)


def ask(label, default=""):
    suffix = f" [{default}]" if default else ""
    return input(label + suffix + "  ").strip() or default


def confirm(prompt, yes=False, word="y"):
    if yes:
        return True
    if not sys.stdin.isatty():
        raise Error("此操作需要交互确认。普通管理操作可指定 --yes，强制切换只接受终端确认。")
    if word == "y":
        return input(prompt + " [y/N]  ").strip().lower() in {"y", "yes", "是"}
    return input(f"{prompt}  输入 {word} 继续，回车取消  ").strip() == word


def sudo():
    return [] if os.getuid() == 0 else ["/usr/bin/sudo", "--"]


def manage(op, *params, payload=b""):
    entry = str(Path(sys.argv[0]).resolve())
    argv = [*sudo(), PYTHON, "-IB", entry, "_manage", op, *params]
    if payload:
        argv.append(bundle.digest(payload))
    return subprocess.run(argv, input=payload).returncode


def default_user():
    return os.environ.get("SUDO_USER", "") if os.getuid() == 0 else pwd.getpwuid(os.getuid()).pw_name


def default_cache():
    # On a separate per-user development volume use its root-owned sibling.
    dev = os.environ.get("DEV_TEMP_BASE")
    if dev and Path(dev).is_absolute():
        volume = Path(dev).parent
        if volume != Path("/") and volume.is_mount():
            return str(volume / "root/cache")
        if volume.is_relative_to("/mnt"):
            raise Error(f"开发盘 {volume} 未挂载，已停止。")
    return "/var/cache"


def app_names(choice):
    return "、".join(LABEL[a] for a in targets(choice))


def choose(prompt, choices=CHOICES, default=None):
    if len(choices) == 1:
        return choices[0]
    mapping = {str(n): app for n, app in enumerate(choices, start=1)}
    print(prompt)
    for number, app in mapping.items():
        print(f"  {number}  {app_names(app)}")
    number = next((key for key, app in mapping.items() if app == default), "")
    key = ask("请输入序号，0 取消", number)
    if key not in mapping:
        raise Error("已取消。")
    return mapping[key]


def available():
    result = []
    for app in APPS:
        try:
            apt.ready(app)
        except FAILURES:
            continue
        result.append(app)
    if len(result) == 2:
        result.append("all")
    return tuple(result)


def client(choice, base=None):
    missing = [app for app in targets(choice) if not apt.present(app)]
    if not missing:
        print("所选客户端已存在，不会重复安装。可用菜单 7 检查或菜单 3 更新。")
        return 0
    base = base or (read(CONFIG)["cache_base"] if MANIFEST.exists() else default_cache())
    print(f"架构 {apt.architecture()}，临时下载目录位于 {base}。")
    for app in missing:
        print(f"  {LABEL[app]}  {PACKAGE[app]}  {REPOS[app]}")
    print("将验证仓库签名并下载软件包。安装前会列出依赖，逐项确认客户端。")
    if AG in missing:
        print("仅安装新版 antigravity-app。保留旧版 antigravity，不会迁移项目或账号。")
    if not confirm("开始下载？"):
        return 1
    entry = str(Path(sys.argv[0]).resolve())
    return subprocess.run([*sudo(), PYTHON, "-IB", entry, "_manage", "client", choice, base]).returncode


def install(args, wizard=False):
    name = args.user or default_user()
    duration = str(args.idle)
    base = args.cache_base or default_cache()
    apps = args.apps
    if wizard:
        choices = available()
        if not choices:
            print("尚未发现可管理的客户端，请先选择要安装的应用。")
            apps = choose("首次安装")
            if client(apps, base):
                return 1
        else:
            apps = choose("选择自动管理的应用", choices, choices[-1])
        name = ask("日常使用客户端的普通用户名", name)
        duration = ask("连续空闲多少分钟后更新", duration)
        base = ask("管理器缓存父目录（须由 root 管理）", base)
    if not apps:
        choices = available()
        if not choices:
            raise Error("未找到可管理的客户端，先选菜单 A 安装，或用 doctor 检查环境。")
        apps = choices[-1]
    home = args.codex_home or (os.getenv("CODEX_HOME") if name == default_user() else None)
    cfg = manager.configuration(name, duration, base, home, apps)
    print(f"将为 {name} 安装 SysNest {VERSION}，连续空闲 {duration} 分钟后分别更新 {app_names(apps)}。")
    print(f"  程序  {BIN}\n  配置  {CONFIG}\n  缓存  {apt.cache_dir(cfg)}")
    if not confirm("安装并启用定时器？", args.yes):
        return 1
    return manage("install", name, duration, base, cfg["codex_home"], apps, payload=bundle.current())


def upgrade(args):
    origin = read(MANIFEST)
    source = args.file
    if not source and Path(sys.argv[0]).resolve() != BIN:
        data = bundle.current()
    elif not source and origin["repository"]:
        print(f"从 GitHub {origin['repository']} 下载最新正式发行包。")
        data = bundle.fetch(origin["repository"])
    else:
        if not source:
            if not sys.stdin.isatty():
                raise Error("请指定 --file /path/to/sysnest.pyz。")
            source = ask("输入新发行包 sysnest.pyz 的路径，回车取消")
            if not source:
                return 1
        path = Path(source).expanduser()
        if not path.is_file() or path.stat().st_size > 2_000_000:
            raise Error("请选择有效的本地发行文件。")
        data = path.read_bytes()
        checksum = path.with_name(path.name + ".sha256")
        if checksum.exists() and checksum.read_text().split()[0:1] != [bundle.digest(data)]:
            raise Error("本地校验文件与发行包不匹配。")
    meta = bundle.inspect(data)
    if args.sha256 and bundle.digest(data) != args.sha256.lower():
        raise Error("SHA-256 校验失败。")
    print(f"管理器 {origin['version']} → {meta['version']}\nSHA-256  {bundle.digest(data)}")
    if not confirm("确认信任此发行包并升级管理器？", args.yes):
        return 1
    return manage("upgrade", payload=data)


def job(mode, choice=None):
    if mode == "force":
        if choice not in (None, CHAT):
            raise Error("强制更新只适用于 ChatGPT。")
        print("强制切换旧版可能中断目标用户在这台设备上的全部在途对话、后台命令和桌面工作。")
        if not confirm("请先保存工作。", word="UPDATE"):
            return 1
    apps = apt.selected(read(CONFIG), mode, choice)
    print("  本次目标  " + "、".join(LABEL[a] for a in apps))
    print("由 systemd 执行本次操作。终端断开后可用 sysnest status 查看结果。", flush=True)
    result = subprocess.run([*sudo(), "/usr/bin/systemd-run", "--quiet", "--wait", "--collect",
                             "--service-type=exec", "--unit=" + MANUAL,
                             "--property=NoNewPrivileges=yes", PYTHON, "-IB", str(BIN), "_job", mode,
                             *([choice] if choice else [])])
    status()
    if result.returncode == 75:
        print("本次操作已推迟。")
    elif result.returncode:
        print(f"操作失败。可运行 sudo journalctl -u {MANUAL}.service -n 30 查看详情。")
    return result.returncode


def privileged(op, params):
    if os.getuid() != 0:
        raise Error("管理系统文件需要管理员权限。")
    os.environ.clear()
    os.environ.update(HOME="/root", PATH=ROOT_PATH, LC_ALL="C", LANG="C.UTF-8")
    os.chdir("/")
    os.umask(0o022)
    if op == "_units":
        if Path(sys.argv[0]).resolve() != BIN or not MANIFEST.exists():
            raise Error("此操作仅在升级过程中可用。")
        write(SERVICE, manager.SERVICE_DATA)
        write(TIMER, manager.TIMER_DATA)
        return 0
    with exclusive():
        if op == "_job":
            return apt.worker(*params)
        action, *values = params
        if action == "init":
            from .provision import apply
            if not sys.stdin.isatty():
                raise Error("系统初始化需要交互终端。")
            return apply(values[0])
        if action in ("install", "upgrade", "install-cli"):
            data = sys.stdin.buffer.read(2_000_001)
            if not values or bundle.digest(data) != values.pop():
                raise Error("传输中的发行包内容发生变化。")
            if action == "install-cli":
                changed = manager.install_command(data)
                print(f"SysNest {VERSION} " + ("已安装。" if changed else "已是当前版本。"))
                print("以后输入 sysnest 即可打开菜单。")
            elif action == "install":
                manager.install(data, manager.configuration(*values))
                print("已安装。以后输入 sysnest 即可打开菜单。")
            elif manager.upgrade(data):
                print("管理器升级完成，已保留配置和定时器状态。")
            else:
                print("管理器已经是此版本。")
        elif action == "client":
            if not sys.stdin.isatty():
                raise Error("首次安装客户端需要在终端查看计划并确认。")
            manager.platform_check()
            choice, base = values
            if MANIFEST.exists():
                manager.verify()
                cfg = load_config()
            else:
                cfg = manager.cache_location(base)
            for app in targets(choice):
                if not apt.install_client(cfg, app, confirm):
                    return 1
        elif action == "apps":
            manager.set_apps(values[0])
            print(f"管理范围已改为 {app_names(values[0])}。")
        elif action == "uninstall-cli":
            manager.uninstall_command()
            print("已卸载独立命令，已完成的初始化设置保留。")
        elif action == "uninstall":
            manager.uninstall()
            print("已卸载管理器。保留所有客户端和用户数据。")
        elif action == "idle":
            manager.set_idle(values[0])
            print("已修改空闲时长。")
        elif action in ("on", "off"):
            manager.verify()
            manager.timer(action == "on")
            print("定时器已启用。" if action == "on" else "已暂停自动安装与后台切换。")
        else:
            raise Error("未知管理操作。")
    return 0


def dispatch(args, wizard=False):
    cmd = args.cmd
    if cmd == "install-cli":
        if MANIFEST.exists():
            manager.verify()
            print("已安装闲时更新管理器，本次保留原安装。需要升级时请在新版菜单选择 9。")
            return 0
        return manage("install-cli", payload=bundle.current())
    if cmd == "init":
        from .bootstrap import wizard as initialize
        return initialize(args.profile, args.dry_run, default_user(), manage)
    if cmd == "client":
        result = client(args.choice, args.cache_base)
        if not result and MANIFEST.exists():
            current = managed(read(CONFIG))
            if not set(targets(args.choice)).issubset(current):
                if confirm("保留现有选择并将两款客户端都加入自动管理？"):
                    return manage("apps", "all")
        elif not result:
            print("如需自动更新，请选择菜单 1 安装管理器。")
        return result
    if cmd == "doctor":
        return doctor()
    if cmd == "install":
        if MANIFEST.exists():
            raise Error("已安装，请选择升级管理器。")
        return install(args, wizard)
    if not MANIFEST.exists():
        if cmd == "uninstall" and manager.command_record().exists():
            if not confirm("卸载独立命令？保留初始化设置。", args.yes, "REMOVE"):
                return 1
            return manage("uninstall-cli")
        raise Error("尚未安装。请先从源码目录或发行文件运行安装向导。")
    if cmd == "status":
        status()
        return 0
    if cmd == "upgrade":
        return upgrade(args)
    if cmd == "uninstall":
        if not confirm("停用定时器并卸载管理器？保留所有客户端及对话。", args.yes, "REMOVE"):
            return 1
        return manage("uninstall")
    if cmd == "apps":
        if args.choice not in available():
            raise Error("所选客户端未安装或源配置异常。请先用菜单 A 安装或菜单 7 诊断。")
        if not confirm(f"将管理范围改为 {app_names(args.choice)}？未选中的客户端会保留。", args.yes):
            return 1
        return manage("apps", args.choice)
    if cmd == "idle":
        return manage("idle", str(minutes(args.minutes)))
    if cmd in {"on", "off"}:
        return manage(cmd)
    if cmd == "logs":
        return subprocess.run([*sudo(), "/usr/bin/journalctl", "--no-pager", "-n", "30",
                               "-u", SERVICE.name, "-u", MANUAL + ".service"]).returncode
    return job("force" if cmd == "update" and args.force else cmd, getattr(args, "app", None))


def parser():
    p = argparse.ArgumentParser(prog="sysnest", description="SysNest · Debian / Ubuntu 个人维护工具箱。直接运行打开中文菜单。")
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd")
    init = sub.add_parser("init", help="交互初始化 Debian / Ubuntu，可独立使用")
    init.add_argument("--profile", choices=("desktop", "company", "public"), help="桌面、公司服务器或公网服务器")
    init.add_argument("--dry-run", action="store_true", help="只预览默认方案，不请求管理员权限")
    sub.add_parser("install-cli", help="仅安装或更新 sysnest 命令，无需客户端或 systemd")
    setup = sub.add_parser("install", help="安装并启用自动更新")
    setup.add_argument("--user", help="日常使用客户端的普通用户")
    setup.add_argument("--apps", choices=CHOICES, help="默认管理当前可用的官方客户端")
    clients = sub.add_parser("client", help="从官方签名源交互安装客户端")
    clients.add_argument("choice", choices=CHOICES)
    clients.add_argument("--cache-base", help="未部署管理器时的下载缓存父目录")
    scope = sub.add_parser("apps", help="选择管理哪款客户端")
    scope.add_argument("choice", choices=CHOICES)
    setup.add_argument("--idle", default=30, type=int, help="连续空闲分钟数，默认 30")
    setup.add_argument("--cache-base", help="由 root 管理的缓存父目录")
    setup.add_argument("--codex-home", help="可选的 CODEX_HOME 绝对路径")
    upgrade = sub.add_parser("upgrade", help="升级管理器，保留设置")
    upgrade.add_argument("--file", help="从本地 sysnest.pyz 升级")
    upgrade.add_argument("--sha256", help="预期的发行文件校验值")
    remove = sub.add_parser("uninstall", help="卸载独立命令或管理器，保留应用和初始化设置")
    for item in (setup, upgrade, remove, scope):
        item.add_argument("--yes", "-y", action="store_true", help="跳过此操作的确认")
    update = sub.add_parser("update", help="立即更新选定客户端")
    update.add_argument("--force", action="store_true", help="只更新 ChatGPT，需终端确认中断旧后台")
    check = sub.add_parser("check", help="刷新索引并模拟升级")
    for op in (update, check):
        op.add_argument("--app", choices=CHOICES, help="默认选择全部受管应用")
    sub.add_parser("idle", help="修改空闲时长").add_argument("minutes", type=int)
    for cmd, help_text in [("status", "查看版本和运行状态"),
                           ("recover", "仅检查并切换 ChatGPT 遗留旧进程，无需联网"), ("doctor", "只读检查环境"),
                           ("on", "启用自动任务"), ("off", "暂停自动任务"), ("logs", "最近 30 条日志")]:
        sub.add_parser(cmd, help=help_text)
    return p


def menu(p):
    while True:
        installed = MANIFEST.exists()
        print(f"\n  SysNest {VERSION}  ·  系统初始化与闲时更新\n  " + "─" * 46)
        print("  I  系统初始化（桌面 / 公司服务器 / 公网服务器）")
        if installed:
            status(details=False)
            choices = {"1": ["status"], "2": ["check"], "3": ["update"], "4": ["recover"],
                       "5": ["idle"], "6": ["off" if manager.unit_status("is-active") == "active" else "on"],
                       "7": ["doctor"], "8": ["logs"], "9": ["upgrade"], "f": ["update", "--force"],
                       "a": ["client"], "m": ["apps"], "u": ["uninstall"]}
            toggle = "暂停定时器" if choices["6"] == ["off"] else "启用定时器"
            print(f"""
  1  查看详细状态              2  检查应用新版
  3  立即更新应用              4  仅切换 ChatGPT 旧后台
  5  修改空闲时长              6  {toggle}
  7  检查系统环境              8  查看日志
  9  升级管理器本身            F  强制更新 ChatGPT 并交接
  A  安装客户端                M  选择管理的客户端
  U  卸载管理器                0  退出""")
        else:
            print("  1  安装管理器并启用闲时更新\n  2  检查系统环境\n  A  安装客户端（可单独安装）")
            choices = {"1": ["install"], "2": ["doctor"], "a": ["client"]}
            if manager.command_record().exists():
                print("  U  卸载独立命令")
                choices["u"] = ["uninstall"]
            print("  0  退出")
        choices["i"] = ["init"]
        key = ask("\n请选择").lower()
        if key in ("0", "q", ""):
            return 0
        if key not in choices:
            print("请输入菜单中的序号。")
            continue
        cmd = choices[key]
        try:
            if cmd == ["client"]:
                cmd.append(choose("安装哪些客户端？已安装的会跳过。"))
            elif cmd == ["apps"]:
                cmd.append(choose("选择要管理的客户端，缺少应用请先选 A", default=read(CONFIG)["apps"]))
            elif cmd in (["check"], ["update"]) and len(managed(read(CONFIG))) == 2:
                cmd.extend(["--app", choose("本次操作的范围", default="all")])
            elif cmd == ["idle"]:
                cmd.append(str(minutes(ask("空闲分钟数（1–1440）", str(read(CONFIG)["idle_minutes"])))))
            code = dispatch(p.parse_args(cmd), wizard=True)
            if code == 0 and cmd[0] in {"upgrade", "uninstall", "install"}:
                return 0
            if code == 1 and cmd[0] in {"upgrade", "uninstall", "install", "update"}:
                print("未完成操作。")
        except FAILURES as exc:
            print(f"操作未完成。{exc}")
        input("\n按回车返回菜单  ")


def main():
    try:
        argv = sys.argv[1:]
        if argv and argv[0] in {"_manage", "_job", "_units"}:
            return privileged(argv[0], argv[1:])
        if argv and argv[0] == "_probe":
            from .guard import worker
            p = argparse.ArgumentParser()
            mode = p.add_mutually_exclusive_group(required=True)
            mode.add_argument("--apt-ready", action="store_true")
            mode.add_argument("--apply", action="store_true")
            p.add_argument("--manual", action="store_true")
            p.add_argument("--force", action="store_true")
            return worker(p.parse_args(argv[1:]))
        p = parser()
        if not argv:
            if sys.stdin.isatty():
                return menu(p)
            p.print_help()
            return 0
        return dispatch(p.parse_args(argv))
    except Busy as exc:
        print(exc, file=sys.stderr)
        return 75
    except (KeyboardInterrupt, EOFError):
        print("\n已退出。")
        return 130
    except FAILURES as exc:
        print(f"操作失败。{exc}", file=sys.stderr)
        return 1
