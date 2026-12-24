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
import tarfile
import zipfile

from . import VERSION, apt, bundle, catalog, cli_tools, manager, native, schedule, self_update, system_updates
from .common import (AG, APPS, BIN, CHAT, CHOICES, CLI, CONFIG, LABEL, MANIFEST, MANUAL, NAME,
                     PACKAGE, PYTHON, REPOS, ROOT_PATH, SERVICE, load_config, managed, targets,
                     STATE, TIMER, Busy, Error, ask, diagnostic, display, exclusive, language, minutes, read,
                     set_language, tr, write)

FAILURES = (OSError, Error, subprocess.SubprocessError, ValueError, KeyError,
            TypeError, IndexError, zipfile.BadZipFile, tarfile.TarError, SyntaxError)


# Machine-readable outcomes stay unchanged in state files and worker output.
MESSAGES = {
    "not_installed": ("Not installed", "未安装"),
    "up_to_date": ("Up to date", "已是源内最新版本"),
    "waiting_for_exit": ("Quit Antigravity App and its background processes", "请先退出 Antigravity App 和随包后台"),
    "waiting_for_idle": ("Waiting for idle", "等待空闲"),
    "installing": ("Installing", "正在安装"),
    "upgraded": ("Update installed", "已安装新版"),
    "activity_after_download": ("New activity during download. Installation deferred", "下载期间出现新任务，已推迟安装"),
    "package_changed": ("Package changed. Installation deferred", "软件包已被其他操作修改，已推迟安装"),
    "runtime_checked": ("Backend check complete", "已完成后台检查"),
    "runtime_deferred": ("Backend restart deferred", "后台切换推迟"),
    "upgraded_runtime_deferred": ("Updated. Backend restart deferred", "已安装新版，后台切换推迟"),
    "simulation_ok": ("Simulation passed. Nothing installed", "升级模拟通过，未安装"),
    "deferred_error": ("Check or installation failed. See service logs", "检查或安装失败，请查看服务日志"),
    "retry_later": ("Waiting to retry after failure", "上次操作失败，等待重试"),
    "waiting_for_stable_idle": ("Waiting for continuous idle time", "等待连续空闲"),
    "waiting_for_desktop_idle": ("Recent desktop input", "桌面近期有输入"),
    "waiting_for_client_reconnect": ("Waiting for client reconnection", "等待客户端重连"),
    "remote_listener_retired_waiting_for_client_reconnect": (
        "Old backend stopped. Reconnect the remote device", "旧后台已退出，请重新连接远程设备"),
    "restarted_waiting_for_runtime_verification": ("Desktop restart requested. Awaiting verification", "已请求重启桌面，等待核验"),
    "app_not_running_no_action": ("App closed. Leaving it closed", "应用未运行，保持关闭"),
    "healthy_no_stale_targets": ("No outdated processes", "没有遗留的旧进程"),
    "apt_ready": ("Ready to install", "可以安装"),
    "ready_dry_run": ("Ready, preview only", "可以执行，本次仅预览"),
}
DEFERRED = {
    "desktop_input_clock_unavailable": ("Cannot check input. Close the desktop app and retry", "无法确认桌面输入状态，可关闭桌面应用后再试"),
    "live_thread_not_idle": ("A conversation is running or awaiting input", "有对话正在运行或等待输入"),
    "persisted_turn_not_idle": ("A locked conversation is unfinished", "持锁对话尚未结束"),
    "queued_work_present": ("Work is queued", "有排队任务"),
    "background_terminal_sandbox_or_cloud_executor_present": (
        "Background command, terminal or executor still active", "仍有后台命令、终端或执行器"),
    "other_codex_process_present": ("A separate Codex process is running", "有独立 Codex 进程"),
    "apt_or_dpkg_running": ("APT or dpkg is busy", "APT 或 dpkg 正忙"),
    "unrecognized_independent_backend": ("Review the unknown standalone backend", "存在未识别的独立后台，需人工核查"),
    "already_attempted_this_package_review_required": (
        "Already attempted this process or reached retry limit. Check logs", "此进程已尝试切换或已达重试上限，请查看日志"),
    "host_process_namespace_required": ("Host process list required", "需要主机进程列表"),
    "runtime_inaccessible": ("Cannot inspect runtime", "无法检查运行环境"),
    "package_not_fully_configured": ("Package setup incomplete", "软件包配置未完成"),
    "official_managed_daemon_present": ("Vendor-managed daemon detected", "检测到官方管理的守护进程"),
    "official_auto_restart_or_unknown_app_capability": (
        "App may restart automatically or has unknown capabilities", "应用可能自动重启或能力未知"),
    "official_package_lifecycle_management_present": ("Vendor manages package updates", "官方程序正在管理软件包更新"),
    "non_package_runtime_present": ("Runtime outside the official package", "存在非官方包内的运行程序"),
    "multiple_desktop_instances": ("Multiple desktop instances", "有多个桌面实例"),
    "custom_desktop_backend": ("Custom desktop backend detected", "检测到自定义桌面后台"),
    "wrong_control_socket_owner": ("Unexpected control socket owner", "控制套接字所有者不符"),
    "invalid_websocket_handshake": ("WebSocket handshake failed", "WebSocket 握手失败"),
    "control_socket_closed": ("Control socket closed", "控制套接字已关闭"),
    "control_response_too_large": ("Control response too large", "控制响应过大"),
    "unexpected_websocket_frame": ("Unexpected WebSocket frame", "WebSocket 数据帧异常"),
    "rpc_method_not_allowed": ("RPC method not allowed", "不允许该 RPC 方法"),
    "read_only_rpc_rejected": ("Read-only RPC rejected", "只读 RPC 请求被拒绝"),
    "rpc_timeout": ("RPC timed out", "RPC 请求超时"),
    "invalid_thread_pagination": ("Invalid conversation pagination", "对话分页异常"),
    "rollout_running_or_unknown": ("Unfinished or unknown task", "任务未结束或状态未知"),
    "different_codex_home": ("CODEX_HOME differs", "CODEX_HOME 不一致"),
    "control_socket_pid_changed": ("Control socket process changed", "控制套接字进程已改变"),
    "unknown_writer_lock_owner": ("Unknown write lock owner", "写锁所有者未知"),
    "missing_thread_metadata": ("Missing conversation metadata", "缺少对话元数据"),
    "unexpected_history_location": ("Unexpected history path", "历史记录路径异常"),
    "unknown_history_format": ("Unknown history format", "历史记录格式未知"),
    "process_identity_changed": ("Process identity changed", "进程身份已改变"),
    "graceful_exit_timeout_no_force_kill": ("Graceful exit timed out. Process kept", "正常退出超时，进程已保留"),
    "desktop_environment_unavailable": ("Desktop environment unavailable", "桌面环境不可用"),
    "graphical_session_unavailable": ("Graphical session unavailable", "图形会话不可用"),
    "desktop_runtime_unavailable": ("Desktop runtime unavailable", "桌面运行目录不可用"),
    "desktop_authority_unavailable": ("Desktop authorization unavailable", "桌面授权不可用"),
    "desktop_launcher_unavailable": ("Desktop launcher unavailable", "桌面启动器不可用"),
    "remote_launcher_or_home_changed": ("Remote launcher or home changed", "远程启动器或主目录已改变"),
    "unverified_remote_version_or_models": ("Remote version or models unverified", "未核实远程版本或模型列表"),
    "manual_confirmation_required": ("Manual confirmation required", "需要手动确认"),
    "previous_upgrade_not_recovered": ("Previous update still needs recovery", "上次升级尚未恢复"),
    "package_changed_during_check": ("Package changed during check", "检查期间软件包发生变化"),
    "activity_changed_before_restart": ("Activity changed before restart", "重启前活动发生变化"),
    "desktop_backend_reappeared_native_recovery_may_be_active": (
        "Desktop backend returned. Native recovery may be active", "桌面后台再次出现，应用可能正在自行恢复"),
    "another_backend_appeared_before_launch": ("Another backend appeared before launch", "启动前出现其他后台"),
}


