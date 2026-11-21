# Trade Helper 外贸助手

Trade Helper 是面向外贸人员的本地外贸助手，支持 Codex、Claude Code、Qwen Code、Kimi Code CLI 和 Cursor。

它可以在对话中完成：

- 记录、补充、查询和筛选客户资料。
- 根据样品图片生成专业、自然的英文邮件。
- 把样品图片逐张添加为附件，并向客户库中的客户发送个性化邮件。
- 发送前逐封预览，可直接修改正文后再次确认，并记录成功或失败结果。
- 从搜索引擎、海关/提单记录、采购信息、企业官网和公开行业渠道发现潜在客户，交叉验证后按真实性、产品相关性、时效性、可联系性等维度排序。

## 普通用户安装

### 把安装文档发给 Agent（首选）

把下面这句话直接发给 Agent：

```text
请按照以下文档安装并配置 Trade Helper：
https://raw.githubusercontent.com/yodew/trade-helper/refs/heads/main/INSTALL-AGENT.md
```

raw 链接会把完整安装协议直接交给 Agent。Agent 会自行克隆到稳定目录、识别当前客户端、运行 JSON 安装器并完成 MCP、卡片资源和 Markdown 验收。普通用户不需要先克隆仓库或执行终端命令。

只发送仓库首页地址 `https://github.com/yodew/trade-helper` 也受支持，但需要 Agent 主动发现安装文档，因此作为备用方式。

### 直接从 GitHub 安装

macOS 或 Linux：

```bash
curl -fsSL https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.sh | sh
```

Windows PowerShell：

```powershell
irm https://raw.githubusercontent.com/yodew/trade-helper/main/install-from-github.ps1 | iex
```

安装器会把仓库保存在 `~/.trade-helper/source`，然后完成客户端注册和全量验收。重复运行会从同一 GitHub 仓库获取最新版本。可通过 `TRADE_HELPER_REF` 固定分支或标签，通过 `TRADE_HELPER_REPO_URL` 使用自建镜像。

### 直接让 AI 安装

在 Agent 中打开解压后的 Trade Helper 文件夹，直接输入：

```text
请自动安装并验收外贸助手
```

仓库根目录和插件目录都包含 Agent 可自动读取的 `AGENTS.md`。插件安装后，Agent 还会通过 `skills/trade-helper-setup/SKILL.md` 完成运行环境、MCP 注册和安装后验收。普通用户无需查找或执行技术命令；邮箱授权码仍只在明确同意后通过配置向导输入。

### macOS

1. 解压插件。
2. 双击 `install.command`。
3. 需要发信时再明确选择配置发件邮箱。
4. 安装完成后重启 Agent 客户端。

如果 macOS 阻止首次打开，右键 `install.command`，选择“打开”。

### Windows

右键 `install.ps1`，选择“使用 PowerShell 运行”。如果系统禁止脚本执行，在 PowerShell 中运行：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### 命令行安装

安装器会自动检测已安装的客户端，并使用中国大陆镜像安装依赖：

```bash
python3 scripts/install.py --install-missing --configure-email
```

指定客户端：

```bash
python3 scripts/install.py --client codex --install-missing --configure-email
```

增加 `--all` 可配置全部五个客户端；增加 `--dry-run` 只查看操作计划。

Agent 自动安装时使用结构化模式：

```bash
python3 scripts/install.py --client codex --install-missing --json
```

结构化模式只在标准输出返回一个最终 JSON 对象，安装日志进入标准错误。Agent 应读取 `status`、`errors[].code` 和 `next_action`，不要解析中文日志。状态包括 `planned`、`needs_restart`、`needs_email_setup` 和 `failed`；安装后的健康检查还会返回 `installed`：

```bash
uv run --no-sync --project . trade-helper healthcheck --json
```

固定顶层字段为 `status`、`version`、`clients`、`runtime`、`registration`、`verification`、`warnings`、`errors`、`next_action`。错误始终返回非零退出码，并带稳定错误码；JSON 不包含邮箱密码、客户数据库内容或邮件确认令牌。普通用户仍可省略 `--json`，继续使用原有中文提示。

