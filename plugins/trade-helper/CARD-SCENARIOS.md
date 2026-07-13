# Card-capable scenarios

Cards are progressive enhancement over the same local business tools. A host that ignores UI resources must still receive complete readable text and retain every operation through ordinary MCP tools or the CLI.

## Implemented

1. **Customer detail** — identity, stage, priority, next follow-up, contact data and recent history; edit and add-follow-up actions call the authoritative customer tools.
2. **Sample-email preview** — recipients, personalized subject/body, individual image attachments, expiry, editable templates and two-step confirmation. Revision invalidates the old confirmation token; sending still passes through the existing server-side validation.

## Recommended next cards

| Priority | Scenario | Why a card helps | Non-UI fallback |
| --- | --- | --- | --- |
| P1 | Customer search/list | Compare several customers, filter and choose one without repeated model narration | Paginated compact text list and `customer_search` |
| P1 | Follow-up queue | Scan overdue/upcoming work and record outcomes quickly | Date-sorted text list plus `customer_add_event` |
| P1 | Email send result | Show per-recipient success/failure and safe retry scope | Structured delivery report |
| P2 | Attachment review | Inspect image names, sizes, formats and rejected files before preview | Manifest text and validation errors |
| P2 | Customer merge/conflict | Compare duplicate records field by field before a controlled merge | Explicit merge command with a dry-run diff |
| P2 | Quotation/product selection | Select products, quantities and pricing inputs for downstream documents | Structured product and quotation tools |
| P3 | Runtime/setup diagnostics | Show SMTP, database and dependency health with repair actions | CLI health report and setup commands |
| P3 | Activity timeline | Explore a long customer history without flooding conversation context | Paginated event list |

## Do not card-first

- One-field updates and simple confirmations: ordinary tools are faster.
- Background database maintenance: no meaningful visual decision is involved.
- SMTP credentials and secrets: keep them out of UI metadata and model-visible results.
- Unreviewed bulk mutations: require a dry run and explicit confirmation regardless of host UI support.
