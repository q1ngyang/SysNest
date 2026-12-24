# SPDX-License-Identifier: GPL-3.0-only
"""Application-first navigation. Refresh a single page without restarting the main menu."""
import os
from pathlib import Path

from . import catalog, cli, extras, omz, provision
from .common import APPS, CHAT, CONFIG, ask, diagnostic, display, managed, read, tr

ORDER = (*APPS, "ide", "codex", "agy", "omz")


def index():
    print(tr("\n  Applications", "\n  应用管理"))
    for n, app in enumerate(ORDER, 1):
        if n == 1:
            print(tr("\n  [Desktop]", "\n  [桌面应用]"))
        if n == 4:
            print(tr("\n  [Terminal]", "\n  [终端工具]"))
        print(f"  {n}  {catalog.NAMES[app]}")
    print(tr("\n  0  Back", "\n  0  返回"))


def route(app, action, info):
    if app in APPS:
        if action == "update":
            return ["update", "--app", app]
        if action == "install":
            return ["client", app]
        return ["client", app, action]
    if app == "omz":
        return ["omz", action, "--scope", "shared" if info.source == "SysNest" else "user"]
    if app == "ide":
        return ["ide", action]
    return [app, action, "--source", "sysnest" if info.source == "SysNest" else "official"]


def scope_switch(app, info):
    if app == "omz":
        if info.source == "SysNest":
            return ("Current account", "切换到当前账号", "user")
        if provision.OMZ.exists():
            return ("Shared installation", "切换到共享版", "shared")
    if app in ("codex", "agy"):
        if info.source != "SysNest" and os.path.lexists(Path.home() / ".local/share/sysnest/cli" / app):
            return ("Separate SysNest copy", "切换到旧版独立副本", "sysnest")
        if info.source == "SysNest" and catalog.detect(app, "official").version:
            return ("Publisher installation", "切换到官方安装", "official")
    return None


def render(app, info, latest, tracked, error):
    print("\n  " + catalog.NAMES[app])
    actions = {}

    def option(key, en, zh, value):
        print(f"  {key}  " + tr(en, zh))
        actions[key.lower()] = value

    if info is None:
        print(tr("  Cannot read the local installation.", "  无法读取本地安装信息。"), display(error))
    else:
        catalog.describe(app, info, latest=latest or "")
        if not latest:
            print(tr("  Check the network and press R to retry.", "  请检查网络，按 R 重试。"))
        installed = bool(info.version)
        if not info.blocked:
            if app == "omz" and info.source == "SysNest":
                print(tr("  Shared by all accounts", "  共享版，影响所有使用它的账号"))
            elif app == "omz":
                print(tr("  Current account only", "  仅当前账号"))
            if app in APPS and tracked:
                print(tr("  In idle update scope", "  已纳入闲时更新"))
            if installed and app == CHAT and not tracked:
                print(tr("  For the remote backend, enable ChatGPT idle updates in M.",
                         "  管理远程后台请先在 M 中启用 ChatGPT 闲时更新。"))
            update = bool(installed and latest and catalog.newer(app, latest, info.version))
            if installed and latest and not update:
                print(tr("  No newer version", "  无需升级"))
            print()
            if not installed:
                option("1", "Install", "安装", "install")
            elif update:
                option("1", "Update available - update now", "可升级，立即升级", "update")
            if installed and app in ("codex", "agy"):
                option("I", "Sign in over SSH", "无浏览器登录（SSH）", "login")
                option("S", "Start CLI", "启动 CLI", "run")
            if installed and app == CHAT and tracked:
                option("B", "Codex remote backend", "Codex 远程后台", "backend")
            if installed and app == "omz" and info.source == "SysNest":
                if omz.TIMER.exists():
                    option("D", "Turn off daily updates", "关闭每日更新", "off")
                else:
                    option("D", "Turn on daily updates", "开启每日更新", "on")
        switch = scope_switch(app, info)
        if switch:
            option("T", *switch)
    option("R", "Refresh versions", "刷新版本", "refresh")
    if info and info.version and not info.blocked:
        option("U", "Uninstall, keep settings", "卸载，保留配置", "uninstall")
    option("0", "Back to applications", "返回应用列表", "back")
    return actions


def page(app, parser):
    scope = "auto"
    refresh = True
    latest = None
    while True:
        info, error, tracked = None, "", False
        try:
            info = catalog.detect(app, scope)
            if app in APPS and cli.MANIFEST.exists():
                tracked = app in managed(read(CONFIG))
            if refresh:
                print(tr("  Checking versions...", "  正在查询版本…"), flush=True)
                latest = None
                latest = catalog.latest(app, info.source)
        except cli.FAILURES as exc:
            error = diagnostic(exc)
        refresh = False
        actions = {}

        def draw():
            actions.clear()
            actions.update(render(app, info, latest, tracked, error))

        while True:
            key = ask("Select", "请选择", draw=draw).lower()
            if key in ("0", "q", ""):
                return
            if key in actions:
                break
            print(tr("Choose one of the displayed actions.", "请从当前显示的操作中选择。"))
        action = actions[key]
        if action == "refresh":
            refresh = True
            continue
        if key == "t":
            scope, refresh = action, True
            continue
        try:
            if action == "backend":
                cmd = cli.pick(("Codex remote backend", "Codex 远程后台"), [
                    ("Version and runtime status", "版本与运行状态", ["status"]),
                    ("Check and switch outdated backend", "检查并切换旧后台", ["recover"]),
                    ("Force update (may interrupt tasks)", "强制更新（可能中断任务）", ["update", "--force"])])
                if not cmd:
                    continue
            else:
                cmd = route(app, action, info)
                if (app == "ide" and action in ("install", "update") and latest
                        and (latest, extras.ide_arch()) not in extras.IDE_DIGESTS):
                    digest = ask("Verified SHA-256 for this build, Enter to cancel",
                                 "请输入独立核实的该构建 SHA-256，回车取消")
                    if not digest:
                        continue
                    cmd.extend(["--sha256", digest.lower()])
            if tracked and action == "update" and not cli.confirm(
                    (f"Update {catalog.NAMES[app]} through the idle manager?",
                     f"通过闲时管理器更新 {catalog.NAMES[app]}？")):
                continue
            result = cli.dispatch(parser.parse_args(cmd), wizard=True)
            if result:
                print(tr("Cancelled or incomplete.", "已取消或操作未完成。"))
            elif action == "uninstall":
                scope, refresh = "auto", True
            elif action in ("install", "update"):
                refresh = True
        except cli.FAILURES as exc:
            print(tr("Action incomplete. ", "操作未完成。") + display(diagnostic(exc)))


def open_apps(parser):
    while True:
        key = ask("Select an application", "请选择应用", draw=index).lower()
        if key in ("0", "q", ""):
            return
        if key in {str(i) for i in range(1, len(ORDER) + 1)}:
            page(ORDER[int(key) - 1], parser)
        else:
            print(tr("Choose an application from the list.", "请输入应用编号。"))
