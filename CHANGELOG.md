# 更新记录

## 2.3.0 r1 · 2026-12-24

- 恢复 Vim 原有快捷键、替换习惯、折叠、状态栏和中文注释。兼容 Vim 8.2 至 9.2，初始化计划第 10 项可开启新建 Shell 脚本头。
- 应用菜单按桌面应用与终端工具分组，每款应用在同一页显示已装版本、最新版本、来源和可用操作。移除批量安装菜单项，保留 `sysnest client all`。ChatGPT 远程后台移至 **A → 1 → B**。
- **A → 4、5** 分别管理 Codex CLI 和 Antigravity CLI。使用官方脚本安装，识别已有官方安装和 npm 全局 Codex，保留旧版 SysNest 独立副本。
- 六款应用均有安装、检查、更新和卸载入口。可识别用户已有的 IDE 解压目录及 Oh My Zsh 官方 Git 安装，个人和共享版分开操作。
- **V** 和一键安装统一跟随 `master`。同一版本的修复按修订号更新，无需 GitHub Release。默认每天检查，可选签名自动安装，保留失败恢复和回退功能。仅改文档或测试不会触发升级。
- **S → 3** 管理 APT。支持预览、确认升级、自动安全或常规更新、设置时间、日志、关闭和恢复原策略。自身、系统软件、闲时应用与共享 Oh My Zsh 分别控制。
- 五个目标发行版增加自动更新、签名、回退和定时器失败恢复测试。
- 简化 curl 和 wget 安装入口。安装器按需补齐依赖，管道安装后从终端读取菜单和初始化确认。
- 安装器、命令帮助、菜单、向导、状态及错误提示支持中文和 ASCII 英文。新增 `L`、`--lang` 和 `SYSNEST_LANG`。
- 将最小系统管道安装测试扩展到 Debian 12 / 13 和 Ubuntu 22.04 / 24.04 / 26.04。
- 初始化统一为个人、公司两种场景，常用组件默认全选，支持多选、取消和重新选中。
- 菜单按系统、网络、应用和闲时更新分组。UTF-8 终端优先中文，保留 ASCII 切换入口。
- 加入可恢复的 SSH root 密码登录、BBR 检查和切换、主机名修改，以及按需校验并运行 IPQuality。
- 新增 Antigravity IDE 用户级安装和更新、共享 Oh My Zsh 每日更新。两款 APT 应用可单独检查或更新。
- Codex 按进程身份限制重复切换。安装包更新后等待远程重连，重新核验 CLI 版本及模型。

### English

- SysNest checks the master branch directly. Install same-version fixes by revision, optionally require signed automatic updates, or roll back one revision.
- Use A to manage each desktop or terminal app. Codex CLI and Antigravity CLI work without a desktop.
- The installer checks dependencies on minimal Debian and Ubuntu images. Press L for English or Chinese.
- Initialization includes personal and company profiles, Vim and Zsh. System settings include APT updates, hostname and SSH. Network tools cover BBR and IP quality.

## 2.2.0 · 一键安装

- 新增 `install.sh`，自动补齐运行依赖，校验源码并打开中文菜单。无需 Git 或预先发布的安装包。
- 支持单独安装、更新和卸载 `sysnest` 命令。开启闲时更新时沿用同一条命令，安装失败时保留原命令。

## 2.1.0 · 系统初始化

- 新增独立的初始化向导和只读计划预览，可按桌面、公司服务器和公网服务器调整软件与配置。
- 内置面向 Vim 9.2 的配置、基础 Zsh，以及可选的 Oh My Zsh candy 主题。支持单个账号、多个账号和新用户模板。
- 保留已有配置，支持备份后替换。修改登录 Shell 和升级整机均需主动选择。
- 加入 Debian 12、13 和 Ubuntu 22.04、24.04、26.04 容器测试。

## 2.0.1 · SysNest

- 输入 `sysnest` 打开中文菜单，可安装、升级、暂停、恢复或卸载管理器。
- 支持在 Debian 和 Ubuntu 上从官方签名源安装 ChatGPT 和 Antigravity App，可单独选择要管理的应用。
- `sysnest-update.timer` 每分钟检查一次。两款应用分别计时，默认连续空闲 30 分钟后更新。
- 支持手动检查和更新、查看日志，以及在 ChatGPT 升级后检查并切换仍在运行的旧后台。
