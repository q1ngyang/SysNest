# 开发与仓库更新

需要 Python 3.10+。Python 部分只用标准库。普通用户即可运行单元测试，APT 策略测试会读取 apt-config，签名测试需要 OpenSSL。请从仓库根目录运行。

```bash
python3 -B -m unittest discover -s tests -v
python3 -IB . --help
```

日常维护直接更新 `master`。修改运行文件后在测试前执行 `python3 -IB tools/refresh_installer.py`，连同 `install.sh` 一起提交。无需生成发行包、打标签或创建 Release。[下面列出了签名和合并前的核对步骤](#仓库更新与签名)。

测试使用临时目录，尊重 `TMPDIR`。打包时把输出放在仓库外。以下示例中的目录可以换成自己的开发盘。

```bash
out="$(mktemp -d "${TMPDIR:?请先设置用于构建的临时目录}/sysnest.XXXXXXXX")"
python3 -B tools/build.py "$out" --source
(cd "$out" && sha256sum -c sysnest.pyz.sha256 && python3 -IB sysnest.pyz --version)
```

脚本中的 `--repository OWNER/REPO` 可选。指定它会让安装包跟随该仓库的 `master`，构建时会核对本地源码与 `install.sh` 里的记录。未绑定仓库的包通过本地文件升级。模块清单见 `sysnest/bundle.py`，添加模块后请同步维护打包清单。

## 安装和语言测试

- `tests/installer_pty.py` 由 Tests 工作流在五种一次性容器中运行。它从 README 读取 curl、wget 和 APT 引导命令，使用当前提交的源码包替代远端下载，验证伪终端输入、语言切换、取消向导、重复安装、损坏包拒绝、仓库同版升级、逐字节回退和卸载。仅在容器内创建测试账号。
- `sysnest/common.py` 负责语言选择及交互提示，`install.sh` 在 Python 可用前独立判断语言。变更检测条件时检查两处是否一致。英文提示使用 ASCII，运行时记录保留原始状态码，在显示时翻译。
- 安装脚本的最后一组命令是执行入口。修改时保留管道截断保护，并用 `sh -n install.sh`、`bash -n install.sh` 和 `shellcheck install.sh` 检查。

## 初始化模块

- `sysnest/bootstrap.py` 生成场景、选择账号并展示计划。`sysnest/provision.py` 在获得确认和权限后重新验证选项，再执行 APT、文件写入与 Shell 调整。
- 仓库根目录的 `.vimrc` 以及 `sysnest/zshrc`、`sysnest/omz.zsh` 是源码和单文件包共用的模板。修改后在无管理器的场景测试 `python3 -IB . init --dry-run`。
- 用完整 Vim 8.2 和 9.2 分别运行 `tests/test_bootstrap.py`。检查 F9、同行替换、中文编码、Makefile、补全、脚本头开关、重复加载和已存在的空文件。已有配置默认跳过，选择备份后再替换时应保留原始字节。
- Oh My Zsh 的提交和压缩包 SHA-256 固定在 `sysnest/provision.py`。更新时对照[官方仓库](https://github.com/ohmyzsh/ohmyzsh)审查变更、核实归档内容和摘要，再验证 candy 主题、git 插件以及 [zstyle 更新策略](https://github.com/ohmyzsh/ohmyzsh/wiki/Settings)。如果上游归档摘要改变，先核实来源。
- GitHub Actions 在一次性 Debian 和 Ubuntu 容器中检验不同主组的用户、骨架继承和默认 Shell。工作流中的账户创建步骤仅用于空白容器。普通单元测试不会创建系统账号。

## 系统操作与按需下载

- `tests/test_system.py` 把 SSH、内核参数和主机名写入重定向到测试目录。真实服务的重载、权限失败和还原只能在隔离的测试实例中验证。避免更改宿主机的网络参数。
- `tests/test_extras.py` 用本地归档和模拟下载检查路径、权限、摘要失败、激活和回滚。维护 `sysnest/extras.py` 中的摘要时，核对 IPQuality 的完整提交及文件、两种架构的官方 IDE 下载链接、归档摘要和 product.json 的 ideVersion。不要把安装包或第三方脚本加入仓库。
- `tests/test_app_menu.py` 验证六个应用页、语言切换、离线刷新、来源识别、卸载边界及其他应用的定时任务。菜单使用 `sysnest/catalog.py` 读取官方版本，不将页面数据作为任何提权安装的可信输入。
- `sysnest/native.py` 保存已审阅的官方脚本地址与 SHA-256。更新时核对 [OpenAI](https://developers.openai.com/codex/cli/)、[Google](https://antigravity.google/download/?os=linux) 和 [Oh My Zsh](https://github.com/ohmyzsh/ohmyzsh#unattended-install) 的官方指引，检查新版脚本的下载校验、工作目录、更新渠道和路径修改，重新测试官方先装、SysNest 后识别的流程。
- `tests/test_cli_tools.py` 在独立 HOME 中验证两款 CLI 的发布清单、下载校验、同名命令、升级失败保护和登录参数。变更上游包布局时，在无桌面测试容器用普通账号核对两种架构的发布清单、原生包的 `--version` 和 `login --help`。只验证登录帮助，无需测试账号授权。
- Oh My Zsh 首次安装保留固定归档校验。可选定时更新用受限的 Git HTTPS 传输、对象检查和精确提交校验。仅交换共享目录，保留旧目录，用户自己的配置和插件不随共享版本改写。
- `tests/test_guard.py` 使用模拟后台、时钟、锁和套接字。覆盖旧进程重现、重连版本不一致、进程身份变化及活跃任务保护。

## 更新任务与签名验证

- `tests/test_updates.py` 用临时文件、模拟 GitHub 响应和模拟 systemd 操作验证四类开关、定时器回滚、错误签名、应用排除、APT 生效配置和忙时推迟。测试密钥只在临时目录中存活。`tests/test_manager.py` 用真实 zipapp 验证升级、回退和配置保留。
- 在一次性 Debian / Ubuntu 测试系统分别启用两档范围，用 `apt-config dump` 核对来源、黑名单和自动重启选项。用 `unattended-upgrade --debug --dry-run` 检查计划。对比启用与恢复前后的应用定时器及发行版配置。无 systemd 的测试镜像可以验证服务文件和手动调用任务，实际调度须在以 systemd 为 PID 1 的测试实例中验收。
- `sysnest-self.timer` 和 `sysnest-apt.timer` 每天本地时间运行。若服务返回 75，systemd 会在 15 分钟后重试。服务类型使用 `exec`，避免部分发行版拒绝带有 `RestartForceExitStatus` 的 oneshot 服务。

## 仓库更新与签名

一键命令、菜单 **V** 和每日任务使用同一个分支。检查只读取 `master/install.sh` 中由工具生成的一行 JSON，查看更新日志时另取 `CHANGELOG.md` 第一节。升级时下载 [GitHub 分支源码归档](https://docs.github.com/en/repositories/working-with-files/using-files/downloading-source-code-archives)，校验运行文件的名称和内容，在本机生成相同布局的 zipapp。客户端不执行远端安装脚本来升级。

1. 从最新的 `master` 开始，检查改动，按需维护 `CHANGELOG.md`。小修复可沿用 `sysnest/__init__.py` 里的三段版本号。
2. 修改程序、版本号、许可证或模板后，执行下面两条命令中的一条。只有内容变化才递增修订号，重复运行不会空增。仅修改文档、测试、CI 或安装引导逻辑无需更新修订号。
3. 运行测试，检查 `git diff --check` 和拟提交的文件。将运行文件和刷新后的 `install.sh` 放在同一提交。合并并行修改时，基于最新分支上的更新记录重新生成，避免同一修订号对应不同内容。
4. 更新进入 `master` 后，用户即可通过 `sysnest upgrade --check` 检查。若 GitHub 缓存还未同步，客户端会拒绝摘要不符的归档。稍后重新检查即可。回撤某次变更时保留最新修订记录，将修正后的源码作为下一次更新提交。

只提供手动更新时运行

```bash
python3 -IB tools/refresh_installer.py
```

同时提供签名自动更新时运行

```bash
python3 -IB tools/refresh_installer.py --signing-key "$PRIVATE_KEY_FILE"
```

签名绑定仓库、分支、版本、修订号和运行文件 SHA-256，存入 `install.sh` 的更新记录。默认仓库为 `q1ngyang/SysNest`。在其他仓库签名时用 `--repository OWNER/REPO` 指定来源，并同步维护安装器与 README 的仓库地址。源码变化后不提供签名密钥会清除旧签名，用户已固定公钥的安装不会接受未签名的修订。

私钥在仓库外单独保管。通过独立可信渠道分发 PEM 公钥，可用 `openssl pkey -pubin -in "$PUBLIC_KEY_FILE" -pubout | sha256sum` 核对规范化公钥摘要。不要提交私钥、测试密钥或个人路径。客户端不会自动接受仓库提供的新公钥。

### 可选的离线包

`tools/build.py --signing-key "$PRIVATE_KEY_FILE"` 对生成的 `sysnest.pyz` 文件签名，供 `sysnest upgrade --file` 使用。将分离签名 `sysnest.pyz.sig` 和摘要 `sysnest.pyz.sha256` 放在文件旁。这项操作独立于仓库更新签名。已有的草稿工作流只接受手动选择的版本标签，日常推送不会运行该流程。老版本迁移见[跨版本升级步骤](docs/apps.md#升级-sysnest)。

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
