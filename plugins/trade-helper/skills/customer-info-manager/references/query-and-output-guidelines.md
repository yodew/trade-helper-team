# Customer Query and Output Guidelines

## Query Intent Mapping

Support these high-frequency foreign-trade filters:

- Identity: name, company, email, phone, WhatsApp.
- Location: country, region, city, destination port.
- Customer classification: tag, stage, priority, source.
- Business interest: interested products, target price, quantity, packaging requirements, certification requirements, payment terms, trade terms.
- Follow-up: next follow-up date, recently created, recently updated, stale records, records with event types such as inquiry, quotation, sample, payment, shipment, complaint, or follow-up.
- Free text: keyword across contact fields, notes, product interest, requirements, tags, and recent event content.

When the user provides a broad query such as "find important US kitchenware customers", map it to:

- `--country USA` if US/United States/America appears.
- `--tag "important customer"` or `--priority high` if important/VIP/key appears.
- `--product kitchenware` or `--query kitchenware`.

When the user asks for "not followed up recently", use `--stale-days N` if a period is provided. If no period is provided, default to 14 days.

When the user asks for "this week", compare against the current date from the environment and use `--follow-up-before` / `--follow-up-after` dates.

## Upsert Rules

For customer recording:

- Extract only facts supplied by the user.
- Put uncertain or context-heavy text in `notes`.
- Add product interest to `interested_products`.
- Add process history such as "sent quote" or "asked for sample" as an event when possible.
- Preserve user-provided tags; add normalized English equivalents only when appropriate for the working language.

If the user gives a new fact for an existing customer, update the structured field. If the user gives a new note, append it rather than replacing older notes.

## Readable Multi-Result Format

For user-visible searches and lists, call `show_customer_list`. Its UI card handles keyword search, structured filters, pagination, and opening a customer detail view without additional model turns. Use the format below only for clients that do not render the list card. Keep `customer_search` for internal workflow lookups where a visible list would be unnecessary.

For 2 or more matches, use:

```text
Found 3 customers

1. John Smith | ABC Trading | USA
   Tags: important customer, quoted
   Stage: quoted | Priority: high | Source: LinkedIn
   Contact: john@abc.com / WhatsApp +1...
   Interest: kitchen storage containers
   Last event: 2026-07-08 quotation - Sent quotation for 800ml and 1200ml containers.
   Next follow-up: 2026-07-12

2. ...
```

If there are more than 10 matches, show the first 10 and say how many more exist.

## Readable Single-Customer Format

When the user explicitly asks for a customer card, use `show_customer_card` instead of this text format. The text format below is the fallback for clients that do not render the card UI.

For exactly one detailed record, use:

```text
Customer profile: John Smith

Company: ABC Trading
Country: USA
Contact: john@abc.com / WhatsApp +1...
Tags: important customer, quoted
Stage: quoted
Priority: high
Source: LinkedIn
Interested products: kitchen storage containers
Requirements: retail packaging; FDA food-contact documents
Trade terms: FOB
Target price: not recorded
Quantity: not recorded
Next follow-up: 2026-07-12

Recent events:
- 2026-07-08 quotation: Sent quotation for 800ml and 1200ml containers.
- 2026-07-06 inquiry: Asked whether bamboo lid version supports private label.

Notes:
Customer cares about retail packaging and documentation.
```

## Empty Result Format

When no record matches:

```text
No matching customer found.

Search used: country=USA, tag=important customer, product=kitchen storage
Suggested next step: record this customer if the information is new, or try a broader keyword such as company name, email, product, or country.
```

## Ambiguous Update Handling

If a requested update matches multiple customers, do not update immediately. Show compact matches and ask the user to identify the correct customer by id, email, or company.