安装器会在结束前自动完成全量验收，无需用户理解或手动检查技术配置：

1. 启动本地 MCP 服务并确认通信正常。
2. 检查全部客户、邮件与潜客研究工具均已加载。
3. 读取客户卡片、邮件预览卡片并检查工具绑定。
4. 检查客户资料和邮件预览都能输出完整 Markdown。
5. 检查所选客户端已经注册到同一个受管本地运行环境。

只有全部通过才会显示“安装完成”。Codex Desktop 会提示“卡片就绪”；CLI 或无法验证卡片渲染的客户端会明确提示“Markdown 保底”。即使客户端不支持 UI 卡片，客户查询、邮件预览、正文确认和发送结果仍可使用完整的 Markdown 内容。

安装时会先完整写入临时文件，再替换客户端配置；修改前保留独立备份。一次安装多个客户端时，如果其中一个注册或验收失败，会恢复本次修改的其他客户端配置和 Skills。重复安装会复用未变更的内容。

如果提示“检测到历史客户端配置，但未找到可运行的客户端”，请先确认客户端仍然安装。已有配置格式错误时，安装器会保留原文件；不会清空配置后继续安装。极少数情况下，文件锁或权限可能阻止自动恢复，错误信息会给出保留的恢复目录，请保留该目录再进行修复。

## 国内镜像策略

安装器不修改系统全局配置，只在本次安装进程中设置镜像：

1. Python 运行依赖包优先使用清华 PyPI 镜像；uv 从官方固定版本下载并校验 SHA-256。
2. 清华源失败时自动尝试阿里云 PyPI 镜像。
3. 两个国内源均不可用时才尝试官方 PyPI。
4. 受管 Python 优先使用 npmmirror，失败回退官方源，下载内容由固定 uv 的内置摘要校验。

高级用户可在运行前通过 `PIP_INDEX_URL`、`UV_DEFAULT_INDEX` 和 `UV_PYTHON_INSTALL_MIRROR` 覆盖这些设置。

## 第一次使用

重启客户端后直接输入：

```text
初始化外贸助手
```

随后可以依次测试：

```text
记录客户：John Smith，ABC Trading，john@example.com，美国，标签：新客户、重要客户，对厨房收纳盒感兴趣
```

```text
查询 ABC Trading 这个客户
```

```text
根据“桌面/sample-images”目录中的图片，为 ABC Trading 生成样品邮件并预览，不要发送
```

普通用户不需要输入客户 ID、JSON、计划编号或确认令牌，Agent 会在内部处理。

寻找潜在客户时可以直接输入：

```text
帮我找一些近一年对化纤毛毯产品有需求的美国客户
```

外贸助手只会生成带证据链接和置信等级的候选名单。候选不会自动进入客户库；只有在用户明确选择排名或候选编号后，才会检查重复记录并添加所选客户。

## 安全说明

- 客户查询与健康检查不会创建空客户库、清理历史标签或重写数据库版本。首次使用需要明确初始化；无法识别或来自较新版本的数据库会保持原样并给出处理指引。
- 已有客户 ID、事件、标签原文、自定义数据库路径与扩展字段继续保留。历史版本证据和当前支持边界见 [历史数据兼容说明](DATA-COMPATIBILITY.zh-CN.md)。
- 收件人只能来自本地客户数据库。
- 邮件发送前必须预览并获得用户明确确认。
- 客户数据库、附件、发送记录和邮箱配置保存在 `~/.trade-helper`，不会提交到 Git。
- 可以直接要求 Agent“备份客户资料”或“校验这份客户备份”。恢复前会展示当前与备份中的记录数量，取得明确确认后才替换资料，并另存恢复前安全备份。数据库备份不包含邮箱密钥和原始样品图片。
- 邮箱配置文件会限制为仅当前系统用户可读。
- 应使用 SMTP 授权码或应用专用密码，不要使用邮箱网页登录密码。
- 插件无法保证邮件进入收件箱。企业域名仍应正确配置 SPF、DKIM 和 DMARC，并控制发送频率。

