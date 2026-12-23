# SysNest

[![Tests](https://github.com/q1ngyang/SysNest/actions/workflows/test.yml/badge.svg)](https://github.com/q1ngyang/SysNest/actions/workflows/test.yml)
[![GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-blue)](LICENSE)

SysNest 是一套个人使用的 Debian / Ubuntu 初始化和维护工具。一个中文菜单就能选择常用软件、给指定账号配置 Vim 和 Zsh，或在桌面上安装和更新 ChatGPT、Antigravity App。

**只初始化服务器，选 I 即可。** 这一步可以独立运行，无需图形环境、AI 客户端或 systemd 定时器。

## 一行安装并打开菜单

在 Debian 12 / 13 或 Ubuntu 22.04 / 24.04 / 26.04 的本机终端或 SSH 会话中，用 root 或有 sudo 权限的普通账号执行。**全新系统直接复制下面一行**，无需预装 Git、curl 或 Python 3。

```sh
sh -c 'set -e; s=; [ "$(id -u)" = 0 ] || s=sudo; $s apt-get update; $s apt-get install -y --no-remove --no-upgrade --no-install-recommends ca-certificates curl python3; code=$(curl -fsSL https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh); exec sh -c "$code"'
```

已经有 curl 和 HTTPS 证书时，可用短命令。缺少 Python 3 时脚本会自动补装。

```sh
code=$(curl -fsSL https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh) && sh -c "$code"
```

进入菜单后，选 **I** 做系统初始化，按 **0** 退出。下次输入 **`sysnest`** 即可重新打开。只想看三种场景的默认计划，可以运行 `sysnest init --dry-run`。

- 完整命令会刷新 APT 索引，安装缺少的 `ca-certificates`、`curl` 和 `python3` 及必要依赖，不执行整机升级。没有 sudo 的最小系统请用 root 登录。
- 命令会下载并执行 [install.sh](install.sh)，需要能访问 `raw.githubusercontent.com` 和 `codeload.github.com`。脚本校验运行文件的 SHA-256 后安装到 `/usr/local/bin/sysnest`，记录保存在 `/etc/sysnest/command.json`。请确认信任仓库后再运行，校验值随脚本一起提供。
- 默认只安装命令。不会改动用户配置、安装客户端或启用定时器。再次执行可更新独立命令。已有闲时更新管理器时会保留当前安装，打开新版菜单后可选 **9** 升级。
- 如需先检查脚本，下载后运行 `sh install.sh`。加 `--no-start` 可只安装不打开菜单。卸载时选 **U** 或运行 `sysnest uninstall`，已完成的初始化设置会保留。

## 从源码运行（可选）

在开发目录里获取源码。运行需要 Python 3.10+，执行系统修改时需要 sudo 或 root 权限。

```bash
git clone https://github.com/q1ngyang/SysNest.git
cd SysNest
python3 -IB .
```

已有源码时只需运行最后一行。也可以[下载源码压缩包](https://github.com/q1ngyang/SysNest/archive/refs/heads/master.zip)，解压后进入包含 `__main__.py` 的目录。程序只使用 Python 标准库。运行 `python3 -IB . install-cli` 可从当前源码安装独立命令，适合已准备好依赖的离线设备。

想先看看会做什么，可以直接运行下面的命令。预览不会调用 sudo、联网、安装软件或写入配置。

```bash
python3 -IB . init --dry-run
```

## I · 系统初始化

先选场景，再按编号修改计划。按回车核对，输入 `APPLY` 才执行。输入 `0` 可退出。APT 仍可能要求你确认依赖和系统变更。

| 场景 | 默认软件 | 编辑器与 Shell |
| --- | --- | --- |
| 1 桌面 | ca-certificates、curl、wget、unzip、git、htop | Vim、Zsh、Oh My Zsh 的 candy 主题 |
| 2 公司服务器 | ca-certificates、curl、wget、unzip、git、htop、screen | Vim，保留现有 Shell |
| 3 公网服务器 | ca-certificates、curl、htop、screen | Vim，保留现有 Shell |

三个场景都不会默认切换登录 Shell、升级整机或安装 NetworkManager。程序不改动 SSH、端口或防火墙。公网服务器方案仅配置工具和使用环境，网络安全策略需要单独管理。

| 菜单 | 可以调整的内容 |
| --- | --- |
| 1、2、3 | 常用包、Vim、Zsh。Zsh 可选关闭、基础版、Oh My Zsh |
| 4 | 选择现有账号和新用户模板。多个名称用空格分隔 |
| 5 | 默认保留已有配置，也可选择先备份再替换 |
| 6、7 | 分别切换所选账号的登录 Shell，以及新用户默认 Shell |
| 8 | 可选执行 `apt-get upgrade`，可能重启服务，也可能更新正在使用的应用 |
| 9 | 按需添加 wget、unzip、git、screen、iftop 或 tcpd。NetworkManager 仅在桌面场景可选，可能影响联网 |

**多用户示例**　公司服务器上想给 alice、bob 和以后新建的用户配置 Vim、基础 Zsh，同时保留 Bash 登录。选 **2**，按 **3** 选择基础 Zsh，按 **4** 输入 `alice bob skel`。保持 **6** 和 **7** 关闭，确认计划后执行。

- 默认选择当前可登录的普通用户，sudo 启动时优先选择原用户。直接用 root 运行时需要手动选择配置对象。`all` 选择符合条件的本地普通账号，`root` 需要明确写出，`skel` 表示 `/etc/skel`，`-` 清空选择。只给新用户写模板时可单独输入 `skel`。
- 配置文件在目标用户身份下写入，跳过符号链接、硬链接和所有者不符的文件。备份保存在原目录，文件名形如 `.vimrc.sysnest-时间戳.bak`。已有其他 Vim 主配置时会避免新增遮盖它的 `.vimrc`。
- [Vim 配置](.vimrc) 使用内置文件类型规则，保留中文编码识别、行号、智能大小写搜索和状态栏。Vim 9.2 启用模糊补全。初始化只安装发行版提供的 Vim，不添加第三方源。
- [基础 Zsh](sysnest/zshrc) 无需外部主题。选择 [Oh My Zsh](sysnest/omz.zsh) 时会从 GitHub 下载固定提交、校验 SHA-256，将共享组件安装到 `/usr/local/share/sysnest/oh-my-zsh/`。各账号独立缓存，禁用自动更新。原有的全局库会保留。
- 选择修改新用户默认 Shell 时会备份并调整 `/etc/adduser.conf` 和 `/etc/default/useradd`。远程连接时保留当前会话，另开终端验证新登录。出现错误会停止后续操作，已完成的安装和备份会保留。

可直接运行 `python3 -IB . init --profile company` 进入相应计划。场景名分别为 `desktop`、`company`、`public`。

## A · 安装客户端与闲时更新

选 **A** 从官方签名源安装客户端。需要自动更新时，选 **1** 安装管理器。之后输入 `sysnest` 就能打开菜单。管理器使用 systemd，默认全天检查，两款应用各自连续空闲 30 分钟后更新。

| 操作 | 菜单 |
| --- | --- |
| 查看状态、检查版本、立即更新 | 1、2、3 |
| 检查 ChatGPT 手动更新后遗留的远程后台 | 4 |
| 修改空闲时长、暂停或恢复定时器 | 5、6 |
| 检查环境、查看日志、升级管理器 | 7、8、9 |
| 选择管理的应用、卸载管理器 | M、U |

不确定后台归属时会推迟交接。卸载管理器会保留客户端和系统初始化的配置。详见[安装条件、远程交接和命令行用法](docs/apps.md)。

## 维护

[构建与测试](CONTRIBUTING.md) · [更新记录](CHANGELOG.md) · [GPL-3.0-only](LICENSE)

SysNest 与 OpenAI、Google 和 Oh My Zsh 项目均无隶属关系。第三方软件由各自的许可证约束。
