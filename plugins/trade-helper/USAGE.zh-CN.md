# Trade Helper 使用说明

优先在对话中直接描述需求，Agent 会调用对应 Skill 和 MCP 工具。以下命令用于手动测试或故障排查。

## 客户管理

记录或补充客户：

```bash
uv run trade-helper customer upsert --data '{"name":"John Smith","company":"ABC Trading","email":"john@example.com","country":"USA","tags":["new customer","important customer"],"interested_products":"kitchen storage containers"}'
```

系统按邮箱、WhatsApp、电话、姓名+公司匹配。仅提供公司名时，只有数据库中恰好存在一个同名公司记录才会更新；多条记录会要求使用客户 ID。

查询和筛选：

```bash
uv run trade-helper customer search --company "ABC Trading"
uv run trade-helper customer search --country USA --tag "important customer"
uv run trade-helper customer search --product "kitchen storage" --priority high
uv run trade-helper customer search --query "retail packaging"
```

查看详情和记录跟进：

```bash
uv run trade-helper customer show --customer-id 1
uv run trade-helper customer add-event --customer-id 1 --type follow_up --content "Asked for updated packing details." --next-follow-up-at 2026-07-15
```

## 邮件预览

先生成邮件内容，再创建发送计划：

```bash
uv run trade-helper email preview \
  --sample-dir /path/to/sample-images \
  --customer-id 1 \
  --subject-template "Sample options for {company}" \
  --body-template-file /path/to/email-body.txt
```

预览会输出：

- 收件客户和个性化主题/正文摘要。
- ZIP 路径、文件清单摘要和附件哈希。
- 计划 ID、计划哈希、确认令牌和过期时间。

此步骤不会发送邮件。客户缺少模板使用的姓名或公司字段时，预览会失败，避免生成 `Hi ,` 等不自然内容。

## 确认发送

将 `smtp.example.json` 复制为 `smtp.json` 并填写发件配置。确认预览结果后，使用预览返回的值发送：

```bash
uv run trade-helper email send \
  --plan-id PREVIEW_PLAN_ID \
  --confirmation-token PREVIEW_CONFIRMATION_TOKEN
```

每个客户独立记录 `pending`、`sending`、`sent` 或 `failed`。批量发送部分失败时，已成功记录不会重复发送，失败记录可以在修复配置后重试同一计划。

## SMTP 环境变量

除 `smtp.json` 外，也支持：

- `SMTP_HOST`、`SMTP_PORT`
- `SMTP_USERNAME`、`SMTP_PASSWORD`
- `SMTP_FROM_EMAIL`、`SMTP_FROM_NAME`
- `SMTP_REPLY_TO`、`SMTP_SENDER_COMPANY`
- `SMTP_USE_TLS`、`SMTP_USE_SSL`

不要把真实密码写入仓库。

## 自进化提案

```bash
uv run python scripts/evolve.py propose --request "支持从 CSV 批量导入客户"
```

提案只用于分类和评审。没有用户确认时，不修改插件、不迁移数据库，也不安装新的外部集成。