后续版本的固定任务顺序和验收标准见 [ROADMAP.zh-CN.md](ROADMAP.zh-CN.md)。开发、手动测试和故障排查说明见 [USAGE.zh-CN.md](USAGE.zh-CN.md)。

## 构建发布包

维护者可在仓库根目录运行 `python3 plugins/trade-helper/scripts/build_release.py --output-dir dist`。构建器检查所有客户端清单、Python 包和锁文件版本，输出确定性的 ZIP、SHA-256 校验文件，以及包内逐文件校验清单。输出的 JSON 可供 Agent 判断成功或失败；构建成功不代表平台发布验收已经完成。

发布内容采用明确白名单，不包含客户数据库、邮箱配置、outbox、缓存、开发测试和临时截图。源码包含符号链接、疑似私钥/API 密钥或本机用户目录时拒绝构建。已知密钥模式扫描不能替代人工审查；普通用户直接使用发布成品，无需构建。

### 历史客户资料与邮件安全

客户完整贸易字段、跟进记录与邮件事件共用同一业务核心。交互编辑携带资料修订值，遇到其他入口已修改时提示刷新核对；历史原始日期和创建时间保留。今日跟进可通过 `trade-helper customer follow-ups --view today --json` 查询，日期有误的历史记录用 `--view invalid` 单独处理，默认业务时区为上海。

邮件结果增加“待核实”：连接中断或邮箱接受后本地记录失败时不能直接重发；发送期间拒绝恢复及迁移。详情见 [历史数据兼容说明](DATA-COMPATIBILITY.zh-CN.md)。本地工作台和原有工具沿用同一客户库。

### 安装生命周期

同一安装入口新增只读状态、修复、更新和保留数据卸载。新环境独立验收后才切换，失败保留旧环境；修复保留客户路径和客户端扩展设置。卸载默认保留客户、附件、邮箱与备份。使用方式和 Codex 自定义设置的保全限制见 [安装配置与失败恢复](INSTALL-RECOVERY.zh-CN.md)。1.0.0 的安装和原生客户端验收范围为 macOS。


### 受管引导入口

在插件目录执行 `sh scripts/bootstrap-run.sh --client codex --install-missing --json`；Windows PowerShell 为 `& .\scripts\bootstrap-run.ps1 --client codex --install-missing --json`。原有 Python 入口仍可用。uv、Python 与缓存仅存放到受管工作区；状态、计划和参数错误不下载依赖。下载校验失败时拒绝执行。详细证据与平台限制见 [安装恢复说明](INSTALL-RECOVERY.zh-CN.md)。


### 本地工作台设置

左侧“设置”提供日间/夜间主题、本机状态与实际数据路径、邮箱配置、数据库备份与恢复。首次日间，主题保存在本机；不提供跟随系统模式。更换主题不迁移客户数据。邮箱密码不回显，留空保留，保存不会连接服务器或发送邮件。恢复先预览并勾选确认，执行前自动备份当前数据库。历史字段、未知表和原始配置扩展继续保留。详细操作与验收范围见 [工作台说明](WORKBENCH.zh-CN.md)。日间和夜间已通过 macOS 浏览器验收。

1.0.0 提供“打开工作台／查看工作台状态／停止工作台”自然语言入口。需安装包含该功能的成品并重新加载插件；旧插件缓存不会自动获得新工具。原客户/邮件卡片与Markdown输出保留。


### 按需助手

工作台“助手”已接入本机Codex App Server，独立会话、增量文本、取消与审批拒绝均由后端管理；缺少Codex或未登录时基础功能可继续使用。当前不允许模型直接写客户、执行命令或发送邮件。具体登录目录、支持版本和验收边界见[助手说明](ASSISTANT.zh-CN.md)。


### 客户导入导出

工作台支持 CSV/XLSX 预览、字段映射、重复提示和明确的批次确认。可安全撤销仍可回退的批次。XLSX 导出保留客户资料、标签和跟进内容与时间，完整数据库备份用于按原编号还原。操作说明见 [工作台说明](WORKBENCH.zh-CN.md)。