def describe(record):
    if not record:
        return tr("No record yet", "暂无记录")
    when = datetime.fromtimestamp(record["at"]).strftime("%m-%d %H:%M")
    key = record["outcome"]
    if key.startswith("deferred:"):
        reason = key.removeprefix("deferred:")
        if reason.startswith("command_failed:"):
            detail = tr("Command failed", "命令失败") + " " + display(reason.split(":", 1)[1])
        elif reason in DEFERRED:
            detail = tr(*DEFERRED[reason])
        else:
            detail = tr("Check failed", "检查失败") + " " + display(reason)
        text = tr("Deferred - ", "已推迟，") + detail
    else:
        text = tr(*MESSAGES[key]) if key in MESSAGES else display(key)
    return f"{when}  {text}"


def timer_text():
    running = manager.unit_status("is-active")
    enabled = manager.unit_status("is-enabled")
    if (enabled, running) == ("enabled", "active"):
        return tr("Running", "运行中")
    if (enabled, running) == ("disabled", "inactive"):
        return tr("Paused", "已暂停")
    states = {"enabled": "已启用", "disabled": "已禁用", "active": "运行中", "inactive": "未运行",
              "failed": "失败", "unknown": "未知", "not-found": "未找到", "masked": "已屏蔽"}
    return tr(f"Timer {running} / {enabled}",
              f"定时器 {states.get(running, running)} / {states.get(enabled, enabled)}")


def status(details=True):
    cfg = read(CONFIG)
    duration = cfg["idle_minutes"]
    print(f"  SysNest {read(MANIFEST)['version']}    {timer_text()}    " +
          tr(f"Idle threshold {duration} min", f"连续空闲 {duration} 分钟"))
    print(tr("  User", "  目标用户"), display(cfg["user"]))
    for app in managed(cfg):
        system = read(apt.status_file(app), {})
        try:
            installed = apt.installed(app)
        except FAILURES:
            installed = tr("Not installed or on hold", "未安装或已锁定")
        candidate = system.get("candidate", tr("Not checked", "待检查"))
        print(f"  {LABEL[app]}  {display(installed)}   ", tr("Candidate", "候选"), display(candidate))
        print(tr("    Last check  ", "    最近检查  ") + describe(system))
        if not details:
            continue
        if system.get("error"):
            detail = tr(system["error"], system.get("error_zh", system["error"]))
            print(tr("    Diagnostic  ", "    诊断  ") + display(detail))
        if system.get("last_manual"):
            print(tr("    Manual action  ", "    手动操作  ") + describe(system["last_manual"]))
        if app == AG:
            if system.get("running"):
                print(tr("    App or backend running at last check. It will stay open.",
                         "    上次采样时应用或随包后台仍在运行，不会自动关闭。"))
            elif "idle" in system:
                seconds = system["idle"]["seconds"]
                print(tr(f"    App closed for {seconds} seconds", f"    连续观测到应用已退出 {seconds} 秒"))
    if not details:
        return
    if CHAT in managed(cfg) and os.getuid() == cfg["uid"]:
        user = read(STATE / "runtime/state.json", {})
        print(tr("  User backend  ", "  用户后台  ") + describe(user.get("last_check")))
        if user.get("last_probe"):
            print(tr("  Install readiness  ", "  安装条件  ") + describe(user["last_probe"]))
        if "idle" in user:
            seconds = user["idle"]["seconds"]
            print(tr(f"  Tasks idle for {seconds} seconds", f"  已观测任务空闲 {seconds} 秒"))
        if user.get("last_manual"):
            print(tr("  Manual check  ", "  手动检查  ") + describe(user["last_manual"]))
        if CLI.is_file():
            disk = subprocess.run([str(CLI), "--version"], capture_output=True, text=True, timeout=10)
            if disk.returncode == 0:
                print(tr("  CLI on disk", "  磁盘 CLI"), display(disk.stdout.strip()))
        stale = user.get("runtime", {}).get("stale_pids", [])
        if stale:
            print(tr("  Outdated processes at last inspection", "  上次检查发现旧进程"), display(stale))
        remote = user.get("remote_verified")
        if remote:
            print(tr("  Last verified remote CLI", "  上次核验的远程 CLI"), display(remote["server"]),
                  tr("   Package", "   对应软件包"), display(remote["package"]))
            print(tr("  Available models  ", "  当时可选模型  ") + display(", ".join(remote.get("models", []))))
        if user.get("awaiting_remote_reconnect"):
            print(tr("  The remote CLI and models will be checked after reconnection.",
                     "  重新连接后会再次核验远程 CLI 和模型列表。"))
    print(tr("  Cache ", "  缓存目录 "), display(Path(cfg["cache_base"]) / NAME))


def doctor():
    print(tr("System check | Read only", "系统检查 · 只读"))
    failed = False
    for tool in cli_tools.LABEL:
        try:
            native.manage(tool, "status", confirm)
        except FAILURES as exc:
            print("  [!] ", cli_tools.LABEL[tool], display(diagnostic(exc)))
            failed = True
    try:
        arch = manager.platform_check()
    except Error as exc:
        if MANIFEST.exists():
            raise
        from .provision import check_platform
        check_platform()
        if manager.command_record().exists():
            manager.verify_command()
        print(tr("  [OK]  Standalone initialization available", "  通过  可独立执行系统初始化"))
        print(tr(f"  Idle updates unavailable. {exc}", f"  闲时更新暂不可用。{exc}"))
        return int(failed)
    print(tr(f"  [OK]  systemd, pidfd, APT and {arch}", f"  通过  systemd、pidfd、APT 和系统架构 {arch}"))
    selected = managed(read(CONFIG)) if MANIFEST.exists() else ()
    for app in APPS:
        if not apt.present(app):
            print(tr(f"  {LABEL[app]} is not installed. Choose A to install it.",
                     f"  {LABEL[app]} 未安装，可选菜单 A"))
            failed |= app in selected
            continue
        try:
            version = apt.ready(app)
            print(tr(f"  [OK]  {PACKAGE[app]} {version}, files and repository verified",
                     f"  通过  {PACKAGE[app]} {version}，程序和源配置正常"))
        except FAILURES as exc:
            print(tr("  [!]  ", "  需处理 "), LABEL[app], display(diagnostic(exc)))
            failed |= not selected or app in selected
            continue
        if app == CHAT:
            launcher = shutil.which("codex")
            if launcher and CLI.samefile(launcher):
                print(tr("  [OK]  codex points to the CLI bundled with ChatGPT",
                         "  通过  当前 shell 的 codex 指向 ChatGPT 包内版本"))
            else:
                print(tr("  Note: codex does not point to the bundled CLI. Standalone CLIs are left running.",
                         "  提示  当前 shell 的 codex 未指向包内 CLI。独立 CLI 不会被本工具重启。"))
    legacy = subprocess.run(["/usr/bin/dpkg-query", "-W", "-f=${db:Status-Status} ${Version}", "antigravity"],
                            text=True, capture_output=True, timeout=10)
    if legacy.stdout.startswith("installed "):
        old = legacy.stdout.split()[-1]
        print(tr(f"  Legacy antigravity {old} is unmanaged. Launch the new app with antigravity-app.",
                 f"  提示  另有旧包 antigravity {old}，不受管理。新版启动命令为 antigravity-app。"))
    if MANIFEST.exists():
        manager.verify()
        print(tr("  [OK]  Installed manager files match the manifest", "  通过  已安装的管理器文件与清单一致"))
        status()
    elif manager.command_record().exists():
        manager.verify_command()
        print(tr("  [OK]  Standalone command installed. Idle updates disabled", "  通过  独立命令已安装，未启用闲时更新"))
    else:
        print(tr("  Manager not installed", "  管理器尚未安装"))
    return int(failed)


