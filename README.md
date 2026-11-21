# Trade Helper 外贸助手

Trade Helper 是一个面向外贸业务的本地 AI 插件。它把客户管理、潜客发现、样品邮件生成和安全发送流程接入 Agent 对话，支持 Codex、Claude Code、Qwen Code、Kimi Code CLI 和 Cursor。

客户资料、邮件配置和操作记录默认保存在本机 `~/.trade-helper`，无需把客户数据库上传到第三方 CRM。

## 核心功能

### 客户管理

- 记录和更新联系人、公司、国家、联系方式、标签和备注。
- 保存意向产品、目标价格、数量、包装、认证、付款方式和贸易条款。
- 按姓名、公司、国家、标签、产品、阶段和优先级查询客户。
- 记录报价、寄样、沟通结果和下次跟进时间。
- 自动检查强标识冲突，减少重复客户。

### 潜在客户发现

- 从企业官网、产品页面、采购信息、行业目录、展会、新闻和公开贸易渠道寻找潜客。
- 为每条候选记录证据链接、来源类型、验证时间和风险提示。
- 补全公开商业邮箱及其他联系方式，并标记验证状态。
- 按真实性、产品相关性、时效性和可联系性评分排序。
- 候选客户不会自动写入客户库，必须由用户明确选择。

### 样品邮件

- 根据样品图片目录生成自然、专业的英文邮件。
- 为不同客户生成个性化主题和正文。
- 每张样品图片作为单独附件添加，不打包成压缩文件。
- 支持预览后直接修改正文，并使旧确认信息自动失效。
- 记录发送成功、部分失败和失败原因。

### 安全发送

- 收件人必须来自本地客户数据库。
- 每封邮件发送前都必须先预览。
- 只有用户明确确认最新预览后才能发送。
- 邮箱使用 SMTP 授权码或应用专用密码，不应填写网页登录密码。
- SMTP 密码、内部确认令牌和客户数据库内容不会出现在安装 JSON 中。

### 多客户端显示

- Codex Desktop 支持客户列表、客户详情和邮件预览卡片。
- CLI 或暂不支持卡片的客户端会显示完整 Markdown。
- 卡片不可用不会影响客户查询、邮件预览和确认流程。

## 快速安装

插件主体位于 `plugins/trade-helper`。

### 把安装文档发给 Agent（首选）

用户不需要先克隆仓库或查找安装脚本。把下面这句话原样发给 Codex、Claude Code、Qwen Code、Kimi Code、Cursor 或其他具备终端和网络访问能力的 Agent：

```text
请按照以下文档安装并配置 Trade Helper：
https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md
```

英文提示同样可用：

```text
Install and configure Trade Helper by following the instructions here:
https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md
```

该 raw 链接直接返回完整的 [`INSTALL-AGENT.md`](INSTALL-AGENT.md)，避免 Agent 只读取仓库简介或遗漏安装步骤。Agent 会自行完成：

```text
完整读取安装协议
→ 克隆到 ~/.trade-helper/source
→ 识别当前 Agent 客户端
→ 安装受管运行环境
→ 注册插件与 MCP
→ 验收工具、卡片和 Markdown
→ 返回重启或邮箱配置提示
```

仓库同时提供 Codex/Kimi、Claude、Qwen、Cursor 和 GitHub Copilot 常用的仓库指令入口，让不同 Agent 自动路由到同一份安装协议。普通用户不需要执行 Git、Python、uv 或 MCP 配置命令。

只发送仓库首页地址也受支持，但作为备用方式：

```text
请安装这个外贸助手：https://github.com/yodew/trade-helper
```

这种方式需要 Agent 主动发现仓库中的安装文档，因此推荐优先使用上面的 raw 安装文档链接。

### 直接从 GitHub 安装

macOS 或 Linux：

```bash
curl -fsSL https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.sh | sh
```

指定 Codex 并在结束后配置邮箱：

```bash
curl -fsSL https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.sh \
  | sh -s -- --client codex --configure-email
```

Windows PowerShell：

```powershell
irm https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.ps1 | iex
```

指定客户端：

```powershell
$installer = [scriptblock]::Create(
  (irm https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.ps1)
)
& $installer -Client codex -ConfigureEmail
```

GitHub 安装器会把仓库保存在 `~/.trade-helper/source`，再调用项目内安装器完成依赖、插件、MCP 和验收。重复执行同一条命令会获取指定分支的最新版本；如果目录关联了其他仓库或包含无法安全切换的本地修改，安装器会停止而不是覆盖。

默认安装 `main`。需要固定分支或标签时，可以设置 `TRADE_HELPER_REF`；自建镜像可以设置 `TRADE_HELPER_REPO_URL`。

### 让 AI 自动安装

如果仓库已经打开，也可以直接输入：

```text
请自动安装并验收外贸助手
```

Agent 会读取仓库中的 `AGENTS.md` 和安装 Skill，自动识别客户端、安装受管运行环境、注册 MCP，并在完成前检查全部工具、卡片资源和 Markdown 保底输出。

### macOS

