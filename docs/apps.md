# 应用管理和闲时更新

在菜单选 **A** 后选择一款应用。页面只查询当前应用。官方版本与已安装版本并排显示，**R** 刷新，**L** 切换语言，**0** 逐级返回。离线时标明查询失败，已有程序的启动和卸载仍可使用。更新时重新核对来源和安装状态。

| 入口 | 程序 | 命令前缀 | 作用范围 |
| --- | --- | --- | --- |
| A → 1 | ChatGPT | `sysnest client chatgpt` | 系统 APT |
| A → 2 | Antigravity App | `sysnest client antigravity` | 系统 APT |
| A → 3 | Antigravity IDE | `sysnest ide` | 当前账号 |
| A → 4 | Codex CLI | `sysnest codex` | 官方安装所在的账号或 npm 前缀 |
| A → 5 | Antigravity CLI | `sysnest agy` | 当前账号 |
| A → 6 | Oh My Zsh | `sysnest omz` | 个人 Git 或共享版 |

在命令前缀后追加 `status`、`check`、`install`、`update` 或 `uninstall`。桌面 `client` 为兼容旧用法，省略动作时执行安装，`sysnest client all` 逐款确认。其余命令省略动作显示本地状态。进入应用页会自动查询最新版本，命令行的 `status` 不联网。

## 无桌面服务器上的 CLI

使用实际工作账号。首次安装前请查看来源和路径。新安装使用官方脚本，按官方行为可能把启动目录加入 PATH。SysNest 下载脚本后校验已审阅版本的 SHA-256。厂商更改脚本后，摘要不匹配会停止。程序包仍由官方安装器检查。SysNest 不接收账号验证码或令牌。

