# 分开管理 SysNest、APT、桌面应用和 Oh My Zsh

下面是 Debian 13 断网测试中的终端输入和输出。输入跟在 `>` 后，留空表示回车。系统设置操作结束后按回车回主菜单。应用操作后停留在该应用页。节选中省略了重复的菜单、APT 滚动进度及部分日志。

**示例中的 r2 和密钥仅用于本地测试。** 在隔离环境用本地文件模拟 GitHub 的原始文件和源码压缩包，使用临时密钥签名。未推送测试版本。容器中直接执行每日任务，涉及 systemd 调度的部分为模拟。

## 选择哪个开关

| 目的 | 入口 | 命令 |
| --- | --- | --- |
| 每天检查 SysNest，有新版手动安装 | V → 7 切换检查，V → 3 安装 | `sysnest upgrade --auto-check on`、`sysnest upgrade` |
| 只在签名通过时自动安装 SysNest | V → 4 开启，5 关闭 | `sysnest upgrade --auto on --key /path/to/verified-public.pem`、`sysnest upgrade --auto off` |
| 仅安装发行版安全更新 | S → 3 → 3 | `sysnest apt security` |
| 也安装常规更新 | S → 3 → 4 | `sysnest apt regular` |
| 选择 ChatGPT 或 Antigravity App、切换闲时更新 | 已装管理器时 M → 4、M → 6 | `sysnest apps chatgpt`、`sysnest apps antigravity`、`sysnest apps all`、`sysnest on`、`sysnest off` |
| 每天更新共享 Oh My Zsh | A → 6 → D 切换共享版每日更新 | `sysnest omz on`、`sysnest omz off` |

首次选 **M** 会打开安装向导。两个桌面应用共用闲时定时器，可分别加入管理，空闲时长各自计算。Antigravity IDE、Codex CLI、Antigravity CLI 分别在 **A → 3、4、5** 手动管理。初始化向导中的第 8 项仅影响当次初始化。

## 从英文切换到中文，再检查版本

`sysnest --lang en`、`sysnest --lang zh` 可以直接选择语言。默认英文的终端按 **L → 2**。测试预先做了一次 `sysnest upgrade --check`，主菜单显示新版提醒。

```text
$ sysnest --lang en

  SysNest 2.3.0 | English
  --------------------------------------------------
  [!] SysNest update 2.3.0 r2  [V]
  I  Initialize system       S  System settings
  A  Apps and updates        N  BBR and IP quality
  M  Install manager for desktop idle updates
  D  System check            U  Uninstall SysNest
  V  SysNest updates         0  Exit

Select  [L] Language > L
  [1] English (ASCII)    [2] Chinese (UTF-8)    [0] Back
Language > 2

  SysNest 2.3.0 | 简体中文
  --------------------------------------------------
  [!] SysNest 有更新 2.3.0 r2  [V]
  I  系统初始化          S  系统设置
  A  应用与更新          N  BBR 与 IP 质量
  M  桌面应用闲时更新（首次设置）
  D  系统诊断            U  卸载 SysNest
  V  SysNest 更新        0  退出

请选择  [L] Language > V

  SysNest 更新管理
  SysNest 2.3.0 r1    q1ngyang/SysNest @ master
  打开菜单时检查（每天最多一次）
  自动安装已关闭
  上次检查 2026-12-24 05:08   master 2.3.0 r2
  1  检查更新
  2  查看更新日志
  3  立即更新
  4  开启自动更新（仅签名版）
  5  关闭自动安装
  6  回退到上一版本
  7  关闭自动检查
  0  返回
请选择  [L] Language > 1
  已安装 2.3.0 r1    master 2.3.0 r2
  有更新可用。

请选择  [L] Language > 2
  已安装 2.3.0 r1    master 2.3.0 r2
  有更新可用。
2.3.0
[TEST] Signed repository update.
```

一键安装、手动和自动检查都跟随绑定仓库的 `master`，无需 GitHub Release。版本号与修订号分开。上例从 `2.3.0 r1` 更新到 `2.3.0 r2`，不必改成下一个版本号。只修改 README、测试或 CI 时没有运行文件变化，修订号保持不变。

