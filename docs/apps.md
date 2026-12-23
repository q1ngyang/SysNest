# 客户端与闲时更新

在[仓库根目录](../README.md)运行 `python3 -IB .` 打开菜单。仅做系统初始化时，选 **I** 即可。

| 目标 | 操作 |
| --- | --- |
| 两款都没装，想直接设置闲时自动更新 | 选 **1**，选一款或两款客户端，按提示确认下载和安装，再确认管理器设置 |
| 已装好需要的客户端 | 选 **1**，确认管理范围、用户名、空闲时长和缓存目录 |
| 只安装客户端，暂时不启用定时器 | 选 **A**，可单独使用，无需先安装管理器 |
| 已有一款，想再装另一款 | 选 **A** 安装另一款，安装后按提示纳入管理。如果管理器尚未安装，再选 **1** |

安装管理器后，日常只需输入 **`sysnest`**。需要写系统文件时，管理器会通过 sudo 请求管理员权限。请指定实际使用客户端的普通账户，APT 操作影响整台机器。

```text
  SysNest  ·  系统初始化与闲时更新
  ──────────────────────────────────────────────
  I  系统初始化（桌面 / 公司服务器 / 公网服务器）
  1  查看详细状态              2  检查应用新版
  3  立即更新应用              4  仅切换 ChatGPT 旧后台
  5  修改空闲时长              6  暂停 / 启用定时器
  7  检查系统环境              8  查看日志
  9  升级管理器本身            F  强制更新 ChatGPT 并交接
  A  安装客户端                M  选择管理的客户端
  U  卸载管理器                0  退出
```

## 两款应用如何更新

| | ChatGPT | Antigravity App |
| --- | --- | --- |
| 官方包和启动命令 | `chatgpt` | `antigravity-app` |
| 判定空闲 | 对话、排队任务、持锁对话、终端和历史变更均通过检查。桌面打开时还要求 GNOME 输入空闲 | 所有用户在 `/opt/Antigravity/` 下的程序都已退出，包括随包的 `language_server` |
| 菜单 3 | 跳过等待时长，仍检查任务是否繁忙 | 跳过等待时长，仍需彻底退出应用及后台 |
| 更新后 | 核实旧后台，必要时交接。只重新打开原先正在运行且可重启的桌面 | 保持关闭，下次手动打开新版 |
| 强制操作 | 仅在独立交互终端确认后可用 | 无。管理器不会向它的进程发信号 |