def confirm(prompt, yes=False, word="y"):
    if yes:
        return True
    if not sys.stdin.isatty():
        raise Error("Confirm in a terminal. Regular actions accept --yes. Forced restarts require a terminal.",
                    "此操作需要交互确认。普通管理操作可指定 --yes，强制切换只接受终端确认。")
    en, zh = prompt
    if word == "y":
        return ask(en + " [y/N]", zh + " [y/N]").lower() in {"y", "yes", "是"}
    return ask(f"{en} Type {word} to proceed, Enter to cancel.",
               f"{zh} 输入 {word} 继续，回车取消") == word


def sudo():
    return [] if os.getuid() == 0 else ["/usr/bin/sudo", "--"]


def manage(op, *params, payload=b""):
    entry = str(Path(sys.argv[0]).resolve())
    argv = [*sudo(), PYTHON, "-IB", entry, "--lang", language(), "_manage", op, *params]
    if payload:
        argv.append(bundle.digest(payload))
    # An empty input= would replace the terminal with a pipe, breaking APT review.
    return subprocess.run(argv, input=payload or None).returncode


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
            raise Error(f"Development volume {volume} is not mounted. Stopping.", f"开发盘 {volume} 未挂载，已停止。")
    return "/var/cache"


def app_names(choice):
    return tr(", ", "、").join(LABEL[a] for a in targets(choice))


def choose(prompt, choices=CHOICES, default=None):
    if len(choices) == 1:
        return choices[0]
    mapping = {str(n): app for n, app in enumerate(choices, start=1)}

    def draw():
        print(tr(*prompt))
        for number, app in mapping.items():
            print(f"  {number}  {app_names(app)}")

    number = next((key for key, app in mapping.items() if app == default), "")
    key = ask("Enter a number, 0 to cancel", "请输入序号，0 取消", number, draw=draw)
    if key not in mapping:
        raise Error("Cancelled.", "已取消。")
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
        print(tr("Selected apps already installed. Choose A to check or update.",
                 "所选客户端已安装。可用菜单 A 检查或更新。"))
        return 0
    base = base or (read(CONFIG)["cache_base"] if MANIFEST.exists() else default_cache())
    arch = apt.architecture()
    print(tr(f"Architecture {arch}. Temporary download directory under {base}.",
             f"架构 {arch}，临时下载目录位于 {base}。"))
    for app in missing:
        print(f"  {LABEL[app]}  {PACKAGE[app]}  {REPOS[app]}")
    print(tr("SysNest will verify repository signatures. Review dependencies and confirm each app.",
             "将验证仓库签名并下载软件包。安装前会列出依赖，逐项确认客户端。"))
    if AG in missing:
        print(tr("Installing antigravity-app will keep the legacy antigravity package, projects and accounts.",
                 "仅安装新版 antigravity-app。保留旧版 antigravity，不会迁移项目或账号。"))
    if not confirm(("Start downloading?", "开始下载？")):
        return 1
    return manage("client", choice, base)


def install(args, wizard=False):
    name = args.user or default_user()
    duration = str(args.idle)
    base = args.cache_base or default_cache()
    apps = args.apps
    if wizard:
        choices = available()
        if not choices:
            print(tr("No supported apps found. Choose an app to install first.", "尚未发现可管理的客户端，请先选择要安装的应用。"))
            apps = choose(("First installation", "首次安装"))
            if client(apps, base):
                return 1
        else:
            apps = choose(("Select apps for automatic updates", "选择自动管理的应用"), choices, choices[-1])
        name = ask("Regular account that uses the apps", "日常使用客户端的普通用户名", name)
        duration = ask("Minutes of continuous idle time", "连续空闲多少分钟后更新", duration)
        base = ask("Parent directory for the cache (root-owned)", "管理器缓存父目录（须由 root 管理）", base)
    if not apps:
        choices = available()
        if not choices:
            raise Error("No manageable apps found. Choose A to install or run doctor to check the system.",
                        "未找到可管理的客户端，先选菜单 A 安装，或用 doctor 检查环境。")
        apps = choices[-1]
    home = args.codex_home or (os.getenv("CODEX_HOME") if name == default_user() else None)
    cfg = manager.configuration(name, duration, base, home, apps)
    names = app_names(apps)
    print(tr(f"Install SysNest {VERSION} for {name}. Update {names} independently after {duration} idle minutes.",
             f"将为 {name} 安装 SysNest {VERSION}，连续空闲 {duration} 分钟后分别更新 {names}。"))
    print(tr("  Program ", "  程序 "), BIN)
    print(tr("  Config  ", "  配置 "), CONFIG)
    print(tr("  Cache   ", "  缓存 "), display(apt.cache_dir(cfg)))
    if not confirm(("Install and enable the timer?", "安装并启用定时器？"), args.yes):
        return 1
    return manage("install", name, duration, base, cfg["codex_home"], apps, payload=bundle.current())