- `sysnest version` 输出三段版本号，便于其他脚本读取。`sysnest upgrade --status` 离线查看修订号、设置和上次成功的检查结果。
- `sysnest upgrade --check` 读取远端 `install.sh` 的固定更新记录，不执行它。`--notes` 还会按界面语言显示 `CHANGELOG.md` 第一节。这两个操作都不安装更新。
- `sysnest upgrade` 再次检查更新，下载分支归档，按运行文件名和内容计算 SHA-256，与检查时看到的摘要比对。校验通过后在本机打包，确认后安装。若检查与下载之间分支内容发生变化，稍后重试。首次从旧版迁移请看[升级步骤](apps.md#升级-sysnest)。

正常运行 systemd 时，一键安装默认启用 `sysnest-self.timer`，每天本地时间 03:15 检查。没有可用的定时器时，在打开菜单时异步检查，按用户缓存结果。缓存只用于展示和限制请求频率。关闭自动检查前，要先关闭自动安装。

```text
请选择  [L] Language > 7
关闭 SysNest 自动检查？ [y/N]  [L] Language > y
  SysNest 2.3.0 r1    q1ngyang/SysNest @ master
  自动检查已关闭
  自动安装已关闭
  上次检查 2026-12-24 05:08   master 2.3.0 r2

请选择  [L] Language > 7
每天检查 master 分支的 SysNest 更新？ [y/N]  [L] Language > y
  SysNest 2.3.0 r1    q1ngyang/SysNest @ master
  每天检查 03:15
  自动安装已关闭
  上次检查 2026-12-24 05:08   master 2.3.0 r2
```

## 信任公钥，开启或暂停自身自动安装

首次开启需要 OpenSSL 和通过独立可信渠道核实的发布公钥。请核对屏幕显示的公钥摘要。回车取消，不会启用自动安装。没有经过核实的公钥时可以继续使用手动更新。

```text
请选择  [L] Language > 4
请输入已核实的更新公钥路径（PEM），回车取消  [L] Language > /setup/public.pem
公钥 SHA-256 9485b0edab79d9a184234e9ccc76389f7a65d9759fbcd3b7e7a51660f385b8b7
信任该公钥并自动安装 q1ngyang/SysNest 的 master 分支签名更新？ [y/N]  [L] Language > y
  SysNest 2.3.0 r1    q1ngyang/SysNest @ master
  每天检查 03:15
  自动安装已开启（仅签名版本）
  上次检查 2026-12-24 05:08   master 2.3.0 r2

请选择  [L] Language > 5
暂停 SysNest 自动安装？ [y/N]  [L] Language > y
  SysNest 2.3.0 r1    q1ngyang/SysNest @ master
  每天检查 03:15
  自动安装已关闭
  手动更新仍需通过签名验证。
```

设置保留的是规范化的 PEM 公钥。再次启用可沿用它，换钥须重新指定 `--key`。暂停自动安装后，手动下载及 `--file` 仍会检查已设置的公钥。手动和自动更新都拒绝降级、跨仓库替换和同一修订号下的不同运行内容。

自动安装验证[维护者签署的更新记录](../CONTRIBUTING.md#仓库更新与签名)，签名覆盖仓库、分支、版本、修订号和运行文件摘要。无有效签名时停止，不会改为下载其他来源。以下节选依次测试缺少签名、损坏签名、分支变化、验证通过和重复执行。

```text
操作失败。仓库更新未签名，保留已安装版本。
操作失败。签名验证失败，保留已安装版本。
操作失败。源码校验失败，仓库可能刚刚更新，请稍后重新检查。

  Installed 2.3.0 r1    master 2.3.0 r2
  Update available.
Installed SysNest 2.3.0 r2

  Installed 2.3.0 r2    master 2.3.0 r2
  Already up to date.
```

## 手动回退，再手动安装

升级保留上一版程序及关联的闲时服务文件。回退需要输入大写 `ROLLBACK`，保留最新用户设置，并暂停自身自动安装，避免下次又装回同一版。回退成功后这份备份随即用完。若旧版不支持管理 APT，先使用 `sysnest apt restore` 恢复原策略。升级或回退成功后请重新打开菜单。

```text
请选择  [L] Language > V

  SysNest 更新管理
  SysNest 2.3.0 r2    q1ngyang/SysNest @ master
  每天检查 03:15
  自动安装已开启（仅签名版本）
  上次检查 2026-12-24 05:08   master 2.3.0 r2
  1  检查更新
  2  查看更新日志
  3  立即更新
  4  开启自动更新（仅签名版）
  5  关闭自动安装
  6  回退到上一版本
  7  关闭自动检查
  0  返回
请选择  [L] Language > 6
回退到上一版 SysNest 并暂停自动安装？ 输入 ROLLBACK 继续，回车取消  [L] Language > ROLLBACK
已回退到 SysNest 2.3.0 r1，自动安装已暂停。

请选择  [L] Language > V

请选择  [L] Language > 3
  已安装 2.3.0 r1    master 2.3.0 r2
  有更新可用。
SysNest 2.3.0 r1 -> 2.3.0 r2
SHA-256  a2e4150e9feb778db608617197bac8b7e9923b28a1fe87ed2798f9b5a79006b7
确认信任本次更新并升级 SysNest？ [y/N]  [L] Language > y
SysNest 更新完成，已保留配置和定时器状态。
```

本地安装包可以用 `sysnest upgrade --file ./sysnest.pyz --sha256 <独立核实的摘要>`。请把已有的同名 `.sha256` 和 `.sig` 文件放在安装包旁边。未绑定仓库的源码安装使用本地文件升级。[旧版本升级步骤](apps.md#升级-sysnest)适用于仍在运行 2.2.0 的机器。

## 系统软件更新

打开 **S → 3** 默认显示当前策略。这里原系统自动安装间隔为 1 天，全新最小系统也可能显示 0。查看状态、预览和阅读日志都不会接管自动更新。

```text
请选择  [L] Language > S

  系统设置
  1  SSH root 密码登录
  2  修改主机名
  3  系统软件更新（APT）
  0  返回
请选择  [L] Language > 3

  系统软件更新
  沿用原 APT 策略。自动安装间隔（天，0 表示关闭） 1
  1  检查可用更新
  2  立即更新系统软件
  3  开启自动安全更新（推荐）
  4  开启安全及常规更新
  5  关闭自动更新
  6  设置更新时间
  7  查看更新日志
  8  恢复原始配置
  0  返回
请选择  [L] Language > 3
使用 unattended-upgrades，缺少时会安装。仅允许系统官方源，部分服务可能重启。
接管期间暂停系统原有的自动安装计划，不自动重启系统。
每天只安装安全更新？ [y/N]  [L] Language > y
  系统更新 仅安全更新   每天 04:30
  定时器运行中
  不自动重启系统，不自动清理软件包。
```

### 选择时间与范围

执行 `sysnest apt time 04:45` 或使用第 6 项。时间按机器本地时区，必须先选择安全或常规更新。切换更新范围时会保留设置的时间。

```text
请选择  [L] Language > 6
本地时间 HH:MM，回车取消  [L] Language > 04:45
每天 04:45 执行 APT 自动更新？ [y/N]  [L] Language > y
  系统更新 仅安全更新   每天 04:45
  定时器运行中
  不自动重启系统，不自动清理软件包。

请选择  [L] Language > 4
使用 unattended-upgrades，缺少时会安装。仅允许系统官方源，部分服务可能重启。
接管期间暂停系统原有的自动安装计划，不自动重启系统。
每天安装安全及常规更新？ [y/N]  [L] Language > y
  系统更新 安全及常规更新   每天 04:45
  定时器运行中
  不自动重启系统，不自动清理软件包。
```

- 自动更新使用 `sysnest-apt.timer` 和发行版的 `unattended-upgrades`。Debian 按发行代号和安全仓库标签匹配，Ubuntu 按相同版本的 security 软件源匹配。常规模式再允许基础仓库及 updates。排除 proposed、backports、第三方来源和单独管理的桌面应用。不会执行发行版升级。
- 定时任务先刷新索引，安装前重新核对生效的 APT 策略。设置不匹配、下载失败时停止。不会自动重启系统或清理旧包，但软件包安装时可能重启服务。
- `sysnest apt check` 刷新索引并模拟，`sysnest apt update` 先预览再确认。手动升级使用当前配置的 APT 源，可能包含第三方包。会跳过单独管理的桌面应用，拒绝移除软件包，确认后重新核对计划。APT 还可能要求再次确认。
- `sysnest apt logs` 查看最近的 unattended-upgrades 日志和 systemd 任务记录。需要重启时请自行安排。

下例在系统更新前预览并取消，省略其余候选包。

```text
请选择  [L] Language > 2
检查已配置的 APT 源（包括第三方源），跳过单独管理的桌面应用。
计划升级 7 个软件包
Inst sudo [1.9.16p2-3+deb13u5] (1.9.16p2-3+deb13u9 Debian-Security:13/stable-security [amd64])
...
执行以上升级计划？部分服务可能重启。 [y/N]  [L] Language > n
```

### 关闭和恢复有什么区别

`sysnest apt off` 暂停 SysNest 和系统原来的 APT 周期安装，仍保留关闭策略。要交还给系统管理，使用 `sysnest apt restore`。如果原系统开启了定期安装，恢复后会重新生效。两者都不会改动 SysNest 自身、客户端或 Oh My Zsh 的开关。

```text
请选择  [L] Language > 5
关闭 APT 自动安装，包括系统原有的定期安装？ [y/N]  [L] Language > y
  已关闭系统软件包自动安装。

请选择  [L] Language > 8
恢复系统原有的 APT 更新策略？ [y/N]  [L] Language > y
已恢复系统原有的 APT 更新策略。
```

接管时使用独立的 `/etc/apt/apt.conf.d/99zz-sysnest` 覆盖周期安装，保留已有配置和软件源。恢复和卸载会检查文件摘要，只移除 SysNest 自己的配置和任务。按需补装的依赖会保留。其他运维脚本、外部定时器和桌面软件中心仍可自行安装软件。可参阅 [APT 配置说明](https://manpages.debian.org/trixie/apt/apt.conf.5.en.html)、[Debian 周期更新](https://wiki.debian.org/PeriodicUpdates)和 [Ubuntu 自动更新说明](https://documentation.ubuntu.com/server/how-to/software/automatic-updates/)。

## English menus

Run `sysnest --lang en`. **V** checks the master branch and installs SysNest updates by revision. No GitHub Release is required. **S → 3** manages system packages. Use **A → 6** for Oh My Zsh. Press **L** at a prompt to switch languages.

```text
Select  [L] Language > V

  SysNest updates
  SysNest 2.3.0 r2    q1ngyang/SysNest @ master
  Daily check 03:15
  Automatic install enabled (signed only)
  Last checked 2026-12-24 05:08   master 2.3.0 r2
  1  Check for updates
  2  View changelog
  3  Update now
  4  Enable signed automatic updates
  5  Disable automatic installation
  6  Roll back one version
  7  Disable automatic checks
  0  Back
Select  [L] Language > 0

Select  [L] Language > S

  System settings
  1  Root SSH password login
  2  Change hostname
  3  System packages (APT)
  0  Back
Select  [L] Language > 3

  System packages
  Original APT policy. Install interval in days (0 = off) 1
  1  Check available upgrades
  2  Upgrade now
  3  Automatic security updates (recommended)
  4  Automatic security and regular updates
  5  Disable automatic installation
  6  Change daily time
  7  Update logs
  8  Restore original policy
  0  Back
Select  [L] Language > 0

Select  [L] Language > A

  Applications

  [Desktop]
  1  ChatGPT
  2  Antigravity App
  3  Antigravity IDE

  [Terminal]
  4  Codex CLI
  5  Antigravity CLI
  6  Oh My Zsh

  0  Back
Select an application  [L] Language > 6
  Checking versions...

  Oh My Zsh
  Installed   85eb471f6088    Latest  85eb471f6088
  Source      SysNest
  Path        /usr/local/share/sysnest/oh-my-zsh/85eb471f60886ff4344dc7ede65b247640ccb287
  Shared by all accounts
  No newer version

  D  Turn on daily updates
  T  Current account
  R  Refresh versions
  U  Uninstall, keep settings
  0  Back to applications
Select  [L] Language > T
  Checking versions...

  Oh My Zsh
  Installed   Not installed    Latest  85eb471f6088
  Source      Git
  Current account only

  1  Install
  T  Shared installation
  R  Refresh versions
  0  Back to applications
Select  [L] Language > T
```

## 任务和失败恢复

- 自身及 APT 的状态文件在 `/var/lib/sysnest-updates/`，上一版程序的恢复记录在 `/etc/sysnest/previous.json`。不要手动覆盖受管文件。
- 自动安装需要 systemd。两项每日任务分别运行，错过时间可以补跑。当其他维护任务占用锁、APT 忙，或菜单正在使用而需要自动替换程序时，相应任务可返回 75，15 分钟后重试。
- 升级会校验安装记录和程序摘要。写入失败、版本自检失败或启用定时器失败时尝试恢复原文件。APT 策略恢复只影响后续任务，已完成的系统软件包升级会保留。
- 可用 `journalctl -u sysnest-self.service -n 30` 和 `journalctl -u sysnest-apt.service -n 30` 查看自动任务结果。

```text
请选择  [L] Language > U
将移除 SysNest 更新任务并恢复原 APT 策略。
卸载将恢复 SysNest 更改的 SSH 和 BBR 设置，并移除 Oh My Zsh 定时器。
卸载独立命令？保留初始化设置。 输入 REMOVE 继续，回车取消  [L] Language > REMOVE
已恢复系统原有的 APT 更新策略。
已卸载独立命令，已完成的初始化设置保留。
```
