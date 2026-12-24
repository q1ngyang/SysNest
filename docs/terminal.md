# 终端交互实录

在 Debian 13 隔离环境以测试账号 nestuser 运行。输入内容紧跟在 `>` 后面，留空表示按回车。以下节选省略了重复画面，把临时容器名替换为 lab-old。初始化、系统和网络部分在确认处取消。应用安装、升级和移除使用独立测试账号 nestapp。

更新管理的完整按键流程见[SysNest 与 APT 更新](updates.md)。

## 打开菜单并选择个人方案

```text
  SysNest 2.3.0 | 简体中文
  --------------------------------------------------
  I  系统初始化          S  系统设置
  A  应用与更新          N  BBR 与 IP 质量
  M  桌面应用闲时更新（首次设置）
  D  系统诊断            U  卸载 SysNest
  V  SysNest 更新        0  退出

请选择  [L] Language > I

  1  个人    2  公司    0  取消
  两种场景的默认组件相同，下一步可调整。
请选择场景  [L] Language > 1

  SysNest · 个人初始化计划
  1  选择组件 10/10    2  Vim 是    3  Shell Zsh + Oh My Zsh（candy）
  4  配置对象 nestuser (/home/nestuser)
  5  配置冲突 跳过已有配置
  6  将所选账号的登录 Shell 改成 Zsh 否
  7  将新用户默认 Shell 改成 Zsh 否
  8  仅本次升级系统软件包 否
  9  附加包 无
 10  Vim 新建 .sh 自动插入脚本头 否

  APT 计划 ca-certificates curl wget unzip git htop screen vim zsh
  待写入 .vimrc、.zshrc
  保留已托管的 Oh My Zsh，首次安装从 GitHub 下载并校验固定版本。

输入编号调整，回车确认计划，0 取消  [L] Language > 1
```

## 排除两项，再选回一项

首次进入时 10 项全选。输入 `3 7` 取消 wget 和 screen，输入 `3` 选回 wget，按回车保存。

```text
  组件选择    [x] 已选
   1  [x] ca-certificates
   2  [x] curl
   3  [x] wget
   4  [x] unzip
   5  [x] git
   6  [x] htop
   7  [x] screen
   8  [x] vim
   9  [x] zsh
  10  [x] Oh My Zsh
  Oh My Zsh 依赖 zsh、git 和 ca-certificates。取消依赖会一并取消 Oh My Zsh。
  A  全选    N  全不选    0  放弃修改
输入编号切换（如 2 4），回车保存  [L] Language > 3 7

   3  [ ] wget

   7  [ ] screen

输入编号切换（如 2 4），回车保存  [L] Language > 3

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
  Oh My Zsh 依赖 zsh、git 和 ca-certificates。取消依赖会一并取消 Oh My Zsh。
  A  全选    N  全不选    0  放弃修改
输入编号切换（如 2 4），回车保存  [L] Language >
```

## 切换语言后保留选择

先输入 L 和 1 切换到英文。计划仍为 9/10，APT 清单保留 wget，已去掉 screen。再输入 L 和 2 返回中文。这里用 0 退出向导，真正执行时需在核对计划后输入 APPLY。

```text
  SysNest · 个人初始化计划
  1  选择组件 9/10    2  Vim 是    3  Shell Zsh + Oh My Zsh（candy）
  4  配置对象 nestuser (/home/nestuser)
  5  配置冲突 跳过已有配置
  6  将所选账号的登录 Shell 改成 Zsh 否
  7  将新用户默认 Shell 改成 Zsh 否
  8  仅本次升级系统软件包 否
  9  附加包 无
 10  Vim 新建 .sh 自动插入脚本头 否

  APT 计划 ca-certificates curl wget unzip git htop vim zsh
  待写入 .vimrc、.zshrc
  保留已托管的 Oh My Zsh，首次安装从 GitHub 下载并校验固定版本。

输入编号调整，回车确认计划，0 取消  [L] Language > L
  [1] English (ASCII)    [2] Chinese (UTF-8)    [0] Back
Language > 1

  SysNest | Personal setup plan
  1  Components 9/10    2  Vim yes    3  Shell Zsh + Oh My Zsh (candy)
  4  Configure nestuser (/home/nestuser)
  5  Existing files Keep
  6  Switch selected accounts to Zsh no
  7  Default to Zsh for new users no
  8  Upgrade system packages once no
  9  Extra packages none
 10  Vim header for new .sh files no

  APT plan ca-certificates curl wget unzip git htop vim zsh
  Files to write .vimrc, .zshrc
  Keep managed Oh My Zsh or verify and install a pinned copy from GitHub.

Number to edit, Enter to review, 0 to cancel  [L] Language > L
  [1] English (ASCII)    [2] Chinese (UTF-8)    [0] Back
Language > 2

  SysNest · 个人初始化计划
  1  选择组件 9/10    2  Vim 是    3  Shell Zsh + Oh My Zsh（candy）

输入编号调整，回车确认计划，0 取消  [L] Language > 0

按回车返回菜单  [L] Language >
```