def upgrade(args):
    origin = self_update.origin()
    repo = origin["repository"]
    if args.key and args.auto != "on":
        raise Error("--key requires --auto on.", "--key 仅用于 --auto on。")
    if args.status:
        self_update.status()
        return 0
    if args.check or args.notes:
        self_update.show(self_update.check(repo), origin, args.notes)
        return 0
    if args.rollback:
        if not manager.previous_file().exists():
            raise Error("No previous version is available.", "没有可回退的上一版本。")
        if not confirm(("Restore the previous SysNest and pause automatic installation?",
                        "回退到上一版 SysNest 并暂停自动安装？"), args.yes, "ROLLBACK"):
            return 1
        return manage("self", "rollback")
    if args.auto or args.auto_check:
        mode = "auto" if args.auto else "check"
        enabled = args.auto or args.auto_check
        extra = []
        if enabled == "on" and not repo:
            raise Error("No repository configured. Use the official installer.", "未绑定更新仓库，请使用官方安装器。")
        if args.auto == "on":
            key = self_update.preferences().get("key")
            path = args.key
            if not path and not key and sys.stdin.isatty() and not args.yes:
                path = ask("Trusted update public key (PEM), Enter to cancel",
                           "请输入已核实的更新公钥路径（PEM），回车取消")
                if not path:
                    return 1
            if path:
                with Path(path).expanduser().open("rb") as stream:
                    key = self_update.public_key(stream.read(16385))
                extra.append(key)
            if not key:
                raise Error("First use requires --key /path/to/trusted-public.pem.",
                            "首次启用请用 --key 指定可信更新公钥。")
            print(tr("Public key SHA-256", "公钥 SHA-256"), bundle.digest(key.encode("ascii")))
            prompt = (f"Trust this key for automatic signed updates from {repo} @ master?",
                      f"信任该公钥并自动安装 {repo} 的 master 分支签名更新？")
        elif args.auto == "off":
            prompt = ("Pause automatic SysNest installation?", "暂停 SysNest 自动安装？")
        elif enabled == "on":
            prompt = ("Check master for SysNest updates daily?", "每天检查 master 分支的 SysNest 更新？")
        else:
            prompt = ("Stop automatic SysNest checks?", "关闭 SysNest 自动检查？")
        if not confirm(prompt, args.yes):
            return 1
        return manage("self", mode, enabled, *extra)

    source = args.file
    entry = Path(sys.argv[0]).resolve()
    key = self_update.preferences().get("key")
    if not source and entry != BIN:
        data = bundle.current()
        if key:
            self_update.verify_source(bundle.inspect(data), key)
    elif not source and repo:
        info = self_update.check(repo)
        if not self_update.show(info, origin):
            return 0
        data = self_update.fetch(info, key)
    else:
        if not source:
            if not sys.stdin.isatty():
                raise Error("Specify --file /path/to/sysnest.pyz.", "请指定 --file /path/to/sysnest.pyz。")
            source = ask("Path to the new sysnest.pyz, Enter to cancel", "输入新安装包 sysnest.pyz 的路径，回车取消")
            if not source:
                return 1
        path = Path(source).expanduser()
        if not path.is_file() or path.stat().st_size > 2_000_000:
            raise Error("Choose a valid local package.", "请选择有效的本地安装包。")
        data = path.read_bytes()
        checksum = path.with_name(path.name + ".sha256")
        if checksum.exists() and checksum.read_text().split()[0:1] != [bundle.digest(data)]:
            raise Error("The local checksum does not match the package.", "本地校验文件与安装包不匹配。")
        if key:
            with path.with_name(path.name + ".sig").open("rb") as sig:
                self_update.verify_signature(data, sig.read(4097), key)
    meta = bundle.inspect(data)
    if args.sha256 and bundle.digest(data) != args.sha256.lower():
        raise Error("SHA-256 verification failed.", "SHA-256 校验失败。")
    print(f"SysNest {bundle.label(origin)} -> {bundle.label(meta)}\nSHA-256  {bundle.digest(data)}", flush=True)
    if not confirm(("Trust this update and upgrade SysNest?", "确认信任本次更新并升级 SysNest？"), args.yes):
        return 1
    return manage("upgrade", payload=data)


def apt_updates(args):
    action = args.action
    if action != "time" and args.at:
        raise Error("Use sysnest apt time HH:MM.", "请使用 sysnest apt time HH:MM。")
    if action == "status":
        system_updates.status()
        return 0
    if action in ("check", "update", "logs"):
        return manage("apt", action)
    if args.at:
        schedule.clock(args.at)
    if action == "time" and not args.at:
        raise Error("Specify local time HH:MM.", "请指定本地时间 HH:MM。")
    if action in system_updates.MODES:
        print(tr("Uses unattended-upgrades (installed if missing). Official sources only. Services may restart.",
                 "使用 unattended-upgrades，缺少时会安装。仅允许系统官方源，部分服务可能重启。"))
        print(tr("The original automatic installer is paused until restored. No automatic reboot.",
                 "接管期间暂停系统原有的自动安装计划，不自动重启系统。"))
    prompts = {
        "security": ("Install security updates daily?", "每天只安装安全更新？"),
        "regular": ("Install security and regular updates daily?", "每天安装安全及常规更新？"),
        "off": ("Disable automatic APT installations including the native schedule?",
                "关闭 APT 自动安装，包括系统原有的定期安装？"),
        "restore": ("Restore the original APT policy?", "恢复系统原有的 APT 更新策略？"),
        "time": (f"Run automatic APT updates daily at {args.at}?", f"每天 {args.at} 执行 APT 自动更新？"),
    }
    if not confirm(prompts[action]):
        return 1
    return manage("apt", action, *([args.at] if args.at else []))


def job(mode, choice=None):
    if mode == "force":
        if choice not in (None, CHAT):
            raise Error("Forced updates are only available for ChatGPT.", "强制更新只适用于 ChatGPT。")
        print(tr("A forced restart may interrupt this user's conversations, background commands and desktop work.",
                 "强制切换旧版可能中断目标用户在这台设备上的全部在途对话、后台命令和桌面工作。"))
        if not confirm(("Save your work first.", "请先保存工作。"), word="UPDATE"):
            return 1
    apps = apt.selected(read(CONFIG), mode, choice)
    print(tr("  Selected  ", "  本次目标  ") + tr(", ", "、").join(LABEL[a] for a in apps))
    print(tr("systemd will run this job. After disconnecting, use sysnest status to view results.",
             "由 systemd 执行本次操作。终端断开后可用 sysnest status 查看结果。"), flush=True)
    result = subprocess.run([*sudo(), "/usr/bin/systemd-run", "--quiet", "--wait", "--collect",
                             "--service-type=exec", "--unit=" + MANUAL, "--setenv=SYSNEST_LANG=" + language(),
                             "--property=NoNewPrivileges=yes", PYTHON, "-IB", str(BIN), "_job", mode,
                             *([choice] if choice else [])])
    status()
    if result.returncode == 75:
        print(tr("Operation deferred.", "本次操作已推迟。"))
    elif result.returncode:
        print(tr(f"Operation failed. Run sudo journalctl -u {MANUAL}.service -n 30 for details.",
                 f"操作失败。可运行 sudo journalctl -u {MANUAL}.service -n 30 查看详情。"))
    return result.returncode


