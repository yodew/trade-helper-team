---
name: sample-email-sender
description: Preview and send personalized foreign-trade sample emails with a ZIP attachment built from a sample image directory. Use when the user asks to email sample photos, catalogs, product images, or sample files to one or more customers selected from the local customer-info-manager database, with manual sender SMTP configuration and per-customer personalized email content from a template.
---

# Sample Email Sender

## Overview

Send sample-image emails only to customers selected from the local `customer-info-manager` database. The skill packages a specified sample image directory into a ZIP attachment, personalizes the subject and body template for each customer, previews the batch, and sends through manually configured SMTP when explicitly requested.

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
5. Always call `sample_email_preview`. It creates an immutable plan, safe ZIP, plan hash, and confirmation token without sending.
6. Show recipients, subjects, body excerpts, attachment details, and skipped records to the user.
7. Call `sample_email_send` only after a later user message explicitly confirms that preview. Pass the exact plan ID and confirmation token. Never infer confirmation from the request that created the preview.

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

- Always show the recipient count and attachment path in preview.
- For multiple customers, show each rendered subject and a short body excerpt.
- Skip customers without an email address and report them.
- Do not expose SMTP passwords in output.
- Reject symbolic links, paths outside the selected sample directory, oversized batches, and oversized attachments.
- Treat each recipient as an independent delivery and record sent/failed status immediately.
- Record a `sample_email_sent` event in the customer database after successful sends unless the user disables event recording.
- Do not attach individual image files separately when a ZIP has already been created.
