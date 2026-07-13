# Sample Email Sending Guidelines

## Batch Sending Rules

- Always run a preview and wait for a separate explicit confirmation before sending. A request that asks to preview and send in one turn is still split at the confirmation boundary.
- For multiple customers, personalize at least the greeting or first paragraph with customer-specific fields such as name, company, country, product interest, or prior requirements.
- Use B2B-appropriate wording and avoid spam-prone language.
- Attach every eligible sample image separately with a clear filename.
- Keep the total attachment size and file count within the configured limits.
- Do not claim that wording alone guarantees inbox placement. Sender authentication, reputation, consent, cadence, and provider policies also affect delivery.

## Recipient Rules

Recipients must come from the `customer-info-manager` SQLite database. Valid recipient selection methods include:

- Customer ID.
- Email that already exists in the customer database.
- Company/name search that resolves to existing customers.
- Filters such as country, tag, stage, priority, source, product, or keyword.

Do not allow a free-form recipient list that bypasses the customer database.

## Confirmation and Delivery Ledger

- Preview returns a plan ID, plan hash, confirmation token, expiry, attachment digest, and rendered messages.
- Send must use the exact plan ID and confirmation token from that preview.
- A subject/body revision reuses the attachment manifest, creates a new plan hash and confirmation token, and invalidates the old token.
- If the attachment changes or the plan expires, create a new preview.
- Record each recipient as pending, sending, sent, or failed so a partial SMTP failure can be retried safely.

## SMTP Configuration

Manual config JSON supports:

```json
{
  "host": "smtp.example.com",
  "port": 587,
  "username": "sender@example.com",
  "password": "app-password",
  "from_email": "sender@example.com",
  "from_name": "Your Name",
  "reply_to": "sender@example.com",
  "use_tls": true,
  "use_ssl": false,
  "sender_company": "Your Company"
}
```

Prefer app passwords or SMTP-specific credentials. Do not commit real SMTP config files or passwords.

Environment variable fallback:

- `SMTP_HOST`
- `SMTP_PORT`
- `SMTP_USERNAME`
- `SMTP_PASSWORD`
- `SMTP_FROM_EMAIL`
- `SMTP_FROM_NAME`
- `SMTP_REPLY_TO`
- `SMTP_USE_TLS`
- `SMTP_USE_SSL`
- `SMTP_SENDER_COMPANY`

## Template Quality

For batch emails, avoid one-size-fits-all phrasing. Use placeholders naturally:

```text
Hi {first_name},

I am sharing the sample images for {interested_products}. Based on your current sourcing focus at {company}, these options may be useful for your review.
```

If a customer's product interest is missing, use a neutral phrase such as "the sample options" rather than inventing details.

## Send Confirmation Output

After sending, summarize:

- Sent count.
- Skipped count and reason.
- Image attachment count, total size, and filenames.
- Customer IDs sent to.
- Any SMTP or recipient failures.

## Efficient Interaction

- Keep plan IDs, hashes, and confirmation tokens internal; users should confirm in natural language.
- Do not rescan or rebuild attachments for a text-only revision.
- Show the full body for a single recipient so the user can edit it without requesting another detail view.
- Do not ask for recipient confirmation twice when a database search returns exactly one unambiguous customer; the final send confirmation remains mandatory.