def privileged(op, params):
    if os.getuid() != 0:
        raise Error("Administrator privileges are required to manage system files.", "管理系统文件需要管理员权限。")
    os.environ.clear()
    os.environ.update(HOME="/root", PATH=ROOT_PATH, LC_ALL="C", LANG="C.UTF-8")
    os.chdir("/")
    os.umask(0o022)
    if op == "_units":
        if Path(sys.argv[0]).resolve() != BIN or not MANIFEST.exists():
            raise Error("This action is only available during an upgrade.", "此操作仅在升级过程中可用。")
        write(SERVICE, manager.SERVICE_DATA)
        write(TIMER, manager.TIMER_DATA)
        return 0
    with exclusive():
        if op == "_job":
            return apt.worker(*params)
        action, *values = params
        if action == "daily":
            if values == ["apt"]:
                system_updates.daily()
            elif values == ["self"]:
                self_update.daily()
            else:
                raise Error("Invalid daily job.", "每日任务无效。")
            return 0
        if action == "self":
            if values == ["rollback"]:
                self_update.rollback()
            elif len(values) in (2, 3) and values[1] in ("on", "off"):
                self_update.configure(values[0], values[1] == "on", *values[2:])
                self_update.status()
            else:
                raise Error("Invalid update preferences.", "更新选项无效。")
            return 0
        if action == "apt":
            if values == ["logs"]:
                return system_updates.logs()
            if values in (["check"], ["update"]):
                return system_updates.manual(values == ["update"], confirm)
            if len(values) not in (1, 2):
                raise Error("Invalid APT action.", "APT 操作无效。")
            if values != ["restore"]:
                schedule.installation()
            system_updates.configure(*values)
            return 0
        if action == "remove-client":
            if len(values) != 1 or values[0] not in APPS or not sys.stdin.isatty():
                raise Error("Remove one app from an interactive terminal.", "请在交互终端中一次卸载一款应用。")
            if MANIFEST.exists():
                manager.verify()
            return apt.remove_client(values[0], confirm)
        if action == "omz-dependencies":
            subprocess.run([apt.APT_GET, "-o", "APT::Update::Error-Mode=any", "update"], check=True)
            subprocess.run([apt.APT_GET, "install", "--no-remove", "--no-upgrade", "--no-install-recommends",
                            "git", "zsh"], check=True)
            return 0
        if action == "ip-dependencies":
            from .extras import ip_dependencies
            missing = ip_dependencies()
            if missing:
                subprocess.run([apt.APT_GET, "-o", "APT::Update::Error-Mode=any", "update"], check=True)
                subprocess.run([apt.APT_GET, "install", "--no-remove", "--no-upgrade",
                                "--no-install-recommends", *missing], check=True)
            return 0
        if action in ("ssh-root", "bbr", "hostname", "omz"):
            from . import omz, system
            operations = {"ssh-root": system.ssh_root, "bbr": system.bbr,
                          "hostname": system.hostname, "omz": omz.maintain}
            if (len(values) != 1 or action in ("ssh-root", "bbr") and values[0] not in ("status", "enable", "restore")
                    or action == "omz" and values[0] not in ("status", "check", "install", "uninstall", "update", "on", "off")):
                raise Error("Invalid operation.", "操作无效。")
            operations[action](values[0])
            return 0
        if action == "one-off":
            from .provision import check_platform
            check_platform()
            app, mode, base = values
            return apt.one_off(manager.cache_location(base), app, mode, confirm)
        if action in ("uninstall-cli", "uninstall"):
            from . import omz, system
            (manager.verify_command if action == "uninstall-cli" else manager.verify)()
            for feature, restore in (("ssh-root", system.ssh_root), ("bbr", system.bbr)):
                if system.pending(feature).exists():
                    restore("restore")
            if schedule.state_file("apt").exists():
                system_updates.configure("restore")
            self_update.remove()
            omz.timer(False)
            manager.clean_empty((system.STORE,))
        if action == "init":
            from .provision import apply
            if not sys.stdin.isatty():
                raise Error("Initialization requires an interactive terminal.", "系统初始化需要交互终端。")
            return apply(values[0])
        if action in ("install", "upgrade", "install-cli"):
            data = sys.stdin.buffer.read(2_000_001)
            if not values or bundle.digest(data) != values.pop():
                raise Error("Package changed in transit.", "传输中的安装包内容发生变化。")
            if action == "install-cli":
                meta = bundle.inspect(data)
                key = self_update.preferences().get("key")
                if key:
                    self_update.verify_source(meta, key)
                changed = manager.install_command(data)
                self_update.initial_timer(meta)
                result = tr("Installed", "已安装") if changed else tr("Already current", "已是当前版本")
                print(f"[OK]  {result} SysNest {bundle.label(meta)}  {BIN}")
                print(tr("Run sysnest to open the menu.", "以后输入 sysnest 即可打开菜单。"))
            elif action == "install":
                manager.install(data, manager.configuration(*values))
                self_update.initial_timer(bundle.inspect(data))
                print(tr("Installed. Run sysnest to open the menu.", "已安装。以后输入 sysnest 即可打开菜单。"))
            elif self_update.apply(data):
                print(tr("SysNest updated. Configuration and timer state preserved.",
                         "SysNest 更新完成，已保留配置和定时器状态。"))
            else:
                print(tr("SysNest already current.", "SysNest 已经是此版本。"))
        elif action == "client":
            from .provision import check_platform
            if not sys.stdin.isatty():
                raise Error("Review and confirm the initial app installation in a terminal.",
                            "首次安装客户端需要在终端查看计划并确认。")
            check_platform()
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
            print(tr(f"Now managing {app_names(values[0])}.", f"管理范围已改为 {app_names(values[0])}。"))
        elif action == "uninstall-cli":
            manager.uninstall_command()
            print(tr("Standalone command removed. Initialization settings preserved.",
                     "已卸载独立命令，已完成的初始化设置保留。"))
        elif action == "uninstall":
            manager.uninstall()
            print(tr("Manager removed. All apps and user data preserved.", "已卸载管理器。保留所有客户端和用户数据。"))
        elif action == "idle":
            manager.set_idle(values[0])
            print(tr("Idle time updated.", "已修改空闲时长。"))
        elif action in ("on", "off"):
            manager.verify()
            manager.timer(action == "on")
            print(tr("Timer enabled.", "定时器已启用。") if action == "on" else
                  tr("Automatic updates and backend restarts paused.", "已暂停自动安装与后台切换。"))
        else:
            raise Error("Unknown management action.", "未知管理操作。")
    return 0