## SSH 与主机名

SSH 的 2 检查并开启，3 恢复原配置。开启后一直有效，直到恢复。以下两次都输入 n。

```text
请选择  [L] Language > S

  系统设置
  1  SSH root 密码登录
  2  修改主机名
  3  系统软件更新（APT）
  0  返回
请选择  [L] Language > 1

  SSH root 密码登录
  1  检查状态
  2  检查并开启
  3  恢复原设置
  0  返回
请选择  [L] Language > 2
允许 root 密码登录直到手动恢复？仅用于可信测试网络，请保留控制台。 [y/N]  [L] Language > n

请选择  [L] Language > S

  系统设置
  1  SSH root 密码登录
  2  修改主机名
  3  系统软件更新（APT）
  0  返回
请选择  [L] Language > 2
当前主机名 lab-old
新主机名，回车取消  [L] Language > lab-01
将主机名从 lab-old 改为 lab-01？ [y/N]  [L] Language > n
```

## BBR 与 IP 质量检测

BBR 记录开启前的算法。IPQuality 在确认后才下载，演示没有发起检测。

```text
请选择  [L] Language > N

  网络工具
  1  TCP BBR
  2  IP 质量检测（xykt）
  0  返回
请选择  [L] Language > 1

  TCP BBR
  1  检查状态
  2  检查并开启
  3  恢复原设置
  0  返回
请选择  [L] Language > 2
为新 TCP 连接开启 BBR 并持久化？ [y/N]  [L] Language > n

请选择  [L] Language > N

  网络工具
  1  TCP BBR
  2  IP 质量检测（xykt）
  0  返回
请选择  [L] Language > 2
  https://github.com/xykt/IPQuality a859d1aceac4
以当前用户运行第三方脚本？将向外部站点发送 IP 信息，跳过自动安装依赖。 [y/N]  [L] Language > n
```

## 开启新建脚本头

