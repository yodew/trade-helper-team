# Trade Helper 外贸助手

Trade Helper 是一个本地优先、跨 Agent 客户端的外贸助手插件，支持 Codex、Claude Code、Qwen Code、Kimi Code CLI 和 Cursor。

当前能力：

- 根据样品图片目录生成专业、自然的英文外贸邮件。
- 记录、更新、查询、筛选和标记客户，维护跟进事件。
- 将样品图片安全打包为 ZIP，为客户库中的客户生成个性化邮件。
- 强制执行“预览计划 -> 用户确认 -> 发送”，逐客户记录成功或失败状态。

## 安全边界

- 收件人只能来自客户数据库，不接受绕过客户库的任意邮箱列表。
- 样品目录拒绝符号链接、越界文件、超限文件数量和超限附件。
- 真实发送需要预览返回的计划 ID 和确认令牌；附件变化或计划过期后必须重新预览。
- SMTP 密码、客户数据库、发送记录和附件位于 `~/.trade-helper`，不提交到 Git。
- 邮件文案会避免明显的垃圾邮件式表达，但无法保证邮件服务商一定投递到收件箱。SPF、DKIM、DMARC、域名信誉和发送节奏仍需正确配置。

## 初始化

安装器本身可由系统 Python 3.8+ 启动，实际运行环境由 uv 管理为 Python 3.10+。

先查看安装计划：

```bash
python3 scripts/install.py --client codex --dry-run
```

确认后初始化；如果 uv 缺失，允许安装器安装：

```bash
python3 scripts/install.py --client codex --install-missing
```

可将客户端替换为 `claude`、`qwen`、`kimi` 或 `cursor`。初始化后运行：

```bash
uv run trade-helper healthcheck
```

## 客户端安装

### Codex

仓库已包含 `.codex-plugin/plugin.json`、`.mcp.json` 和 `.agents/plugins/marketplace.json`。本地 marketplace 名称为 `trade-helper-local`。

### Claude Code

本地开发测试：

```bash
claude --plugin-dir /absolute/path/to/plugins/trade-helper
```

### Qwen Code

```bash
qwen extensions install /absolute/path/to/plugins/trade-helper
```

### Kimi Code CLI

在 Kimi 会话中执行：

```text
/plugins install /absolute/path/to/plugins/trade-helper
/reload
```

### Cursor

```bash
python3 scripts/install.py --client cursor --install-missing
```

安装器会部署通用 Skills，并在修改 Cursor MCP 配置前创建备份。

## 配置与数据

默认工作目录：

```text
~/.trade-helper/
├── config/
│   ├── trade-helper.json
│   ├── smtp.example.json
│   └── smtp.json
├── data/customers.sqlite
├── outbox/
├── logs/
├── backups/
├── runtime/              # uv 管理的共享 Python 环境
└── proposals/
```

可以用 `TRADE_HELPER_HOME` 修改工作目录，用 `TRADE_HELPER_CONFIG` 指定统一配置文件。

## 开发验证

```bash
uv sync
uv run pytest
uv run trade-helper healthcheck
```