- **Codex CLI** 使用 [OpenAI 官方安装与更新方式](https://developers.openai.com/codex/cli/)。识别 `~/.local/bin/codex` 到 `~/.codex/packages/standalone/current` 的启动链接以及包内元数据。支持原有 `CODEX_HOME` 和 `CODEX_INSTALL_DIR`，请在安装时使用的环境中运行。更新交由官方脚本管理版本选择、辅助程序和自动更新渠道。检测到全局 npm 的 `@openai/codex` 启动链接时，在原前缀使用 npm 更新或卸载，不切换安装渠道。系统前缀需要相应写权限。
- **Antigravity CLI** 使用 [Google 官方安装方式](https://antigravity.google/download/?os=linux)。识别 `~/.local/bin/agy` 及 PATH 中通过 `--dir` 安装的原生程序，更新调用该程序的 `agy update`。保留厂商的后台更新行为。
- **I 登录** 调用 [Codex 设备授权](https://developers.openai.com/codex/auth/#login-on-headless-devices)的 `codex login --device-auth` 或 [Antigravity 登录](https://antigravity.google/docs/cli/reference/)的 `agy login --no-browser`。在可信设备的浏览器完成验证。Codex 账号或工作区须允许设备授权。**S 启动** 使用页面标出的路径。
- 旧版 `~/.local/share/sysnest/cli` 独立副本仍保留原校验及更新方式。可用 `--source official` 或 `--source sysnest` 指定来源。两者同时存在时默认优先官方安装。ChatGPT 自带的 Codex 远程后台在 **A → 1 → B** 管理。
- 命令别名为 `sysnest codex-cli` 和 `sysnest antigravity-cli`。两款 CLI 的安装、更新和卸载可追加 `-y`。退出正在使用的 CLI 及其后台后再更新或卸载。

## IDE 与 Oh My Zsh

**Antigravity IDE**　从 [Google 下载页](https://antigravity.google/download/?os=linux)识别架构和稳定构建。按 SHA-256 核对归档、检查内部程序名和版本。未收录摘要的新构建需要提供独立核实的值，可在菜单输入或追加 `--sha256`。新安装使用 `~/.local/share/sysnest/antigravity-ide/`，通过 `~/.local/bin/antigravity-ide` 启动。

已有的官方解压版按 PATH、启动链接或主目录下的 `Antigravity IDE` 目录识别。自定义位置可运行 `SYSNEST_IDE_DIR="$HOME/tools/Antigravity IDE" sysnest ide status`，执行后续命令时保留该变量。仅修改本人主目录下可核实的安装目录。更新时保留原始路径、外部启动链接和旧构建。系统目录、未知启动器及 AppImage 不自动改写。

**Oh My Zsh**　当前账号使用 [官方安装器](https://github.com/ohmyzsh/ohmyzsh#unattended-install)的 `--unattended --keep-zshrc`。保留已有 .zshrc 和登录 Shell。若原配置未加载 Oh My Zsh，请根据自己的 Shell 配置决定是否启用。默认查找 `~/.oh-my-zsh`，支持 `ZSH`、`ZDOTDIR`。版本使用 Git 提交号前 12 位。个人安装核对官方 origin，使用快进合并。分支不同、已跟踪文件有修改或历史分叉时停止，保留本地工作。

初始化向导的共享版沿用固定归档和独立每日定时器。**T** 切换个人版与共享版，命令行可选 `--scope user` 或 `--scope shared`。**D** 切换共享版每日更新，等同于 `sysnest omz on` 或 `sysnest omz off`，不接管个人 Git 安装。

## 卸载范围

在应用页按 **U**，核对目标后输入 `REMOVE`。直接回车取消。主菜单的 **U** 只用于卸载 SysNest 及其管理服务。各应用的卸载方式如下。

| 对象 | 处理方式 |
| --- | --- |
| 桌面 APT 应用 | 模拟并复核 `apt-get remove`，仅允许移除指定包。不执行 purge 或 autoremove。若已纳入闲时管理，卸载后跳过该应用，原选择保留，再安装后可继续管理 |
| Codex 官方原生版 | 移除启动链接，将 standalone 程序目录移到旁边的备份目录，保留账号、会话和独立后台 |
| npm 版 Codex | 在原安装前缀执行 npm 全局卸载 |
| Antigravity CLI | 仅删除核实的 agy 程序文件，保留配置和账号 |
| 旧版 SysNest 独立 CLI | 只移除通过清单核对的副本及对应启动链接 |
| Antigravity IDE | 移除对应启动链接，备份程序目录，保留用户设置和扩展 |
| Oh My Zsh | 备份程序目录和其中的自定义内容。共享版同时关闭自己的每日更新。保留 .zshrc 和登录 Shell |

保留的程序备份仍占用磁盘，路径会显示在终端。旧 .zshrc 中无条件执行的 `source "$ZSH/oh-my-zsh.sh"` 需要用户自行处理，避免卸载后新终端提示文件不存在。

## 桌面客户端

安装管理器后，日常输入 **`sysnest`**。需要写系统文件时，管理器会通过 sudo 请求管理员权限。请指定实际使用客户端的普通账户，APT 操作影响整台机器。

手动指定单款未受管的 APT 应用时，检查命令也能查询未安装应用的候选版本。更新前须退出该应用及相关后台。下载后再次核对程序状态及升级计划。若要在不打断任务的情况下处理 Codex 旧进程，请先用 **M** 启用 ChatGPT 闲时管理。

## 两款应用如何更新

| | ChatGPT | Antigravity App |
| --- | --- | --- |
| 官方包和启动命令 | `chatgpt` | `antigravity-app` |
| 判定空闲 | 对话、排队任务、持锁对话、终端和历史变更均通过检查。桌面打开时还要求 GNOME 输入空闲 | 所有用户在 `/opt/Antigravity/` 下的程序都已退出，包括随包的 `language_server` |
| M → 3 | 跳过等待时长，仍检查任务是否繁忙 | 跳过等待时长，仍需彻底退出应用及后台 |
| 更新后 | 核实旧后台，必要时交接。只重新打开原先正在运行且可重启的桌面 | 保持关闭，下次手动打开新版 |
| 强制操作 | 仅在独立交互终端确认后可用 | 无。管理器不会向它的进程发信号 |

- 同一个 systemd 定时器约每分钟采样一次，全天生效。等待时长统一设置为 1 至 1440 分钟，两款应用分别计时。重启、采样中断超过 180 秒或观察到活动会重新计时。短于两次采样间隔的活动可能漏检。暂停定时器会同时暂停自动更新和 ChatGPT 自动交接。
- 每款应用使用独立的签名索引、下载缓存和状态记录，约每 6 小时刷新一次。一次检查中顺序执行，单个源出错时记录错误并继续检查另一款，失败项约 30 分钟后重试。菜单 **M → 2** 会立即刷新和模拟，不安装或切换进程。
- 定时器只更新受管、已安装且未被 hold 的软件包。拒绝降级、移除及涉及其他包的升级计划。下载后再次模拟并检查活动。最后一次检查和实际安装之间仍有短暂竞争窗口。其他包管理器、系统定时更新和手动 apt 操作不受 SysNest 的计时约束。
- [Google 的 Linux 下载页](https://antigravity.google/download/?os=linux)中，App、IDE 和 CLI 分别提供。[旧版 1.x 的 antigravity 源已停止更新](https://antigravity.google/releases/)。若两者并存，启动新版请用 **`antigravity-app`**。SysNest 保留旧包和原有数据，不做跨产品迁移。IDE 在 **A → 3** 单独管理。桌面应用的闲时任务不接管 AppImage、解压版 IDE 或终端 CLI。

## 客户端首次安装

安装前请核对 [OpenAI 系统要求](https://learn.chatgpt.com/zh-Hans/docs/linux/linux-app) 和 [Google 系统要求](https://antigravity.google/download/?os=linux)。闲时管理器支持 Debian 或 Ubuntu，要求 APT、systemd 为 PID 1、Python 3.10+、支持 pidfd 的 Linux 内核、CA 证书、sudo 或管理员权限。支持 amd64 / arm64。ChatGPT 桌面预览版官方支持范围含 Debian 13、Ubuntu 24.04 LTS 和 26.04 LTS。使用桌面应用本身需要图形环境。

1. 选择客户端，确认下载。SysNest 自动识别架构，对已有包跳过首次安装。无需复制厂商安装命令或手动添加源。
2. 安装器在临时目录为每款应用生成独立 APT 配置，以内置的厂商公开验证密钥限定 `Signed-By`。从官方签名索引选版本，下载对应的 Debian 包，复核 SHA-256、包名、版本和架构。密钥或签名不符时停止。详情见 [维护说明](../CONTRIBUTING.md)。
3. 依赖由系统已有的 APT 索引解析。模拟成功后列出客户端及所有新增依赖，逐款确认。需要更改、删除已有包或安装计划有变化时停止。失败时先检查依赖和系统源，必要时执行 `sudo apt update` 后再试。第二款取消或失败时保留已安装的第一款。
4. 正式安装由 APT 执行，官方包配置后续更新的源和密钥。若已自行修改源或选择退出厂商源，请先用菜单 **D** 检查。不会自动纠正自定义源。首次安装期间保持终端连接，完成后从应用菜单启动并自行登录。

| 应用 | 必须存在的官方源文件 | 仓库发行版 |
| --- | --- | --- |
| ChatGPT | `/etc/apt/sources.list.d/chatgpt.sources` | `stable` |
| Antigravity App | `/etc/apt/sources.list.d/antigravity-app.list` | `antigravity-app-debian` |

默认缓存位于 `/var/cache/sysnest`。当 `DEV_TEMP_BASE` 位于独立的每用户开发盘目录时，向导会优先建议同一卷上的 `root/cache`。缓存父目录须由 root 控制。已记录的挂载点缺失时停止下载。首次安装的临时目录位于缓存父目录下，流程结束时清理。

## ChatGPT 远程连接与手动交接

APT 更换磁盘上的可执行文件后，正在运行的旧进程可能仍持有写锁，并返回旧的模型列表。管理器降权到选定的普通账户，比较进程映像与包内文件的设备号和 inode。核实 PID、启动时间、Unix 套接字对端等信息后才尝试切换。手动 apt 升级后也会检查。其他账户仍使用 ChatGPT 或 Codex 时推迟自动安装。

- 选 **M → 1** 查看上次检查、等待原因和最近核验的远程 CLI。如已手动安装新版，可选 **A → 1 → B → 2** 离线检查并交接，仍会避开活跃任务。
- **A → 1 → B → 3 有中断风险。** 请先保存工作，确认目标账户的其他对话和终端任务均可中断。在独立的本地或 SSH 终端操作，输入 `UPDATE` 后才继续。执行时仍核实程序、账户和套接字身份。对旧 app-server 先请求正常退出，10 秒后若仍在运行，可再发一次 SIGTERM 中断未完成的工作。程序与磁盘一致时不强制重启。任何模式均不发送 SIGKILL，也不删除对话锁。
- SSH 后台退出后，由[官方客户端重连](https://learn.chatgpt.com/docs/remote-connections)启动新后台。未自动重连时，请从客户端重新连接该主机。管理器将等待重连列为推迟，重连后复核进程启动时间、套接字对端、CLI 版本与模型列表。每次系统启动中，同一软件包指纹下的旧进程组按 PID 和启动时间去重，最多自动尝试三组。[模型列表](https://learn.chatgpt.com/docs/app-server)还受客户端和账号权限影响。不同后台同时写同一对话仍可能互斥。
- SSH 登录环境中 `codex` 应指向包内的 `/usr/lib/chatgpt/resources/codex`。菜单 **D** 仅检查当前 shell，不改写 PATH。桌面重启需要用户 systemd 会话和有效图形环境。无法检查桌面输入时，请先关闭桌面再更新。远程输入框中尚未提交的草稿无法从服务器检测。遇到未知进程、官方托管守护或无法确认的状态时推迟交接，查看 **M → 1** 的状态和 **M → 7** 的日志。

## 升级与卸载

### 升级 SysNest

独立命令和闲时管理器都可以用 **V** 管理[自身更新与回退](updates.md)。**M** 只管理应用的闲时更新，**S → 3** 单独管理 APT。原管理器的快捷键 **9** 仍可用。升级保留账户、受管范围、闲时设置和定时器状态。安装器先比较版本号，再比较修订号。拒绝降级、跨仓库替换和同一修订号下的不同运行内容。

2.2.0 和早期依赖 Release 的开发版需要一次过渡。请重新运行 [README 一键安装命令](../README.md#一行安装并打开菜单)。独立命令会直接更新。若已装闲时管理器，在临时打开的新版菜单选择 **V → 3**。此后 `sysnest upgrade` 直接检查 `master`，无需再次运行安装脚本。旧安装记录视为同版本修订号 0。

也可以使用已核验的新版 `python3 -IB sysnest.pyz upgrade`。未绑定仓库的源码安装可在新版源码目录执行 `python3 -IB . upgrade`。已绑定仓库的部署须使用同一仓库的包。已设置公钥时请提供签名更新或用 `sysnest upgrade --file` 指定带分离签名的本地包。

校验文件能发现传输错误，无法独立证明发布者身份。只从可信来源获取会以管理员权限运行的程序。可用 `sysnest upgrade --file ./sysnest.pyz --sha256 <可信校验值>` 指定从独立渠道取得的散列。

### 卸载

选 **U** 并输入 `REMOVE` 可卸载管理器。先恢复 SysNest 接管的 APT、SSH 和 BBR 设置，移除自身和共享 Oh My Zsh 定时器，再移除本工具的程序、单元、配置、状态和可识别的私有缓存。保留客户端、厂商软件源、依赖和用户数据。系统初始化写入的 Vim、Zsh、Shell 和软件包也会保留。发现清单外文件时保留，发现受管文件被修改时停止覆盖或删除。

<details>
<summary>命令行与部署位置</summary>

```bash
python3 sysnest.pyz client all
python3 sysnest.pyz install --user "$USER" --idle 30 --apps all
sysnest status
sysnest check
sysnest update --app antigravity
sysnest update --app chatgpt
sysnest recover
sysnest idle 45
sysnest apps all
sysnest off
sysnest on
sysnest logs
sysnest doctor
sysnest upgrade --file ./sysnest.pyz
sysnest uninstall
```

`client`、`apps`、`install --apps` 和 `check/update --app` 接受 `chatgpt`、`antigravity`、`all`。安装管理器默认选择当前可管理的客户端，手动检查和更新默认处理全部受管客户端。安装支持 `--codex-home`、`--cache-base`。管理器的安装、升级、调整范围、卸载可指定 `--yes`。客户端首次安装和 `sysnest update --force` 始终要求终端确认。后者仅处理 ChatGPT。

退出码 75 表示推迟或已有任务。受管客户端的手动检查和更新由独立 systemd 服务执行，终端断开也能继续。未受管应用的操作需要保持终端连接。管理器首次安装和客户端首次安装都在当前终端执行。

| 部件 | 路径 |
| --- | --- |
| 单文件管理器 | `/usr/local/bin/sysnest` |
| 系统服务与定时器 | `/etc/systemd/system/sysnest-update.{service,timer}` |
| 手动检查与更新 | `sysnest-update-manual.service`，操作结束后释放 |
| 配置和文件清单 | `/etc/sysnest/` |
| 状态与用户私有记录 | `/var/lib/sysnest/` |

</details>
