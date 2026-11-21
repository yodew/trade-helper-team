---
name: customer-info-manager
description: Manage local foreign-trade customer records with SQLite. Use when the user asks to record, add, update, merge, tag, search, filter, list, show, or follow up customer information, including names, companies, emails, phone or WhatsApp, country, trade interests, customer stage, priority, source, tags, notes, and follow-up events.
---

# Customer Info Manager

## Overview

Maintain a local customer database for foreign-trade workflows. Parse the user's natural-language customer information into structured fields, then use `scripts/customer_db.py` to insert, update, tag, search, and display records in a readable conversation format.

## Data Storage

The default database path is controlled by the shared plugin configuration and normally resolves to:

`~/.trade-helper/data/customers.sqlite`

Do not store customer data in `SKILL.md`. Prefer the `customer_upsert`, `customer_search`, `show_customer_list`, `customer_show`, `customer_update`, `show_customer_card`, and `customer_add_event` MCP tools. Use the CLI only when MCP is unavailable. Treat cards as progressive enhancement: every customer operation must remain available through ordinary tools and readable text when the host cannot render MCP Apps.

## Workflow

1. Read `references/query-and-output-guidelines.md` before handling customer search or display tasks.
2. Determine the user's intent:
   - Record or update a customer: call `customer_upsert`.
   - Look up or show exactly one customer by an exact email address or known customer ID: always call `show_customer_card` directly, even when the user does not say “card”. Do not call `customer_search` or `customer_show` first. UI-capable hosts render the card and other hosts receive the complete text fallback from the same call.
   - Search, filter, or list potentially multiple customers for the user to review: call `show_customer_list` directly. UI-capable hosts render search, filters, paging, and detail access inside the card; other hosts receive the same result as readable Markdown.
   - Search customers as an internal step for another workflow, such as resolving email recipients: call the headless `customer_search` tool so no list card interrupts the workflow.
   - Show one customer as a card, or when the user says “客户卡片”, “卡片形式”, or “interactive card”: call `show_customer_card` directly with the exact email or known customer ID. Do not call `customer_search` or `customer_show` first.
   - Show one customer in detail: call `customer_show`. UI-capable hosts render the card automatically; other hosts display its complete text fallback.
   - Update customer fields: call `customer_update`; use `expected_updated_at` when the previously read record provides it.
   - Add a follow-up, quotation, sample, inquiry, or note record: call `customer_add_event`; pass the last read `updated_at` as `expected_updated_at` when available.
3. For record/update requests, extract structured fields from the user's message. Preserve uncertainty in `notes`; do not invent missing information.
4. Use stable identifiers for matching:
   - Prefer exact `email`.
   - Then exact `whatsapp` or `phone`.
   - Then `company + name`.
   - If the result is ambiguous, search first and ask the user to choose before updating.
5. For company-only updates, allow the tool to update only when exactly one record has that company. If multiple contacts share the company, show the matches and ask for a customer ID.
6. For queries, map natural-language filters to structured fields. If the user says "important customers in Germany interested in packaging", search by country, tag/priority, and product/keyword where appropriate.
7. Render tool results in the readable format from the reference; do not dump raw JSON unless requested.

Do not inspect plugin cache directories, search for versioned `SKILL.md` files, or run installation commands merely because a UI card did not render. First use the ordinary result returned by `show_customer_card`. Only route to `trade-helper-setup` when the MCP tool itself is unavailable or reports a runtime/dependency error.

For a list or card request, the widget is the response. Do not restate the full customer list or customer record below it. If `show_customer_list` or `show_customer_card` returns a one-line narration, keep any additional narration to one short sentence. Fall back to the readable text format only when the card tool is unavailable or the host does not render its UI resource.

## Script Usage

Initialize the database:

```bash
uv run trade-helper customer init
```

Record or update a customer:

```bash
uv run trade-helper customer upsert --data '{"name":"John Smith","company":"ABC Trading","email":"john@abc.com","country":"USA","tags":["new customer","potential customer"],"interested_products":"kitchen storage containers","notes":"Asked about retail packaging."}'
```

Search customers:

```bash
uv run trade-helper customer search --country USA --tag "important customer" --product "kitchen storage"
```

Show one customer:

```bash
uv run trade-helper customer show --email john@abc.com
```

Add a customer event:

```bash
uv run trade-helper customer add-event --customer-id 1 --type quotation --content "Sent quotation for 800ml and 1200ml containers." --next-follow-up-at 2026-07-12
```

List tags:

```bash
uv run trade-helper customer list-tags
```

## Supported Customer Fields

Use these keys in `--data` JSON when available:

- `name`
- `company`
- `email`
- `phone`
- `whatsapp`
- `country`
- `region`
- `city`
- `source`
- `stage`
- `priority`
- `interested_products`
- `target_price`
- `quantity`
- `packaging_requirements`
- `certification_requirements`
- `payment_terms`
- `trade_terms`
- `destination_port`
- `next_follow_up_at`
- `notes`
- `tags`
- `event_type`
- `event_content`

Dates should use `YYYY-MM-DD` when possible.

## Concurrent edits and follow-up dates

All trade fields listed above can be changed through `customer_update`. Pass the last read `updated_at` unchanged as `expected_updated_at` for edits and events. For an upsert of a previously read customer, put it inside the customer data. A `CUSTOMER_CONFLICT` means another operation changed the record: reload, explain the difference and apply only the user's intended changes. Never silently retry with a newer revision. Tags and successful mail deliveries also advance this revision.

For today's work, use the shared read-only CLI while MCP has no follow-up-list tool:

```bash
uv run trade-helper customer follow-ups --view today --json
uv run trade-helper customer follow-ups --view invalid --json
```

Views are `all`, `overdue`, `today`, `next7`, `invalid`; use `--limit` (1–100), `--offset`, and optional `--timezone`. The default business timezone is `Asia/Shanghai`, configurable as `business_timezone`. `next7` includes days 1–7 after today. `all` includes scheduled and invalid dates, excluding customers with no follow-up date. Date-only and legacy naive timestamps use the business timezone; aware timestamps are converted for classification. Preserve historical text, including invalid values. Ask for a replacement date rather than inferring or rewriting one. Event recording and its new follow-up date commit together.

## Common Tag Guidance

Accept any user-provided tag. Normalize obvious Chinese trade tags into concise English only when the user is not asking to preserve Chinese output:

- `意向客户` -> `potential customer`
- `新客户` -> `new customer`
- `重要客户` -> `important customer`
- `待跟进` -> `follow-up needed`
- `已报价` -> `quoted`
- `已寄样` -> `sample sent`
- `已成交` -> `customer`
- `沉默客户` -> `inactive`

Do not reject custom tags. Foreign-trade users often create tags for countries, product lines, exhibitions, sourcing channels, or project names.

## Output Quality

Search and show results must be easy to read in the conversation:

- Start with result count or operation result.
- For multiple customers, show compact numbered summaries.
- For one customer, show a detailed profile with contact, tags, stage, product interest, follow-up, and recent events.
- Surface useful missing fields only when it helps the next action.
- Avoid dumping raw JSON unless the user asks for export/debug output.


## 工作台表格导入导出

用户要处理 CSV/XLSX 批量资料时，引导到工作台「导入导出」。先预览、核对映射和重复候选，再逐行选择处理方式并明确确认。合并只补充空字段。撤销通过工作台「导入历史」再次确认，若返回冲突请保留现状并提示用户查看后续变更。导出的 XLSX 可回读客户字段、标签和跟进历史，回读历史行时使用新增并分配新本地编号。数据库原样恢复使用已验证的完整备份。