def dispatch(args, wizard=False):
    cmd = args.cmd
    if cmd in cli_tools.LABEL:
        return native.manage(cmd, args.action, confirm, args.yes, args.source)
    if cmd == "version":
        print(VERSION)
        return 0
    if cmd == "apt":
        return apt_updates(args)
    if cmd == "upgrade":
        if not (MANIFEST.exists() or manager.command_record().exists()):
            raise Error("Install SysNest first.", "请先安装 SysNest。")
        return upgrade(args)
    if cmd == "uninstall":
        print(tr("SysNest update jobs will be removed and the original APT policy restored.",
                 "将移除 SysNest 更新任务并恢复原 APT 策略。"))
        print(tr("Uninstall restores SysNest SSH and BBR changes and removes its Oh My Zsh timer.",
                 "卸载将恢复 SysNest 更改的 SSH 和 BBR 设置，并移除 Oh My Zsh 定时器。"))
    if cmd == "install-cli":
        if MANIFEST.exists():
            manager.verify()
            print(tr("Existing idle update manager preserved. Choose V > 3 in the new menu to upgrade.",
                     "已安装闲时更新管理器，本次保留原安装。需要升级时请在新版菜单选择 V > 3。"))
            return 0
        return manage("install-cli", payload=bundle.current())
    if cmd in ("ssh-root", "bbr", "omz"):
        action = args.action
        if cmd == "omz":
            from . import omz
            if args.scope == "user" or (args.scope == "auto" and action not in ("on", "off")
                                         and omz.local().source != "SysNest"):
                return omz.personal(action, omz.local("user"), confirm, manage)
            if action == "uninstall":
                print(tr("Removing this shared runtime disables daily updates for all accounts. "
                         "Keep .zshrc and check any unconditional source lines.",
                         "卸载共享版会关闭每日更新，影响所有使用它的账号。保留 .zshrc，请检查旧配置中的加载语句。"))
                if not confirm(("Back up and uninstall shared Oh My Zsh?", "备份并卸载共享版 Oh My Zsh？"), word="REMOVE"):
                    return 1
        prompts = {
            ("omz", "install"): ("Install the shared runtime without changing user settings?",
                                  "安装共享版，保留各账号配置？"),
            ("ssh-root", "enable"): ("Allow root password login until restored? Use a trusted test network and keep a console open.",
                                     "允许 root 密码登录直到手动恢复？仅用于可信测试网络，请保留控制台。"),
            ("ssh-root", "restore"): ("Restore the original SSH policy and reload?", "恢复原 SSH 策略并重载？"),
            ("bbr", "enable"): ("Enable BBR for new TCP connections and persist it?", "为新 TCP 连接开启 BBR 并持久化？"),
            ("bbr", "restore"): ("Restore the original TCP algorithm?", "恢复原 TCP 算法？"),
            ("omz", "on"): ("Update shared Oh My Zsh from GitHub every day?", "每天从 GitHub 更新共享的 Oh My Zsh？"),
            ("omz", "off"): ("Disable daily updates?", "关闭每日自动更新？"),
            ("omz", "update"): ("Update the shared Oh My Zsh runtime?", "更新共享的 Oh My Zsh？"),
        }
        if (cmd, action) in prompts and not confirm(prompts[cmd, action]):
            return 1
        return manage(cmd, action)
    if cmd == "hostname":
        import socket
        from .system import valid_hostname
        old = socket.gethostname()
        if not args.name:
            print(display(old))
            return 0
        if not valid_hostname(args.name):
            raise Error("Invalid hostname. Use letters, numbers, dots and internal hyphens (max 64 characters).",
                        "主机名无效。限英文字母、数字、点和段内短横线，最长 64 个字符。")
        if not confirm((f"Change hostname from {old} to {args.name}?", f"将主机名从 {old} 改为 {args.name}？")):
            return 1
        return manage("hostname", args.name)
    if cmd == "ipquality":
        from .extras import ipquality
        return ipquality(confirm, manage)
    if cmd == "ide":
        from .extras import ide
        return ide(args.action, args.sha256, confirm)
    if cmd in ("check", "update") and args.app in APPS and not getattr(args, "force", False):
        if not MANIFEST.exists() or args.app not in managed(read(CONFIG)):
            return manage("one-off", args.app, cmd, default_cache())
    if cmd == "init":
        from .bootstrap import wizard as initialize
        return initialize(args.profile, args.dry_run, default_user(), manage, args.shell_header)
    if cmd == "client":
        if args.action != "install":
            if args.choice == "all":
                raise Error("Select one application.", "请一次选择一款应用。")
            if args.action == "status":
                catalog.describe(args.choice, catalog.desktop(args.choice))
                return 0
            if args.action == "uninstall":
                if not sys.stdin.isatty():
                    raise Error("Uninstall from a terminal.", "请在交互终端中卸载。")
                return manage("remove-client", args.choice)
            return dispatch(parser().parse_args([args.action, "--app", args.choice]), wizard)
        result = client(args.choice, args.cache_base)
        if not result and MANIFEST.exists():
            current = managed(read(CONFIG))
            if not set(targets(args.choice)).issubset(current):
                added = app_names(next(a for a in targets(args.choice) if a not in current))
                if confirm((f"Add {added} to idle updates and keep the existing selection?",
                            f"将 {added} 加入闲时更新并保留原有选择？")):
                    return manage("apps", "all")
        elif not result:
            print(tr("Choose M to install the manager for automatic updates.", "如需自动更新，请选择菜单 M 安装管理器。"))
        return result
    if cmd == "doctor":
        return doctor()
    if cmd == "install":
        if MANIFEST.exists():
            raise Error("Manager already installed. Choose the upgrade option.", "已安装，请选择升级管理器。")
        return install(args, wizard)
    if not MANIFEST.exists():
        if cmd == "uninstall" and manager.command_record().exists():
            prompt = ("Remove the standalone command and keep initialization settings?", "卸载独立命令？保留初始化设置。")
            if not confirm(prompt, args.yes, "REMOVE"):
                return 1
            return manage("uninstall-cli")
        raise Error("Not installed. Run the setup wizard from source or a local package.",
                    "尚未安装。请先从源码目录或安装包运行安装向导。")
    if cmd == "status":
        status()
        return 0
    if cmd == "uninstall":
        prompt = ("Disable the timer and remove the manager? Apps and conversations will be kept.",
                  "停用定时器并卸载管理器？保留所有客户端及对话。")
        if not confirm(prompt, args.yes, "REMOVE"):
            return 1
        return manage("uninstall")
    if cmd == "apps":
        if args.choice not in available():
            raise Error("App missing or repository invalid. Choose A to install or D to diagnose.",
                        "所选客户端未安装或源配置异常。请先用菜单 A 安装或菜单 D 诊断。")
        apps = [LABEL[app] for app in targets(args.choice)]
        prompt = (f"Manage {', '.join(apps)}? Other apps will be kept.",
                  f"将管理范围改为 {'、'.join(apps)}？未选中的客户端会保留。")
        if not confirm(prompt, args.yes):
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


class HelpFormatter(argparse.HelpFormatter):
    def add_usage(self, usage, actions, groups, prefix=None):
        super().add_usage(usage, actions, groups, tr("usage: ", "用法：") if prefix is None else prefix)


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, add_help=True, **kwargs):
        super().__init__(*args, add_help=False, allow_abbrev=False, formatter_class=HelpFormatter, **kwargs)
        self._positionals.title = tr("arguments", "参数")
        self._optionals.title = tr("options", "选项")
        if add_help:
            self.add_argument("-h", "--help", action="help", help=tr("show help and exit", "显示帮助并退出"))
        if hasattr(self, "color"):  # Python 3.14
            self.color = False

    def error(self, message):
        self.print_usage(sys.stderr)
        if language() == "zh":
            for source, translation in (
                ("unrecognized arguments:", "无法识别的参数："),
                ("the following arguments are required:", "缺少必填参数："),
                ("expected one argument", "需要一个值"),
                ("invalid int value:", "需要整数："),
                ("invalid choice:", "无效选项："),
                ("choose from", "可选值为"),
                ("argument ", "参数 "),
            ):
                message = message.replace(source, translation)
        self.exit(2, f"{self.prog}: " + tr("error: ", "错误：") + display(message) + "\n")


