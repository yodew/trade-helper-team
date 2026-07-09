# Trade Helper 外贸助手插件

Trade Helper 是一个本地 Codex 插件，当前包含三个能力：

- 根据样品图片目录生成专业英文外贸邮件模板。
- 管理客户信息、标签、跟进记录和高频外贸筛选查询。
- 将样品图片目录打包为 ZIP 附件，并给客户库中检索出的客户发送个性化邮件。

## 设计原则

- 客户必须来自 `customer-info-manager` 客户库，邮件发送工具不允许绕过客户库直接输入任意收件箱。
- 批量发送前默认先预览，确认后再发送。
- SMTP 密码、客户数据库、日志、附件输出等私有信息放在 `~/.trade-helper`，不提交到 git。
- 插件升级或新增能力必须先生成提案，经用户确认后再修改插件或 Skill。

## 初始化

推荐使用 `uv` 管理 Python 环境：

```bash
cd plugins/trade-helper
python3 scripts/bootstrap.py
uv sync
uv run python scripts/setup.py
uv run python scripts/healthcheck.py
```

如果没有安装 `uv`，`bootstrap.py` 会输出安装计划。确认后再执行：

```bash
python3 scripts/bootstrap.py --install-missing
```

如果暂时不安装 `uv`，可以先用系统 Python 运行健康检查：

```bash
python3 scripts/healthcheck.py
```

`setup.py` 会初始化：

```text
~/.trade-helper/
├── config/
│   ├── trade-helper.json
│   └── smtp.example.json
├── data/
│   └── customers.sqlite
├── outbox/
├── logs/
└── backups/
```

## SMTP 配置

复制模板：

```bash
cp ~/.trade-helper/config/smtp.example.json ~/.trade-helper/config/smtp.json
```

然后手动填写真实 SMTP 信息。不要把 `smtp.json` 提交到 git。

## 常用命令

健康检查：

```bash
uv run python scripts/healthcheck.py
```

记录客户：

```bash
uv run python skills/customer-info-manager/scripts/customer_db.py upsert --data '{"name":"John Smith","company":"ABC Trading","email":"john@example.com","country":"USA","tags":["new customer"],"interested_products":"kitchen storage containers"}'
```

查询客户：

```bash
uv run python skills/customer-info-manager/scripts/customer_db.py search --company "ABC Trading"
```

预览样品邮件：

```bash
uv run python skills/sample-email-sender/scripts/send_sample_email.py preview \
  --sample-dir /path/to/sample-images \
  --company "ABC Trading" \
  --subject-template "Sample images for {company}" \
  --body-template "Hi {first_name}, I am sharing the sample image package for {interested_products}."
```

真实发送：

```bash
uv run python skills/sample-email-sender/scripts/send_sample_email.py send \
  --smtp-config ~/.trade-helper/config/smtp.json \
  --sample-dir /path/to/sample-images \
  --company "ABC Trading" \
  --subject-template "Sample images for {company}" \
  --body-template "Hi {first_name}, I am sharing the sample image package for {interested_products}."
```

## 自进化提案

对新需求先生成提案：

```bash
uv run python scripts/evolve.py propose --request "支持从 CSV 导入客户"
```

提案会判断更适合做成 Skill、Script 工具、数据库迁移，还是插件级能力。确认后再实施。

## Agent / Codex 安装

该插件已经包含 `.codex-plugin/plugin.json` 和 `skills/` 目录，可作为 Codex 插件安装。若使用仓库级 marketplace，需要将插件目录放在 marketplace 根目录的 `plugins/trade-helper`，并添加 marketplace 条目。
