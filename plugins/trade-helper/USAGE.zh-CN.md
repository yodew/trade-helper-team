# Trade Helper 工具使用说明

## 1. 环境初始化

```bash
cd plugins/trade-helper
python3 scripts/bootstrap.py
uv sync
uv run python scripts/setup.py
uv run python scripts/healthcheck.py
```

如果 `uv` 不存在，先安装 `uv`，或者临时使用：

```bash
python3 scripts/bootstrap.py --install-missing
python3 scripts/setup.py
python3 scripts/healthcheck.py
```

## 2. 客户信息管理

记录或更新客户：

```bash
uv run python skills/customer-info-manager/scripts/customer_db.py upsert --data '{"name":"John Smith","company":"ABC Trading","email":"john@example.com","country":"USA","tags":["new customer","important customer"],"interested_products":"kitchen storage containers"}'
```

查询客户：

```bash
uv run python skills/customer-info-manager/scripts/customer_db.py search --company "ABC Trading"
uv run python skills/customer-info-manager/scripts/customer_db.py search --country USA --tag "important customer"
uv run python skills/customer-info-manager/scripts/customer_db.py search --product "kitchen storage"
```

查看客户详情：

```bash
uv run python skills/customer-info-manager/scripts/customer_db.py show --email john@example.com
```

添加跟进记录：

```bash
uv run python skills/customer-info-manager/scripts/customer_db.py add-event --email john@example.com --type follow_up --content "Asked whether customer needs updated packing details." --next-follow-up-at 2026-07-15
```

## 3. 样品邮件预览和发送

先预览：

```bash
uv run python skills/sample-email-sender/scripts/send_sample_email.py preview \
  --sample-dir /path/to/sample-images \
  --company "ABC Trading" \
  --subject-template "Sample images for {company}" \
  --body-template "Hi {first_name}, I am sharing the sample image package for {interested_products}. Please let me know if you would like specifications or a quotation."
```

配置 SMTP：

```bash
cp ~/.trade-helper/config/smtp.example.json ~/.trade-helper/config/smtp.json
```

编辑 `~/.trade-helper/config/smtp.json` 后发送：

```bash
uv run python skills/sample-email-sender/scripts/send_sample_email.py send \
  --sample-dir /path/to/sample-images \
  --company "ABC Trading" \
  --subject-template "Sample images for {company}" \
  --body-template "Hi {first_name}, I am sharing the sample image package for {interested_products}. Please let me know if you would like specifications or a quotation."
```

## 4. 自进化提案

新增需求不要直接改插件，先生成提案：

```bash
uv run python scripts/evolve.py propose --request "支持从 CSV 批量导入客户"
```

确认后再实施。
