# 开发与发布

需要 Python 3.10+。测试只用标准库，普通用户即可执行。请从仓库根目录运行。

```bash
python3 -B -m unittest discover -s tests -v
python3 -IB . --help
```

修改版本号、程序、许可证或内置模板后，先检查差异，再执行 `python3 -IB tools/refresh_installer.py`，将更新的 `install.sh` 与源码一起提交。安装脚本从 `master` 的源码压缩包读取运行文件，逐项计算摘要，测试会检查摘要和打包文件清单。只改文档不需要刷新摘要。

测试使用临时目录，尊重 `TMPDIR`。打包时把输出放在仓库外。以下示例中的目录可以换成自己的开发盘。

```bash
out="$(mktemp -d "${TMPDIR:?请先设置用于构建的临时目录}/sysnest.XXXXXXXX")"
python3 -B tools/build.py "$out" --source
(cd "$out" && sha256sum -c sysnest.pyz.sha256 && python3 -IB sysnest.pyz --version)
```

脚本中的 `--repository OWNER/REPO` 可选。仅给准备正式发布到该仓库的包指定它。未绑定仓库的包通过本地文件升级。模块清单见 `sysnest/bundle.py`，添加模块后请同步维护打包清单。

## 初始化模块

- `sysnest/bootstrap.py` 生成场景、选择账号并展示计划。`sysnest/provision.py` 在获得确认和权限后重新验证选项，再执行 APT、文件写入与 Shell 调整。
- 仓库根目录的 `.vimrc` 以及 `sysnest/zshrc`、`sysnest/omz.zsh` 是源码和单文件包共用的模板。修改后在无管理器的场景测试 `python3 -IB . init --dry-run`。
- Oh My Zsh 的提交和压缩包 SHA-256 固定在 `sysnest/provision.py`。更新时对照[官方仓库](https://github.com/ohmyzsh/ohmyzsh)审查变更、核实归档内容和摘要，再验证 candy 主题、git 插件以及 [zstyle 更新策略](https://github.com/ohmyzsh/ohmyzsh/wiki/Settings)。如果上游归档摘要改变，先核实来源。
- GitHub Actions 在一次性 Debian 和 Ubuntu 容器中检验不同主组的用户、骨架继承和默认 Shell。工作流中的账户创建步骤仅用于空白容器。普通单元测试不会创建系统账号。

## 发布到 GitHub

1. 确认分支已通过测试，并检查 `git ls-files` 和 `git diff --check`。排除所有个人状态、对话、机器配置和凭据。
2. 修改 `sysnest/__init__.py` 中的三段版本号并更新变更记录。每次发布新内容都要提高版本号。提交后检查 Tests 工作流。
3. 给通过测试的提交打标签，例如 `v2.1.0`，将标签推到仓库。在 Actions 里选择 Draft release from a version tag，手动运行并选择该标签，或从仓库运行 `gh workflow run draft.yml --ref v2.1.0`。工作流需要先存在于默认分支。
4. 检查草稿、发行说明、GPL-3.0-only 许可证和与发行包对应的完整源码，再由维护者发布正式版。保留固定的 `sysnest.pyz`、`sysnest.pyz.sha256` 资产名。推送分支或标签都不会自动发布正式版。

## 客户端首次安装的公开密钥

`sysnest/common.py` 中的 `PUBLIC_KEYS` 只含厂商公开 APT 密钥环的 Base64 数据。它们用于临时源，安装后通过官方软件包提供的 `Signed-By` 密钥环验证更新。不要把密钥加入全局受信任列表。

| 来自官方 Debian 包 | 文件 | SHA-256 |
| --- | --- | --- |
| chatgpt 26.1209.32027 | `/usr/share/keyrings/chatgpt-archive-keyring.gpg` | `23e2cfbdef6afe95505f9e95a2cb63585da7ffe9b06a51ec08a32407c847d596` |
| antigravity-app 2.43.0 | `/etc/apt/keyrings/antigravity-repo-key.gpg` | `a22e1a7885381e4005b61884a5205892c39d15f5c262555e38b4fe5402ca8895` |

轮换时通过[官方 OpenAI 下载页](https://learn.chatgpt.com/zh-Hans/docs/linux/linux-app)或[官方 Google 下载页](https://antigravity.google/download/?os=linux)独立核验来源及公钥变更。同步检查 amd64 与 arm64、签名索引、软件包校验值和包内配置，再更新常量、测试、本文档及版本号。不要为了恢复下载而关闭 APT 身份验证。变更 zipapp 模块清单时需提供升级路径。

## 实机验收建议

先在快照可回滚的独立测试机运行，保持终端可用。CI 覆盖文件事务、菜单、版本校验、APT 计划和进程保护逻辑，CI 不安装真实客户端或连接真实账户。

- 用普通用户安装，确认 `systemctl list-timers sysnest-update.timer`。开启对话后确认 ChatGPT 自动任务推迟。
- 使用 `sysnest check`，确认每项计划分别只含 chatgpt 或 antigravity-app。空闲期后确认已安装版本和 `sysnest status`。
- 在新旧版本不同的测试机验证安装、SSH 重连、模型列表和原对话续接。桌面测试覆盖运行中与主动关闭两种状态。
- 暂停定时器、修改空闲分钟数后升级管理器，确认两项设置保留。验证取消强制切换不会影响正在处理的任务。
- 卸载管理器后确认两款客户端、用户历史和其他服务仍在。提交问题时请删除用户名、主机名、绝对路径、线程 ID 及任何账号信息。
- 在干净设备分别测试只装一款、同时安装两款和取消第二款。检查安装计划中只有新包，取消后无临时源残留。
- 保持 ChatGPT 有任务并关闭 Antigravity App，检查两款应用单独计时。下载期间重启 Antigravity，确认安装推迟。断开一个软件源，确认另一款仍有检查结果。
