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

Do not store customer data in `SKILL.md`. Prefer the `customer_upsert`, `customer_search`, `customer_show`, and `customer_add_event` MCP tools. Use the CLI only when MCP is unavailable.

## Workflow

1. Read `references/query-and-output-guidelines.md` before handling customer search or display tasks.
2. Determine the user's intent:
   - Record or update a customer: call `customer_upsert`.
   - Search or filter customers: call `customer_search`.
   - Show one customer in detail: call `customer_show`.
   - Add a follow-up, quotation, sample, inquiry, or note record: call `customer_add_event`.
3. For record/update requests, extract structured fields from the user's message. Preserve uncertainty in `notes`; do not invent missing information.
4. Use stable identifiers for matching:
   - Prefer exact `email`.
   - Then exact `whatsapp` or `phone`.
   - Then `company + name`.
   - If the result is ambiguous, search first and ask the user to choose before updating.
5. For company-only updates, allow the tool to update only when exactly one record has that company. If multiple contacts share the company, show the matches and ask for a customer ID.
6. For queries, map natural-language filters to structured fields. If the user says "important customers in Germany interested in packaging", search by country, tag/priority, and product/keyword where appropriate.
7. Render tool results in the readable format from the reference; do not dump raw JSON unless requested.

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
