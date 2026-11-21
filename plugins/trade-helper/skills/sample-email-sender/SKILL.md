---
name: sample-email-sender
description: Preview and send personalized foreign-trade sample emails with each sample image added as an individual attachment. Use when the user asks to email sample photos, catalogs, product images, or sample files to one or more customers selected from the local customer-info-manager database, with manual sender SMTP configuration and per-customer personalized email content from a template.
---

# Sample Email Sender

## Overview

Send sample-image emails only to customers selected from the local `customer-info-manager` database. The skill adds each eligible file from the selected directory as a separate attachment, personalizes the subject and body template for each customer, previews the batch, and sends through manually configured SMTP when explicitly requested.

The preview may render as an interactive card on MCP Apps-capable hosts. On all other desktop and CLI hosts, use the complete readable text returned by the same tools. Never require card support to revise, confirm, or send a plan.

## Safety Rule

Never send to arbitrary typed email addresses. Recipients must be selected from the shared customer database, normally:

`~/.trade-helper/data/customers.sqlite`

If the user gives a name, company, country, tag, product, or other criteria, query the customer database first and use only the matched customer records.

## Workflow

1. Read `references/sending-guidelines.md`.
2. Use `customer_search` to resolve customers by id, email, company, name, country, tag, stage, priority, source, product, or keyword.
3. If a query returns multiple customers and the user did not clearly intend a batch send, preview the matches and ask for confirmation.
4. Generate or accept an email template.
   - Prefer using the `sample-image-email` skill to draft the base English template when the user needs content generated from the image directory.
   - Ensure the template contains customer placeholders when sending to multiple customers.
5. Always call `sample_email_preview`. It creates an immutable attachment manifest, plan hash, and confirmation token without sending.
6. Show recipients, subjects, attachment details, and skipped records. Show the full body for a single recipient; use concise per-recipient excerpts for a batch.
7. Before confirmation, if the user asks to change the body or subject, call `sample_email_revise` with the existing plan. It reuses the selected recipients and attachments, returns a refreshed preview, and invalidates the earlier confirmation token.
8. Call `sample_email_send` only after a later user message explicitly confirms the latest preview. Pass the exact plan ID and confirmation token internally. Never infer confirmation from the request that created or revised the preview.

Do not ask ordinary users to copy or manage plan IDs, hashes, or confirmation tokens. Keep these safety values internal and let the user confirm with natural language such as “确认发送”.

When `sample_email_preview` or `sample_email_revise` returns an MCP App UI resource, the card is the preview. Do not also emit a `writing` block, `:::writing{variant="email"}`, a second editable email artifact, or a duplicate full-body preview below it. Add at most one short sentence stating that the email is not yet sent. Use the readable text fallback only when the host does not render the card.

## Script Usage

Create a sample SMTP config file:

```bash
uv run trade-helper setup
```

Preview a personalized batch:

```bash
uv run trade-helper email preview \
  --sample-dir /path/to/sample-images \
  --customer-id 1 \
  --subject-template "Sample options for {company}" \
  --body-template-file /path/to/email-body.txt
```

Preview by database filters:

```bash
uv run trade-helper email preview \
  --sample-dir /path/to/sample-images \
  --country USA \
  --tag "important customer" \
  --product "kitchen storage" \
  --subject-template "Kitchen storage samples for {company}" \
  --body-template-file /path/to/email-body.txt
```

Revise the body without rebuilding recipients or attachments:

```bash
uv run trade-helper email revise \
  --plan-id PREVIEW_PLAN_ID \
  --body-template-file /path/to/revised-email-body.txt
```

Send after preview and confirmation:

```bash
uv run trade-helper email send \
  --smtp-config /path/to/smtp-config.json \
  --plan-id PREVIEW_PLAN_ID \
  --confirmation-token PREVIEW_CONFIRMATION_TOKEN
```

## Template Placeholders

Subject and body templates may use:

- `{name}`
- `{first_name}`
- `{company}`
- `{email}`
- `{country}`
- `{city}`
- `{source}`
- `{stage}`
- `{priority}`
- `{interested_products}`
- `{packaging_requirements}`
- `{certification_requirements}`
- `{trade_terms}`
- `{payment_terms}`
- `{destination_port}`
- `{sender_name}`
- `{sender_company}`
- `{sender_email}`

Unknown placeholders are rejected. If a template uses a missing identity field such as `{first_name}`, preview is rejected; use a neutral greeting or complete the customer record.

## Required Behavior

- Always show the recipient count, image count, total size, and attachment filenames in preview.
- For one customer, show the complete rendered body; for multiple customers, show each rendered subject and a short body excerpt.
- Allow subject/body revision before sending and require confirmation of the latest revision.
- Skip customers without an email address and report them.
- Do not expose SMTP passwords in output.
- If rendering exceeds the preview size limit or a placeholder is invalid, shorten the template or remove the invalid formatting and generate a new preview.
- Reject symbolic links, paths outside the selected sample directory, oversized batches, and oversized attachments.
- Treat each recipient as an independent delivery. `sent` is acknowledged, `failed` is definitively refused, `pending` is unattempted. `sending` and `unknown` must be treated as uncertain. Plan status `needs_review` requires manual verification of the sender's mail records or with the mail provider; never automatically retry or create a replacement preview for uncertain recipients. The user must resolve uncertainty before explicitly selecting recipients for a new preview.
- Never describe `partial`, `failed`, `sending`, or `needs_review` as successful completion. Report sent, failed, uncertain (`unknown` + `sending`) and unattempted counts separately. Reload the existing plan with its token to inspect results; inspection sends nothing. Do not retry the send after a transport error without inspecting the saved state.
- Record a `sample_email_sent` event in the customer database after successful sends unless the user disables event recording.
- Attach each eligible image separately; do not create a ZIP archive.

## Workbench workflow

For workbench users, point them to 邮件 for selecting customer records and a local sample-image folder. The workbench renders the full per-recipient preview using the shared email planner. After edits, generate a replacement preview and let the user confirm it in the workbench. Treat workbench confirmation as single-use. Use 投递历史 to inspect results, including after restart. Never re-send after a timeout or an uncertain outcome. Keep the existing tool-based preview and separate confirmation flow for customers who choose the chat or CLI path.