def parser():
    p = Parser(prog="sysnest", description=tr(
        "SysNest | Debian and Ubuntu maintenance. Run without a command to open the menu.",
        "SysNest · Debian / Ubuntu 个人维护工具箱。直接运行打开菜单。"))
    p.add_argument("--lang", choices=("auto", "en", "zh"),
                   help=tr("interface language, overrides SYSNEST_LANG", "界面语言，优先于 SYSNEST_LANG"))
    p.add_argument("--version", action="version", version=VERSION, help=tr("show version and exit", "显示版本并退出"))
    sub = p.add_subparsers(dest="cmd", title=tr("commands", "命令"), metavar=tr("COMMAND", "命令"))
    for tool, label in cli_tools.LABEL.items():
        name = "codex-cli" if tool == "codex" else "antigravity-cli"
        task = sub.add_parser(tool, aliases=[name], help=tr(f"{label} for this account (no GUI)",
                                                          f"当前账号的 {label}（无需图形界面）"))
        task.set_defaults(cmd=tool)
        task.add_argument("--source", choices=("auto", "official", "sysnest"), default="auto",
                          help=tr("prefer publisher or older SysNest copy", "选择官方安装或旧版 SysNest 副本"))
        task.add_argument("action", nargs="?", default="status",
                          choices=("status", "check", "install", "update", "login", "run", "uninstall"),
                          help=tr("manage this standalone CLI or sign in from an SSH terminal",
                                  "管理独立 CLI，或通过 SSH 终端登录"))
        task.add_argument("--yes", "-y", action="store_true",
                          help=tr("confirm install, update or removal", "确认安装、更新或卸载"))
    for cmd, en, zh, actions in (
        ("ssh-root", "root SSH password login for testing", "测试用 SSH root 密码登录", ("status", "enable", "restore")),
        ("bbr", "TCP congestion control", "TCP 拥塞控制", ("status", "enable", "restore")),
        ("omz", "Oh My Zsh", "Oh My Zsh 管理", ("status", "check", "install", "update", "uninstall", "on", "off")),
        ("ide", "Antigravity IDE for this account", "当前用户的 Antigravity IDE", ("status", "check", "install", "update", "uninstall")),
    ):
        task = sub.add_parser(cmd, help=tr(en, zh))
        task.add_argument("action", choices=actions, nargs="?", default="status")
        if cmd == "omz":
            task.add_argument("--scope", choices=("auto", "user", "shared"), default="auto",
                              help=tr("select personal Git checkout or shared runtime", "选择当前账号或共享版"))
        if cmd == "ide":
            task.add_argument("--sha256", help=tr("verified SHA-256 for a new build", "新版的可信 SHA-256"))
    hostname = sub.add_parser("hostname", help=tr("show or change hostname", "查看或修改主机名"))
    hostname.add_argument("name", nargs="?", help=tr("new hostname", "新主机名"))
    sub.add_parser("ipquality", help=tr("download and run xykt/IPQuality", "按需下载运行 xykt/IPQuality"))
    init = sub.add_parser("init", help=tr("initialize Debian or Ubuntu interactively", "交互初始化 Debian / Ubuntu，可独立使用"))
    init.add_argument("--profile", choices=("personal", "company"),
                      help=tr("personal or company", "个人或公司"))
    init.add_argument("--shell-header", action="store_true",
                      help=tr("start with Vim headers for new .sh files enabled", "预选 Vim 新建 .sh 自动插入脚本头"))
    init.add_argument("--dry-run", action="store_true",
                      help=tr("preview defaults without root access", "只预览默认方案，不请求管理员权限"))
    sub.add_parser("install-cli", help=tr("install or update the standalone command",
                                          "仅安装或更新 sysnest 命令，无需客户端或 systemd"))
    setup = sub.add_parser("install", help=tr("install and enable idle updates", "安装并启用自动更新"))
    setup.add_argument("--user", help=tr("regular account that uses the apps", "日常使用客户端的普通用户"))
    setup.add_argument("--apps", choices=CHOICES, help=tr("default to available official apps", "默认管理当前可用的官方客户端"))
    clients = sub.add_parser("client", help=tr("manage official APT applications", "管理官方 APT 应用"))
    clients.add_argument("choice", choices=CHOICES)
    clients.add_argument("action", nargs="?", choices=("status", "check", "install", "update", "uninstall"),
                         default="install", help=tr("manage an official desktop app", "管理官方桌面应用"))
    clients.add_argument("--cache-base", help=tr("download cache parent without the manager", "未部署管理器时的下载缓存父目录"))
    scope = sub.add_parser("apps", help=tr("select apps to manage", "选择管理哪款客户端"))
    scope.add_argument("choice", choices=CHOICES)
    setup.add_argument("--idle", default=30, type=int, help=tr("idle minutes (default 30)", "连续空闲分钟数，默认 30"))
    setup.add_argument("--cache-base", help=tr("root-owned cache parent", "由 root 管理的缓存父目录"))
    setup.add_argument("--codex-home", help=tr("optional absolute CODEX_HOME path", "可选的 CODEX_HOME 绝对路径"))
    sub.add_parser("version", help=tr("show SysNest version", "查看 SysNest 版本"))
    system_apt = sub.add_parser("apt", help=tr("system package updates", "系统软件更新"))
    system_apt.add_argument("action", nargs="?", default="status",
                            choices=("status", "check", "update", "security", "regular", "off", "time", "logs", "restore"))
    system_apt.add_argument("at", nargs="?", metavar="HH:MM", help=tr("local time for 'time'", "time 操作的本地时间"))
    upgrade = sub.add_parser("upgrade", help=tr("update SysNest and keep settings", "更新 SysNest，保留设置"))
    choice = upgrade.add_mutually_exclusive_group()
    choice.add_argument("--status", action="store_true", help=tr("show update policy", "查看自身更新策略"))
    choice.add_argument("--check", action="store_true", help=tr("check the master branch", "检查 master 分支更新"))
    choice.add_argument("--notes", action="store_true", help=tr("show the latest changelog", "查看最新更新日志"))
    choice.add_argument("--auto", choices=("on", "off"), help=tr("automatic signed updates", "自动安装签名版本"))
    choice.add_argument("--auto-check", choices=("on", "off"), help=tr("daily checks", "每日检查"))
    choice.add_argument("--rollback", action="store_true", help=tr("restore last verified backup", "回退至上一版本"))
    choice.add_argument("--file", help=tr("upgrade from a local sysnest.pyz", "从本地 sysnest.pyz 升级"))
    upgrade.add_argument("--key", help=tr("trusted update public key (PEM)", "可信更新公钥（PEM）"))
    upgrade.add_argument("--sha256", help=tr("expected package checksum", "预期的安装包校验值"))
    remove = sub.add_parser("uninstall", help=tr("remove SysNest and keep apps and initialization settings",
                                                 "卸载独立命令或管理器，保留应用和初始化设置"))
    for item in (setup, upgrade, remove, scope):
        item.add_argument("--yes", "-y", action="store_true", help=tr("skip confirmation", "跳过此操作的确认"))
    update = sub.add_parser("update", help=tr("update selected apps now", "立即更新选定客户端"))
    update.add_argument("--force", action="store_true",
                        help=tr("ChatGPT only, confirm interruption in a terminal", "只更新 ChatGPT，需终端确认中断旧后台"))
    check = sub.add_parser("check", help=tr("refresh indexes and simulate upgrades", "刷新索引并模拟升级"))
    for op in (update, check):
        op.add_argument("--app", choices=CHOICES, help=tr("default to all managed apps", "默认选择全部受管应用"))
    idle = sub.add_parser("idle", help=tr("change the idle threshold", "修改空闲时长"))
    idle.add_argument("minutes", type=int, help=tr("idle minutes (1-1440)", "空闲分钟数（1-1440）"))
    for cmd, en, zh in [
        ("status", "show versions and status", "查看版本和运行状态"),
        ("recover", "check and restart outdated ChatGPT processes offline", "仅检查并切换 ChatGPT 遗留旧进程，无需联网"),
        ("doctor", "check the system without changes", "只读检查环境"),
        ("on", "enable automatic jobs", "启用自动任务"),
        ("off", "pause automatic jobs", "暂停自动任务"),
        ("logs", "show the last 30 log entries", "最近 30 条日志"),
    ]:
        sub.add_parser(cmd, help=tr(en, zh))
    return p


def draw_menu(choices):
    print(f"\n  SysNest {VERSION} | " + tr("English", "简体中文"))
    print("  " + "-" * 50)
    self_update.notify()
    print(tr("  I  Initialize system       S  System settings\n"
             "  A  Apps and updates        N  BBR and IP quality",
             "  I  系统初始化          S  系统设置\n"
             "  A  应用与更新          N  BBR 与 IP 质量"))
    if "9" in choices:
        print(tr("  M  Idle updates (desktop apps)", "  M  桌面应用闲时更新"))
    else:
        print(tr("  M  Install manager for desktop idle updates", "  M  桌面应用闲时更新（首次设置）"))
    print(tr("  D  System check", "  D  系统诊断") +
          (tr("            U  Uninstall SysNest", "            U  卸载 SysNest") if "u" in choices else ""))
    print(tr("  V  SysNest updates         0  Exit", "  V  SysNest 更新        0  退出"))


