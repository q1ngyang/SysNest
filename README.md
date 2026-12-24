# SysNest

[![Tests](https://github.com/q1ngyang/SysNest/actions/workflows/test.yml/badge.svg)](https://github.com/q1ngyang/SysNest/actions/workflows/test.yml)
[![GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-blue)](LICENSE)

SysNest 是面向 Debian 和 Ubuntu 的中英文终端工具。你可以通过 SSH 初始化服务器、为多个账号配置 Vim 和 Zsh、管理应用和系统更新。没有桌面的节点也能单独安装 **Codex CLI** 和 **Antigravity CLI**。

[一键安装](#一行安装并打开菜单) · [常用操作](#常用操作) · [旧版升级](#从旧版升级) · [终端实录](docs/terminal.md) · [更新记录](CHANGELOG.md) · [English](#english-quick-start)

## 一行安装并打开菜单

在 Debian 12 / 13 或 Ubuntu 22.04 / 24.04 / 26.04（amd64、arm64）的本机终端或 SSH 会话中运行。使用 root 或有 sudo 权限的普通账号。已有 curl、Bash 和可信 CA 证书时，复制这一行即可，**无需预装 Git 或 Python**。

```bash
curl -fsSL https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh | bash
```

安装器会按需补齐 Python 和 CA 证书，校验源码后打开菜单。**安装完成不会自动执行初始化**。首次使用可以直接按 **0** 退出，以后输入 `sysnest` 重新打开。没有 curl 时可用 [wget 或 APT](#没有-curl-或证书)。

### 从旧版升级

**从 2.2.0 或依赖 GitHub Release 的早期开发版升级**，请先重新运行上面的一键命令。独立命令会直接更新。已安装桌面应用闲时管理器的机器，请在新菜单选择 **V → 3** 完成升级，原有账号、配置和定时器状态会保留。

以后直接运行 `sysnest upgrade`，或在 **V → 1** 检查、**V → 3** 安装。更新跟随 `master` 分支，无需等待 Release。用 `sysnest upgrade --status` 查看本机版本和修订号。

> **2.3.0 r1** 的仓库更新记录未签名。未设置公钥时可手动确认安装。已固定公钥的设备仍要求有效签名，详见[签名验证与回退](docs/updates.md)。

### English quick start

Run the [one-line installer](#一行安装并打开菜单) as root or a user with sudo access. Press **L → 1** for ASCII English, or run `sysnest --lang en` after installation. Preview initialization with `sysnest --lang en init --dry-run`. Choose **A → 4** for Codex CLI or **A → 5** for Antigravity CLI on a headless server.

Upgrading from 2.2.0? Run the installer once more. If desktop idle updates are configured, choose **V → 3** in the new menu. After that, use `sysnest upgrade` to update from `master`. Automatic installation requires a trusted signature.

### 没有 curl 或证书

已有 wget 和可信 CA 证书时可以使用系统的 sh。

```sh
wget -O- https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh | sh
```

两种下载器都没有，或缺少 HTTPS 证书时，先用系统 APT 源补齐首次下载所需的工具。以下命令供 root 使用。普通用户在两处 `apt-get` 前各加 `sudo`。没有 sudo 的最小系统请登录 root。

```sh
apt-get update && apt-get install -y --no-install-recommends ca-certificates curl && curl -fsSL https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh | bash
```

也可以从可信设备复制 [install.sh](install.sh)，检查后运行 `sh install.sh`。安装器仍需联网下载源码。它会检查系统、架构、权限、APT、Python 3.10+ 及标准库和 CA 证书。首次安装不会升级系统软件、切换 Shell、写入用户配置或安装其他应用。

## 常用操作

| 我想做什么 | 菜单入口 | 命令或说明 |
| --- | --- | --- |
| 预览系统初始化计划 | **I** | `sysnest init --dry-run` 只预览。向导中输入 `APPLY` 才执行 |
| 配置 Vim、Zsh 和新用户模板 | **I → 个人或公司** | [Vim 快捷键、兼容性和可选脚本头](docs/vim.md) |
| 管理应用、查看已安装版本与最新版本 | **A** | 在[对应应用页](docs/apps.md)安装、升级或卸载 |
| 在无桌面服务器上安装 CLI | **A → 4 / 5** | `sysnest codex install` 或 `sysnest agy install` |
| 管理 SSH、主机名或 APT | **S → 1 / 2 / 3** | `sysnest ssh-root status`、`sysnest hostname`、`sysnest apt status` |
| 查看 BBR 或检查 IP 质量 | **N → 1 / 2** | `sysnest bbr status`、`sysnest ipquality` |
| 设置桌面应用闲时更新 | **M** | 首次进入时选择账号、应用和空闲时长 |
| 检查系统环境 | **D** | `sysnest doctor` |
| 更新或回退 SysNest | **V → 3 / 6** | `sysnest upgrade`、`sysnest upgrade --rollback` |
| 卸载 SysNest | 主菜单 **U** | `sysnest uninstall`，保留已安装的应用和个人配置 |

在提示处按 **L** 切换语言。应用页的 **U** 仅卸载所选应用。管理 SysNest、APT 和应用的定时任务，请看[自动更新开关](#四类自动更新分别控制)。

## 界面语言

每个 SysNest 交互提示都保留 ASCII 的 **[L] Language**。输入 `L` 后选 `1` 切换为纯 ASCII 英文，选 `2` 切换为简体中文，选 `0` 返回。切换保留当前选择，只对本次会话生效。SSH 出现方框或乱码时可直接按 `L`、回车、`1`、回车。

```sh
sysnest --lang en
sysnest --lang zh
SYSNEST_LANG=zh sysnest init --dry-run
sysnest --lang auto
```

- 命令行 `--lang` 优先于 `SYSNEST_LANG`，二者接受 `auto`、`en`、`zh`。默认 `auto` 依次取 `LC_ALL`、`LC_MESSAGES`、`LANG` 中首个非空值，检查所选 locale 和实际字符集。UTF-8 终端优先中文，支持有终端标识的 `C.UTF-8` 和非中文 UTF-8 环境。
- `C`、`POSIX`、非 UTF-8、locale 无效、缺少 locale 工具、Linux 虚拟控制台、dumb 终端或无法判定时使用英文。没有 `TERM` 时仅在有效的中文 UTF-8 环境选中文。SSH 无法可靠判断客户端字体是否包含汉字，出现方框可按 **L → 1**。语言检测不安装字体，也不会更改系统 locale。APT、sudo 和原始系统日志可能使用自己的语言。
- 要指定安装器语言，把变量放在管道右侧。也可使用 `bash install.sh --lang zh`。

```bash
curl -fsSL https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh | SYSNEST_LANG=en bash
```

## 校验、更新与卸载

- 请先确认信任仓库。安装器从 `raw.githubusercontent.com` 获取，运行文件从 `codeload.github.com` 下载。安装器限制压缩包大小、只提取指定文件，并在写入前比对运行文件的 SHA-256。摘要随脚本分发，不能独立证明发布者身份。
- 独立命令位于 `/usr/local/bin/sysnest`，安装记录为 `/etc/sysnest/command.json`。重复运行可更新独立命令。已有闲时更新管理器时会保留它，在新版菜单选 **V → 3** 升级，保留配置和定时器状态。
- 下载或校验失败时保留原命令。安装或升级期间写入、版本检查失败会尝试回滚。检查网络和错误提示后可重新获取安装器。APT 已安装的依赖会保留。
- 选 **U** 或运行 `sysnest uninstall`，按提示输入 `REMOVE`。卸载时恢复 SysNest 接管的 APT、SSH 与 BBR 设置，移除自身、系统软件、闲时更新和 Oh My Zsh 的定时器。已完成的初始化设置、主机名、客户端和用户数据会保留。检测到其他改动时停止，避免覆盖。

### 四类自动更新分别控制

| 入口 | 独立管理的范围 | 初始状态 | 开启与暂停 |
| --- | --- | --- | --- |
| **V** | SysNest 自身 | 每天检查，手动安装 | 4 开启签名版自动安装，5 暂停，7 切换检查 |
| **S → 3** | APT 系统软件 | 沿用系统原策略 | 3 仅安全，4 安全及常规，5 关闭，8 恢复原配置 |
| **M** | ChatGPT 和 Antigravity App | 未安装闲时管理器时关闭 | 4 选择应用，6 切换闲时定时器 |
| **A → 6** | 共享 Oh My Zsh | 关闭 | 共享版页面按 **D** 切换 |

自动安装需要 systemd 作为 PID 1。未运行 systemd 时可手动更新，SysNest 在打开菜单时检查版本。详见[中英文按键示例、校验和恢复](docs/updates.md)。English users can open **V** for SysNest updates or **S → 3** for system packages. Only **M** controls idle app updates.

### V · SysNest 自身更新

| 菜单 | 命令 | 行为 |
| --- | --- | --- |
| **V** | `sysnest upgrade --status` | 离线查看本机修订号、自动更新设置和上次检查结果 |
| **V → 1** | `sysnest upgrade --check` | 读取 `master` 上 `install.sh` 的更新记录，不执行远端脚本 |
| **V → 2** | `sysnest upgrade --notes` | 查看最新的中英文更新说明 |
| **V → 3** | `sysnest upgrade` | 重新检查、下载并校验源码，确认后安装 |
| **V → 6** | `sysnest upgrade --rollback` | 回退一个修订，暂停自身自动安装，保留用户配置 |

有 systemd 时默认每天本地时间 03:15 检查一次，自动安装默认关闭。`sysnest version` 输出三段版本号。同一版本的修复按修订号更新，例如 `2.3.0 r1` 到 `2.3.0 r2`。只改文档或测试不会触发升级。若检查和下载之间运行文件发生变化，SHA-256 校验会失败并保留当前版本，稍后重试即可。

- 未设置公钥时，可以手动确认安装未签名的仓库更新。`sysnest upgrade --auto on --key /path/to/verified-public.pem` 仅允许自动安装签名匹配的修订。首次启用前须通过独立可信渠道核验维护者的 PEM 公钥。仓库未内置公钥。已设置公钥的机器在手动更新时也会验证签名。
- `sysnest upgrade --auto off` 暂停自动安装，仍保留检查和已设公钥。`sysnest upgrade --auto-check off` 关闭检查，换成 `on` 恢复。自动安装依赖检查，需先暂停安装才能关闭检查。

### 无终端与自动化

管道安装从 `/dev/tty` 读取菜单输入。无控制终端时默认在安装前退出，使用 `--no-start` 可仅安装命令。普通管道的退出码通常来自最后一个命令，下载失败或空响应可能被掩盖。自动化建议先完整下载并检查非空，再执行。以下写法适用于 root 或已具备非交互 sudo 权限的账号。

```sh
(
  set -eu
  file=$(mktemp)
  trap 'rm -f -- "$file"' EXIT
  curl -fsSL https://raw.githubusercontent.com/q1ngyang/SysNest/master/install.sh -o "$file"
  test -s "$file"
  bash "$file" --no-start
)
```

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

**1 个人** 和 **2 公司** 目前使用相同的默认清单。常用组件默认全选，已有配置默认跳过。登录 Shell、整机升级、NetworkManager、新用户模板、SSH、BBR 和自动更新都需要单独选择。

进入计划后按 **1** 调整组件。输入 `3 7` 取消 wget 和 screen，再输入 `3` 选回 wget。用 **A** 全选、**N** 清空、回车保存、**0** 放弃本轮修改。选择 Oh My Zsh 会选中 ca-certificates、git、zsh，取消任意依赖会取消 Oh My Zsh。

```text
  组件选择    [x] 已选
   1  [x] ca-certificates
   2  [x] curl
   3  [x] wget
   4  [x] unzip
   5  [x] git
   6  [x] htop
   7  [ ] screen
   8  [x] vim
   9  [x] zsh
  10  [x] Oh My Zsh
```

| 菜单 | 可以调整的内容 |
| --- | --- |
| 1、2、3 | 选择组件，或直接切换 Vim、Zsh。Zsh 可选关闭、基础版、Oh My Zsh |
| 4 | 选择现有账号和新用户模板。多个名称用空格分隔 |
| 5 | 默认保留已有配置，也可选择先备份再替换 |
| 6、7 | 分别切换所选账号的登录 Shell，以及新用户默认 Shell |
| 8 | 本次初始化执行一次 `apt-get upgrade`，不会开启自动更新。升级可能重启服务或更新正在使用的应用 |
| 9 | 按需添加 wget、unzip、git、screen、iftop 或 tcpd。两个场景都可另选 network-manager，可能影响联网 |
| 10 | 新建空白 `.sh` 时自动插入脚本头。默认关闭，选择 Vim 后可切换。命令行可用 `sysnest init --shell-header` 预选 |

**多用户示例**　公司服务器上想给 alice、bob 和以后新建的用户配置 Vim、基础 Zsh，同时保留 Bash 登录。选 **2**，按 **3** 选择基础 Zsh，按 **4** 输入 `alice bob skel`。保持 **6** 和 **7** 关闭，确认计划后执行。

- 默认选择当前可登录的普通用户，sudo 启动时优先选择原用户。直接用 root 运行时需要手动选择配置对象。`all` 选择符合条件的本地普通账号，`root` 需要明确写出，`skel` 表示 `/etc/skel`，`-` 清空选择。只给新用户写模板时可单独输入 `skel`。
- 配置文件在目标用户身份下写入，跳过符号链接、硬链接和所有者不符的文件。备份保存在原目录，文件名形如 `.vimrc.sysnest-时间戳.bak`。已有其他 Vim 主配置时会避免新增遮盖它的 `.vimrc`。
- [Vim 配置](.vimrc) 恢复 F9 粘贴、忽略大小写搜索、手动折叠和带时间的状态栏。注意 `:s/a/b/` 会替换本行全部匹配，加 `g` 只替换首个。Vim 9.2 启用模糊补全与命令行弹出菜单。初始化只安装发行版提供的 Vim。参见[三版功能对照、脚本头和已有配置处理](docs/vim.md)。
- [基础 Zsh](sysnest/zshrc) 无需外部主题。选择 [Oh My Zsh](sysnest/omz.zsh) 时会从 GitHub 下载固定提交、校验 SHA-256，将共享组件安装到 `/usr/local/share/sysnest/oh-my-zsh/`。各账号独立缓存。共享目录由 SysNest 统一更新，已有的用户自装版本和 .zshrc 默认保留。
- 选择修改新用户默认 Shell 时会备份并调整 `/etc/adduser.conf` 和 `/etc/default/useradd`。远程连接时保留当前会话，另开终端验证新登录。出现错误会停止后续操作，已完成的安装和备份会保留。

可直接运行 `python3 -IB . init --profile company` 进入相应计划。场景名为 `personal`、`company`。

## S · 系统设置

| 入口 | 命令 | 用途 |
| --- | --- | --- |
| S → 1 | `sysnest ssh-root status`、`enable`、`restore` | 检查、允许 root 密码登录、恢复开启前的 SSH 配置 |
| S → 2 | `sysnest hostname`、`sysnest hostname lab-01` | 查看或修改主机名，同时维护 /etc/hostname 和 /etc/hosts |
| S → 3 | `sysnest apt status`、`check`、`update`、`logs` | 查看策略、刷新索引并预览、确认升级、查看日志 |

**APT 自动更新** 默认不接管系统策略。可选 `sysnest apt security`（推荐）或 `sysnest apt regular`（含常规更新），按需安装 `unattended-upgrades`。默认本地时间 04:30，执行 `sysnest apt time 04:45` 可调整。仅使用当前发行版对应的官方更新来源，排除单独维护的桌面应用。服务可能重启，系统不会自动重启或自动清理软件包。

`sysnest apt off` 关闭定期自动安装，包括系统原来的 APT 定期安装。`sysnest apt restore` 移除 SysNest 的覆盖，原先启用的系统更新可以重新生效。手动升级会检查已配置的 APT 源，可能包含第三方软件，确认前请核对清单。

**SSH 测试仅适用于可信、受限的网络。** 开启后会持续生效，直到手动恢复。请保留控制台，另开终端试登录，完成后执行 `sysnest ssh-root restore`。需要已运行的 OpenSSH 服务和已有可用密码的 root 账号。SysNest 不设置密码、不解锁账号、不允许空密码。

开启时在主配置末尾加入 [Match User root](https://man.openbsd.org/sshd_config#Match) 限定的规则，先用 `sshd -t` 和 `sshd -T -C` 核对本机来源的有效策略，再重载服务。来源地址、AllowUsers、PAM 和防火墙仍可能限制登录。重载失败会回写原文件。SSH 与 BBR 的恢复记录位于 `/var/lib/sysnest-settings/`。发现后续手工改动时拒绝覆盖。

主机名最多 64 个字符，按 DNS 标签校验。保留 hosts 内的其他地址、别名和注释。容器不允许写入或改名时会尝试回滚，LXC 宿主机也可能在下次启动时重设名称。

## N · 网络工具

- **N → 1** 或 `sysnest bbr status` 查看可用算法和当前默认值。`sysnest bbr enable` 检查 [Linux 内核的 TCP 拥塞控制支持](https://docs.kernel.org/networking/ip-sysctl.html)，必要时仅在确认非容器的系统尝试加载 tcp_bbr。启用后写入 `/etc/sysctl.d/99-sysnest-bbr.conf`，影响新连接。保留现有队列规则，参见 [BBR 官方说明](https://github.com/google/bbr/blob/master/Documentation/bbr-quick-start.md)。容器需要宿主机提供 BBR 和相应写权限。不会替换内核或改动宿主机模块。
- `sysnest bbr restore` 恢复第一次开启前记录的算法，移除自己的配置。原本已启用 BBR 或没有恢复记录时保持原样。
- **N → 2** 或 `sysnest ipquality` 先显示第三方来源。确认后才从 [xykt/IPQuality](https://github.com/xykt/IPQuality) 下载固定提交的 ip.sh，按 SHA-256 校验。缺少工具时另行确认是否用 APT 补装。脚本以当前用户运行，会向外部服务发送 IP 信息。执行结束清理临时目录。SysNest 不捆绑第三方脚本。

## A · 应用与更新

先选择应用。页面自动查询已装版本、最新版本和安装来源，查看版本无需 sudo。未安装时按 **1** 安装，有新版时按 **1** 升级。已是最新版时隐藏该操作。**R** 重新查询，**U** 卸载当前应用，**0** 返回应用列表。操作结束仍停留在当前应用页。[查看中英文交互实录](docs/terminal.md#应用与更新)。

| 入口 | 应用 | 安装来源与附加操作 |
| --- | --- | --- |
| A → 1 | ChatGPT | 官方 APT 包。纳入闲时更新后按 **B** 管理远程 Codex 后台 |
| A → 2 | Antigravity App | 官方 APT 包，保留旧版 antigravity |
| A → 3 | Antigravity IDE | Google 官方 Linux 压缩包，支持识别账号已有的解压版 |
| A → 4 | Codex CLI | OpenAI 官方脚本，识别已有原生安装和 npm 全局安装 |
| A → 5 | Antigravity CLI | Google 官方脚本，调用原有 `agy update` 更新 |
| A → 6 | Oh My Zsh | 官方个人 Git 安装或初始化的共享版。按 **T** 切换对象，按 **D** 切换共享版每日更新 |

**卸载范围**　应用页的 **U** 只处理当前选中的程序，输入 `REMOVE` 才执行。主菜单的 **U** 用于卸载 SysNest。桌面 APT 包的变更会影响系统所有账号。已有配置、会话和其他应用保留。部分安装会移到页面提示的备份目录，详见[安装来源和卸载行为](docs/apps.md)。

### 在无桌面的服务器上使用 CLI

用实际工作账号登录 SSH，按 **A → 4** 或 **A → 5**。安装后按 **I** 通过另一台设备的浏览器授权，按 **S** 启动。两款工具的原生安装无需桌面、npm 或闲时管理器。

| 操作 | Codex CLI | Antigravity CLI |
| --- | --- | --- |
| 查看版本和来源 | `sysnest codex status` | `sysnest agy status` |
| 联网检查更新 | `sysnest codex check` | `sysnest agy check` |
| 安装 | `sysnest codex install` | `sysnest agy install` |
| 登录 | `sysnest codex login` | `sysnest agy login` |
| 启动 | `sysnest codex run` | `sysnest agy run` |
| 更新 | `sysnest codex update` | `sysnest agy update` |
| 卸载 | `sysnest codex uninstall` | `sysnest agy uninstall` |

已用官方脚本安装时直接进入对应应用页，无需重新安装。官方版和旧版 SysNest 独立副本共存时，按 **T** 选择操作对象。请先核对显示的路径。无法确定来源的同名命令会保留。

### 桌面应用和 Oh My Zsh

```sh
sysnest client chatgpt check
sysnest client chatgpt install
sysnest client antigravity update
sysnest ide check
sysnest omz status
sysnest omz update --scope user
sysnest omz on
```

`sysnest client all` 仍能逐项安装两个桌面 APT 客户端。共享 Oh My Zsh 的每日更新由 systemd 执行，个人 Git 安装保留官方更新机制。参见[每款应用的操作说明](docs/apps.md)。

## M · 闲时更新

首次选择 **M** 安装管理器。再次进入可查看状态、检查更新、立即更新、选择受管应用、调整空闲时长、暂停定时器或查看日志。纳入管理的 ChatGPT 和 Antigravity App 默认分别连续空闲 30 分钟后更新。主菜单 **D** 诊断，**V** 更新 SysNest，**U** 卸载。

如果包已更新但远程 Codex 仍在旧版本，运行 `sysnest recover`。旧后台在安全退出后等待官方客户端重连。用 `sysnest status` 查看磁盘版本和上次核验的远程 CLI。无法识别进程或有活跃任务时推迟，保留对话锁。详见[安装条件、远程交接和命令行用法](docs/apps.md)。

## 维护

修改运行文件后，执行 `python3 -IB tools/refresh_installer.py`，将更新后的 `install.sh` 和源码一起提交到 `master`。修订号自动递增，无需打标签或创建 GitHub Release。需要提供自动安装时，在同一步[签署更新记录](CONTRIBUTING.md#仓库更新与签名)。

[构建与测试](CONTRIBUTING.md) · [更新记录](CHANGELOG.md) · [GPL-3.0-only](LICENSE)

SysNest 与 OpenAI、Google 和 Oh My Zsh 项目均无隶属关系。第三方软件由各自的许可证约束。