初始化计划页输入 10 切换。下方省略未变的行。需要单独更新已有 Vim 配置时，参见[只配置 Vim](vim.md#只配置-vim)。

```text
 10  Vim 新建 .sh 自动插入脚本头 否

输入编号调整，回车确认计划，0 取消  [L] Language > 10

 10  Vim 新建 .sh 自动插入脚本头 是

输入编号调整，回车确认计划，0 取消  [L] Language > 0
```

## 应用与更新

以下为 Debian 13 断网容器的实际按键。安装包和版本清单提前从官方取得，示例版本仅代表本次测试。临时主目录简写为 ~，节选省略了部分下载进度和重复画面。

### 选中应用，首次安装后留在原页

输入 **A → 4**。未安装时提供安装，安装完成后直接显示登录和启动入口。

```text
请选择  [L] Language > A

  应用管理

  [桌面应用]
  1  ChatGPT
  2  Antigravity App
  3  Antigravity IDE

  [终端工具]
  4  Codex CLI
  5  Antigravity CLI
  6  Oh My Zsh

  0  返回
请选择应用  [L] Language > 4
  正在查询版本…

  Codex CLI
  已装版本  未安装    最新版本  0.180.0
  安装来源  OpenAI

  1  安装
  R  刷新版本
  0  返回应用列表
请选择  [L] Language > 1
  官方安装器可能调整当前账号的 PATH。
通过 OpenAI 为当前账号安装 Codex CLI 0.180.0？ [y/N]  [L] Language > y
  https://releases.openai.com/codex/install.sh
Codex CLI 0.180.0 installed successfully.
  安装完成 Codex CLI 0.180.0 ~/.local/bin/codex
  SSH 终端登录 sysnest codex login
  正在查询版本…

  Codex CLI
  已装版本  0.180.0    最新版本  0.180.0
  安装来源  OpenAI
  启动路径  ~/.local/bin/codex
  无需升级

  I  无浏览器登录（SSH）
  S  启动 CLI
  R  刷新版本
  U  卸载，保留配置
  0  返回应用列表
请选择  [L] Language > 0
```

### 检测已有的官方安装

测试先单独运行 OpenAI 的安装脚本，再开启 SysNest。按 **L → 1** 切换到英文，按 **R** 刷新。没有创建额外副本。

```text
  Codex CLI
  已装版本  0.180.0    最新版本  0.180.0
  安装来源  OpenAI
  启动路径  ~/.local/bin/codex
  无需升级

  I  无浏览器登录（SSH）
  S  启动 CLI
  R  刷新版本
  U  卸载，保留配置
  0  返回应用列表
请选择  [L] Language > L
  [1] English (ASCII)    [2] Chinese (UTF-8)    [0] Back
Language > 1

  Codex CLI
  Installed   0.180.0    Latest  0.180.0
  Source      OpenAI
  Launcher    ~/.local/bin/codex
  No newer version

  I  Sign in over SSH
  S  Start CLI
  R  Refresh versions
  U  Uninstall, keep settings
  0  Back to applications
Select  [L] Language > R
  Checking versions...
```

### 从旧版升级

用 0.1.0 测试目录模拟旧版布局，实际调用官方安装脚本升级。旧版启动路径不变，保留官方最新版本渠道。

```text
请选择应用  [L] Language > 4
  正在查询版本…

  Codex CLI
  已装版本  0.1.0    最新版本  0.180.0
  安装来源  OpenAI
  启动路径  ~/.local/bin/codex

  1  可升级，立即升级
  I  无浏览器登录（SSH）
  S  启动 CLI
  R  刷新版本
  U  卸载，保留配置
  0  返回应用列表
请选择  [L] Language > 1
  官方安装器可能调整当前账号的 PATH。
通过 OpenAI 为当前账号安装 Codex CLI 0.180.0？ [y/N]  [L] Language > y
  https://releases.openai.com/codex/install.sh
==> Updating Codex CLI from 0.1.0 to 0.180.0
  安装完成 Codex CLI 0.180.0 ~/.local/bin/codex
  SSH 终端登录 sysnest codex login
  正在查询版本…

  Codex CLI
  已装版本  0.180.0    最新版本  0.180.0
  安装来源  OpenAI
  启动路径  ~/.local/bin/codex
  无需升级

  I  无浏览器登录（SSH）
  S  启动 CLI
  R  刷新版本
  U  卸载，保留配置
  0  返回应用列表
请选择  [L] Language > 0
```

### 从英文页面卸载 Antigravity CLI

在应用页选 **U** 只卸载当前应用。确认时直接按回车可取消，输入 **REMOVE** 才执行。移除后页面切换回可安装状态。

```text
Select  [L] Language > R
  Checking versions...

  Antigravity CLI
  Installed   1.6.3    Latest  1.6.3
  Source      Google
  Launcher    ~/.local/bin/agy
  No newer version

  I  Sign in over SSH
  S  Start CLI
  R  Refresh versions
  U  Uninstall, keep settings
  0  Back to applications
Select  [L] Language > U
  Antigravity CLI
  Installed   1.6.3
  Source      Google
  Path        ~/.local/bin/agy
Uninstall Antigravity CLI (Google)? Keep account data and settings. Type REMOVE to proceed, Enter to cancel.  [L] Language > REMOVE
Uninstalled. Settings kept.
  Checking versions...

  Antigravity CLI
  Installed   Not installed    Latest  1.6.3
  Source      Google

  1  Install
  R  Refresh versions
  0  Back to applications
```

### 取消桌面卸载并再次确认

这次测试使用同名的空白 APT 测试包，版本设为 1.0.0。实际运行了 dpkg 和 APT，未安装真实的图形客户端。SysNest 保留依赖和用户数据，涉及其他软件包时会停止。

```text
请选择应用  [L] Language > 1
  正在查询版本…

  ChatGPT
  已装版本  1.0.0    最新版本  26.1218.51550
  安装来源  APT
  安装路径  /usr/lib/chatgpt/ChatGPT
  管理远程后台请先在 M 中启用 ChatGPT 闲时更新。

  1  可升级，立即升级
  R  刷新版本
  U  卸载，保留配置
  0  返回应用列表
请选择  [L] Language > U
  ChatGPT  chatgpt  1.0.0
为所有用户卸载 chatgpt？保留用户数据和依赖。 输入 REMOVE 继续，回车取消  [L] Language >
已取消或操作未完成。
请选择  [L] Language > U
  ChatGPT  chatgpt  1.0.0
为所有用户卸载 chatgpt？保留用户数据和依赖。 输入 REMOVE 继续，回车取消  [L] Language > REMOVE
已卸载，用户数据已保留。
  正在查询版本…

  ChatGPT
  已装版本  未安装    最新版本  26.1218.51550
  安装来源  APT

  1  安装
  R  刷新版本
  0  返回应用列表
请选择  [L] Language > 0
```

ChatGPT 纳入闲时更新后，**A → 1 → B** 可查看远程后台状态、检查并切换旧后台，或在明确确认后强制更新。桌面闲时任务选 **M**，系统软件选 **S → 3**，SysNest 本身选 **V**。详见[应用和闲时管理](apps.md)。