def pick(title, rows, details=None):
    def draw():
        print("\n  " + tr(*title))
        if details:
            details()
        for i, (en, zh, _) in enumerate(rows, 1):
            print(f"  {i}  " + tr(en, zh))
        print(tr("  0  Back", "  0  返回"))

    while True:
        key = ask("Select", "请选择", draw=draw)
        if key in ("0", "", "q"):
            return None
        if key in {str(i) for i in range(1, len(rows) + 1)}:
            return rows[int(key) - 1][2]
        print(tr("Choose an option from the menu.", "请输入菜单中的序号。"))


def submenu(key, choices):
    if key == "v":
        switch = (("Disable automatic checks", "关闭自动检查", ["upgrade", "--auto-check", "off"])
                  if self_update.preferences()["check"] else
                  ("Enable automatic checks", "开启自动检查", ["upgrade", "--auto-check", "on"]))
        return pick(("SysNest updates", "SysNest 更新管理"), [
            ("Check for updates", "检查更新", ["upgrade", "--check"]),
            ("View changelog", "查看更新日志", ["upgrade", "--notes"]),
            ("Update now", "立即更新", ["upgrade"]),
            ("Enable signed automatic updates", "开启自动更新（仅签名版）", ["upgrade", "--auto", "on"]),
            ("Disable automatic installation", "关闭自动安装", ["upgrade", "--auto", "off"]),
            ("Roll back one version", "回退到上一版本", ["upgrade", "--rollback"]), switch], self_update.status)
    if key == "m":
        if "9" not in choices:
            return ["install"]
        toggle = ("Pause timer", "暂停定时器") if choices["6"] == ["off"] else ("Enable timer", "开启定时器")
        return pick(("Idle updates", "闲时更新"), [
            ("Status and versions", "状态与版本", ["status"]), ("Check updates", "检查更新", ["check"]),
            ("Update now", "立即更新", ["update"]), ("Select managed apps", "选择受管应用", ["apps"]),
            ("Change idle time", "修改空闲时长", ["idle"]), (*toggle, choices["6"]),
            ("View logs", "查看日志", ["logs"])])
    while True:
        if key == "s":
            item = pick(("System settings", "系统设置"), [
                ("Root SSH password login", "SSH root 密码登录", "ssh-root"),
                ("Change hostname", "修改主机名", "hostname"),
                ("System packages (APT)", "系统软件更新（APT）", "apt")])
        else:
            item = pick(("Network", "网络工具"), [
                ("TCP BBR", "TCP BBR", "bbr"), ("IP quality (xykt)", "IP 质量检测（xykt）", "ipquality")])
        if not item:
            return None
        if item == "apt":
            cmd = pick(("System packages", "系统软件更新"), [
                ("Check available upgrades", "检查可用更新", ["apt", "check"]),
                ("Upgrade now", "立即更新系统软件", ["apt", "update"]),
                ("Automatic security updates (recommended)", "开启自动安全更新（推荐）", ["apt", "security"]),
                ("Automatic security and regular updates", "开启安全及常规更新", ["apt", "regular"]),
                ("Disable automatic installation", "关闭自动更新", ["apt", "off"]),
                ("Change daily time", "设置更新时间", ["apt", "time"]),
                ("Update logs", "查看更新日志", ["apt", "logs"]),
                ("Restore original policy", "恢复原始配置", ["apt", "restore"])], system_updates.status)
            if cmd == ["apt", "time"]:
                at = ask("Local time HH:MM, Enter to cancel", "本地时间 HH:MM，回车取消")
                if not at:
                    continue
                cmd.append(schedule.clock(at))
            if cmd:
                return cmd
            continue
        if item == "hostname":
            import socket
            name = ask("New hostname, Enter to cancel", "新主机名，回车取消",
                       draw=lambda: print(tr("Current hostname", "当前主机名"), display(socket.gethostname())))
            if name:
                return ["hostname", "--", name]
        elif item == "ipquality":
            return [item]
        else:
            title = ("Root SSH password login", "SSH root 密码登录") if item == "ssh-root" else ("TCP BBR", "TCP BBR")
            cmd = pick(title, [("Check", "检查状态", [item, "status"]),
                               ("Check and enable", "检查并开启", [item, "enable"]),
                               ("Restore original settings", "恢复原设置", [item, "restore"])])
            if cmd:
                return cmd


def menu(p):
    while True:
        choices = {"i": ["init"], "d": ["doctor"], "a": [], "m": [], "n": [], "s": [], "v": []}
        if MANIFEST.exists():
            try:
                active = manager.unit_status("is-active") == "active"
            except (OSError, subprocess.SubprocessError):
                active = False  # Status will report the error. Keep the menu available.
            choices.update({"1": ["status"], "2": ["check"], "3": ["update"], "4": ["recover"],
                            "5": ["idle"], "6": ["off" if active else "on"],
                            "7": ["doctor"], "8": ["logs"], "9": ["upgrade"], "f": ["update", "--force"],
                            "m": ["apps"], "u": ["uninstall"]})
        else:
            choices.update({"1": ["install"], "2": ["doctor"]})
            if manager.command_record().exists():
                choices["u"] = ["uninstall"]
        key = ask("\nSelect", "\n请选择", draw=lambda: draw_menu(choices)).lower()
        if key in ("0", "q", ""):
            return 0
        if key not in choices:
            print(tr("Choose an option from the menu.", "请输入菜单中的选项。"))
            continue
        try:
            if key == "a":
                from .app_menu import open_apps
                open_apps(p)
                continue
            cmd = submenu(key, choices) if key in ("s", "n", "m", "v") else choices[key]
            if not cmd:
                continue
            if cmd == ["apps"]:
                cmd.append(choose(("Select apps to manage. Choose A first for missing apps.",
                                   "选择要管理的客户端，缺少应用请先选 A"), default=read(CONFIG)["apps"]))
            elif cmd in (["check"], ["update"]) and len(managed(read(CONFIG))) == 2:
                cmd.extend(["--app", choose(("Select apps for this action", "本次操作的范围"), default="all")])
            elif cmd == ["idle"]:
                current = str(read(CONFIG)["idle_minutes"])
                cmd.append(str(minutes(ask("Idle minutes (1-1440)", "空闲分钟数（1–1440）", current))))
            code = dispatch(p.parse_args(cmd), wizard=True)
            if code == 0 and (cmd[0] in {"uninstall", "install"} or cmd in (["upgrade"], ["upgrade", "--rollback"])):
                return 0
            if code == 1 and cmd[0] in {"upgrade", "uninstall", "install", "update"}:
                print(tr("Action incomplete.", "未完成操作。"))
        except FAILURES as exc:
            print(tr("Action incomplete. ", "操作未完成。") + display(diagnostic(exc)))
        ask("\nPress Enter to return to the menu", "\n按回车返回菜单")


def main():
    try:
        # Resolve the language before building localized help or clearing the
        # environment. --lang alone should still enter the interactive menu.
        selector = Parser(prog="sysnest", add_help=False)
        selector.add_argument("--lang", choices=("auto", "en", "zh"))
        selected, argv = selector.parse_known_args()
        set_language(selected.lang)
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
                with self_update.menu_session():
                    return menu(p)
            p.print_help()
            return 0
        return dispatch(p.parse_args(argv))
    except Busy as exc:
        print(display(exc), file=sys.stderr)
        return 75
    except (KeyboardInterrupt, EOFError):
        print(tr("\nExited.", "\n已退出。"))
        return 130
    except FAILURES as exc:
        print(tr("Operation failed. ", "操作失败。") + display(diagnostic(exc)), file=sys.stderr)
        return 1