- 同一个 systemd 定时器约每分钟采样一次，全天生效。等待时长统一设置为 1 至 1440 分钟，两款应用分别计时。重启、采样中断超过 180 秒或观察到活动会重新计时。短于两次采样间隔的活动可能漏检。暂停定时器会同时暂停自动更新和 ChatGPT 自动交接。
- 每款应用使用独立的签名索引、下载缓存和状态记录，约每 6 小时刷新一次。一次检查中顺序执行，单个源出错时记录错误并继续检查另一款，失败项约 30 分钟后重试。菜单 **2** 会立即刷新和模拟，不安装或切换进程。
- 定时器只更新受管、已安装且未被 hold 的软件包。拒绝降级、移除及涉及其他包的升级计划。下载后再次模拟并检查活动。最后一次检查和实际安装之间仍有短暂竞争窗口。其他包管理器、系统定时更新和手动 apt 操作不受 SysNest 的计时约束。
- [Google 的 Linux 下载页](https://antigravity.google/download/?os=linux)中，App、IDE 和 CLI 分别提供。[旧版 1.x 的 antigravity 源已停止更新](https://antigravity.google/releases/)。若两者并存，启动新版请用 **`antigravity-app`**。SysNest 保留旧包和原有数据，不做跨产品迁移。独立 IDE、CLI、AppImage、tar 包和单独安装的 Codex CLI 均不由本工具更新。

## 客户端首次安装

安装前请核对 [OpenAI 系统要求](https://learn.chatgpt.com/zh-Hans/docs/linux/linux-app) 和 [Google 系统要求](https://antigravity.google/download/?os=linux)。管理器支持 Debian 或 Ubuntu，要求 APT、systemd 为 PID 1、Python 3.10+、支持 pidfd 的 Linux 内核、CA 证书、sudo 或管理员权限。支持 amd64 / arm64。ChatGPT 桌面预览版官方支持范围含 Debian 13、Ubuntu 24.04 LTS 和 26.04 LTS。使用桌面应用本身需要图形环境。

1. 选择客户端，确认下载。SysNest 自动识别架构，对已有包跳过首次安装。无需复制厂商安装命令或手动添加源。
2. 安装器在临时目录为每款应用生成独立 APT 配置，以内置的厂商公开验证密钥限定 `Signed-By`。从官方签名索引选版本，下载对应的 Debian 包，复核 SHA-256、包名、版本和架构。密钥或签名不符时停止。详情见 [维护说明](../CONTRIBUTING.md)。
3. 依赖由系统已有的 APT 索引解析。模拟成功后列出客户端及所有新增依赖，逐款确认。需要更改、删除已有包或安装计划有变化时停止。失败时先检查依赖和系统源，必要时执行 `sudo apt update` 后再试。第二款取消或失败时保留已安装的第一款。
4. 正式安装由 APT 执行，官方包配置后续更新的源和密钥。若已自行修改源或选择退出厂商源，请先用菜单 **7** 检查。不会自动纠正自定义源。首次安装期间保持终端连接，完成后从应用菜单启动并自行登录。

| 应用 | 必须存在的官方源文件 | 仓库发行版 |
| --- | --- | --- |
| ChatGPT | `/etc/apt/sources.list.d/chatgpt.sources` | `stable` |
| Antigravity App | `/etc/apt/sources.list.d/antigravity-app.list` | `antigravity-app-debian` |

默认缓存位于 `/var/cache/sysnest`。当 `DEV_TEMP_BASE` 位于独立的每用户开发盘目录时，向导会优先建议同一卷上的 `root/cache`。缓存父目录须由 root 控制。已记录的挂载点缺失时停止下载。首次安装的临时目录位于缓存父目录下，流程结束时清理。

## ChatGPT 远程连接与手动交接

APT 更换磁盘上的可执行文件后，正在运行的旧进程可能仍持有写锁，并返回旧的模型列表。管理器降权到选定的普通账户，比较进程映像与包内文件的设备号和 inode。核实 PID、启动时间、Unix 套接字对端等信息后才尝试切换。手动 apt 升级后也会检查。其他账户仍使用 ChatGPT 或 Codex 时推迟自动安装。

- 选 **1** 查看上次检查、等待原因和最近核验的远程 CLI。如已手动安装新版，可选 **4** 离线检查并交接，仍会避开活跃任务。
- **F 有中断风险。** 请先保存工作，确认目标账户的其他对话和终端任务均可中断。在独立的本地或 SSH 终端操作，输入 `UPDATE` 后才继续。执行时仍核实程序、账户和套接字身份。对旧 app-server 先请求正常退出，10 秒后若仍在运行，可再发一次 SIGTERM 中断未完成的工作。程序与磁盘一致时不强制重启。任何模式均不发送 SIGKILL，也不删除对话锁。
- SSH 后台退出后，由[官方客户端重连](https://learn.chatgpt.com/docs/remote-connections)启动新后台。未自动重连时，请从客户端重新连接该主机。下一轮核验后刷新记录。[模型列表](https://learn.chatgpt.com/docs/app-server)还受客户端和账号权限影响。不同后台同时写同一对话仍可能互斥。
- SSH 登录环境中 `codex` 应指向包内的 `/usr/lib/chatgpt/resources/codex`。菜单 **7** 仅检查当前 shell，不改写 PATH。桌面重启需要用户 systemd 会话和有效图形环境。无法检查桌面输入时，请先关闭桌面再更新。远程输入框中尚未提交的草稿无法从服务器检测。遇到未知进程、官方托管守护或无法确认的状态时推迟交接，查看菜单 **1** 和 **8**。

## 升级与卸载

### 升级 SysNest

从源码运行的管理器可在新版源码目录执行 `python3 -IB . upgrade`。使用发行文件时，先校验新版发行文件，再运行新版 `python3 sysnest.pyz` 并选择 **9**。也可在已安装的本地版中选 **9** 并提供新文件路径。绑定仓库的正式发行包支持从该仓库的最新正式版升级。升级管理器由用户发起，保留目标账户、管理范围、空闲配置和定时器状态。拒绝降级和同版本的不同内容。

校验文件能发现传输错误，无法独立证明发布者身份。只从可信来源获取会以管理员权限运行的程序。可用 `sysnest upgrade --file ./sysnest.pyz --sha256 <可信校验值>` 指定从独立渠道取得的散列。

### 卸载

选 **U** 并输入 `REMOVE` 可卸载管理器。只移除本工具的程序、单元、配置、状态和可识别的私有缓存。保留客户端、厂商软件源、依赖和用户数据。系统初始化写入的 Vim、Zsh、Shell 和软件包也会保留。发现清单外文件时保留，发现受管文件被修改时停止覆盖或删除。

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

退出码 75 表示推迟或已有任务。手动检查和更新由独立 systemd 服务执行，终端断开也能继续。管理器首次安装和客户端首次安装都在当前终端执行。

| 部件 | 路径 |
| --- | --- |
| 单文件管理器 | `/usr/local/bin/sysnest` |
| 系统服务与定时器 | `/etc/systemd/system/sysnest-update.{service,timer}` |
| 手动检查与更新 | `sysnest-update-manual.service`，操作结束后释放 |
| 配置和文件清单 | `/etc/sysnest/` |
| 状态与用户私有记录 | `/var/lib/sysnest/` |

</details>