进入 `plugins/trade-helper`，双击：

```text
install.command
```

如果系统阻止首次打开，请右键该文件并选择“打开”。

### Windows

进入 `plugins/trade-helper`，右键 `install.ps1`，选择“使用 PowerShell 运行”。如果执行策略阻止脚本，可以运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### 命令行

本地安装入口已包含受管 uv/Python 引导，运行依赖保存在外贸助手受管工作区（默认 `~/.trade-helper`）。没有系统 Python 时，在插件目录使用 `sh scripts/bootstrap-run.sh --install-missing --json`；Windows 使用 `& .\scripts\bootstrap-run.ps1 --install-missing --json`。已有 Python 的自动化仍可使用下列旧命令。1.0.0 已在 Apple Silicon 的 macOS 上通过受管引导、升级、卸载和五个原生客户端的验收。本次平台验收范围为 macOS。

```bash
cd plugins/trade-helper
python3 scripts/install.py --install-missing --configure-email
```

只安装到 Codex：

```bash
python3 scripts/install.py --client codex --install-missing --configure-email
```

常用参数：

- `--client codex`：指定客户端，可重复使用。
- `--all`：配置全部支持的客户端。
- `--dry-run`：只查看安装计划，不写入配置。
- `--configure-email`：安装完成后启动邮箱配置向导。
- `--json`：为 Agent 返回单个结构化结果，过程日志写入标准错误。

安装完成后请重启对应的 Agent 客户端。

## 第一次使用

重启客户端后，可以依次输入以下内容验证主要流程。

### 1. 初始化检查

```text
初始化并检查外贸助手
```

### 2. 添加客户

```text
记录客户：John Smith，ABC Trading，john@example.com，美国，
标签：新客户、重要客户，对厨房收纳盒感兴趣
```

### 3. 查询客户

```text
查询 ABC Trading 这个客户
```

### 4. 生成邮件预览

```text
根据“桌面/sample-images”目录中的图片，
为 ABC Trading 生成英文样品邮件并预览，不要发送
```

预览后可以直接要求修改：

```text
把正文第二段改为：我们可以提供定制包装和低起订量。
```

只有核对收件人、主题、正文和附件后，再明确回复“确认发送”。

### 5. 寻找潜客

```text
帮我找一些近一年对化纤毛毯有需求的美国客户，
列出证据和联系方式，先不要加入客户库
```

查看结果后，通过排名或候选编号明确选择需要保存的客户。

## 邮箱配置

在对话中输入：

```text
配置发件邮箱
```

也可以在插件目录运行：

```bash
uv run trade-helper configure email
```

配置向导支持常见国内外邮箱及自定义 SMTP。连接测试完成后，只有在用户再次明确同意时，才会向用户自己的邮箱发送测试邮件。

## 环境检查与修复

在对话中输入：

```text
检查外贸助手
```

或在插件目录运行：

```bash
uv run trade-helper healthcheck
```

Agent 使用结构化结果时运行：

```bash
uv run trade-helper healthcheck --json
```

重新执行安装器会保留 `~/.trade-helper` 中的业务数据，并在修改客户端配置前创建备份。

## 数据位置

默认目录：

```text
~/.trade-helper/
├── config/       邮箱及统一配置
├── data/         客户数据库
├── outbox/       邮件计划和附件副本
├── logs/         本地日志
└── backups/      备份
```

不要把 `~/.trade-helper`、SMTP 配置或真实客户数据提交到 Git。

## 开发与测试

开发环境需要 Python 3.10 或更高版本以及 uv。

```bash
cd plugins/trade-helper
uv sync --frozen
uv run pytest
```

安装器相关改动还必须运行隔离端到端测试：

```bash
uv run pytest tests/test_install_e2e.py
```

该测试使用临时 HOME、假 Codex CLI 和假 uv，不会读取开发者真实的客户端配置、客户数据库或邮箱配置。

## 项目结构

```text
TradeHelper/
├── AGENTS.md                          Agent 仓库入口
├── README.md                          项目总览
├── install-from-github.sh             macOS/Linux GitHub 安装入口
├── install-from-github.ps1            Windows GitHub 安装入口
├── .agents/plugins/marketplace.json   Codex 本地 marketplace
└── plugins/trade-helper/
    ├── .codex-plugin/plugin.json      Codex 插件清单
    ├── scripts/install.py             跨客户端安装器
    ├── skills/                        Agent Skills
    ├── src/trade_helper/              Python 与 MCP 实现
    ├── tests/                         单元与端到端测试
    ├── README.zh-CN.md                插件安装说明
    ├── USAGE.zh-CN.md                 使用与排障手册
    └── ROADMAP.zh-CN.md               固定版本路线图
```

## 更多文档

- [插件安装说明](plugins/trade-helper/README.zh-CN.md)
- [使用与排障手册](plugins/trade-helper/USAGE.zh-CN.md)
- [版本路线图](plugins/trade-helper/ROADMAP.zh-CN.md)
- [卡片场景说明](plugins/trade-helper/CARD-SCENARIOS.md)
