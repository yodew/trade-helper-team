# Candidate Schema

Pass one complete batch to `lead_rank_candidates`.

## Request

```json
{
  "product": "synthetic fiber blankets",
  "target_country": "United States",
  "timeframe_months": 12,
  "max_results": 10,
  "as_of_date": "2026-07-13"
}
```

`as_of_date` is optional and defaults to the local current date. Keep `timeframe_months` between 1 and 60 and `max_results` between 1 and 25.

## Candidate

```json
{
  "company": "Example Home Textiles LLC",
  "country": "United States",
  "website": "https://example.com",
  "business_roles": ["importer", "distributor"],
  "contacts": [
    {
      "type": "email",
      "value": "sourcing@example.com",
      "source_url": "https://example.com/contact",
      "public_business_contact": true,
      "verification_status": "verified_official_domain",
      "business_role": "sourcing",
      "last_verified_date": "2026-07-14"
    }
  ],
  "contact_research": {
    "attempted": true,
    "searched_at": "2026-07-14",
    "email_status": "verified",
    "channels_checked": ["official_website", "search_engine"],
    "pages_checked": [
      "https://example.com/contact",
      "https://example.com/wholesale"
    ],
    "notes": "Published sourcing inbox found on the official contact page."
  },
  "evidence": [
    {
      "source_type": "customs_shipment",
      "url": "https://authorized-source.example/shipment/123",
      "title": "Shipment record",
      "event_date": "2026-04-18",
      "product_relevance": "exact",
      "summary": "Consignee received a sea shipment described as synthetic blankets."
    },
    {
      "source_type": "official_website",
      "url": "https://example.com/about",
      "title": "About Example Home Textiles",
      "product_relevance": "strong",
      "summary": "Official site identifies the company and its blanket distribution business."
    }
  ],
  "risk_flags": []
}
```

## Allowed values

Evidence `source_type`:

- `customs_shipment`
- `procurement`
- `buyer_request`
- `official_website`
- `corporate_registry`
- `sec_filing`
- `trade_show`
- `industry_directory`
- `marketplace`
- `product_page`
- `news`
- `other`

Evidence `product_relevance`: `exact`, `strong`, `broad`, `weak`, or `unrelated`.

Contact `type`: `email`, `phone`, `whatsapp`, `contact_page`, or `company_social`.

Contact `verification_status`:

- `verified_official_domain`: the email domain and opened source page both match the verified official website;
- `verified_public_source`: the contact is visibly published for business use on an opened public page, but is not fully same-domain.

Never pass guessed, pattern-inferred, or merely syntactically plausible emails as verified contacts.

`contact_research.email_status`:

- `verified`: at least one accepted public business email is included in `contacts`;
- `not_found`: the required enrichment pass was completed but no verifiable public email was found;
- `conflict`: a source or identity conflict prevents accepting the discovered email.

Set `contact_research.attempted` to `true` for every candidate before ranking. Keep `pages_checked` limited to direct opened pages, not search-result URLs. If `email_status` is `not_found`, still include any verified phone, official contact page, or company social page in `contacts`.

Useful `business_roles`: `importer`, `distributor`, `wholesaler`, `retailer`, `brand`, `procurement`, or `manufacturer`.

Risk flags:

- `identity_conflict`
- `country_conflict`
- `website_unverified`
- `contact_unverified`
- `stale_only`
- `supplier_only`
- `personal_contact_only`
- `inaccessible_evidence`

## Data rules

- Use ISO dates (`YYYY-MM-DD`) where visible.
- Keep summaries factual and under two sentences.
- Include two to five evidence items per candidate when possible.
- Use only opened `http://` or `https://` pages.
- Mark public business contacts explicitly. Include their verification status and direct source page. Omit guessed contacts.
- Complete `contact_research` for every candidate, even when no email is found.
- Do not put aggregate market statistics inside an individual candidate. Cite them separately as market context in the final narrative.

## Workbench file envelope

For staging, save a JSON object of the form `{"research_request": {...}, "candidates": [...]}` containing the **original evidence input**. The workbench uses the same ranking function and persists the accepted sources and verification dates. Do not use the compact ranked tool output as input because it omits the evidence list. The research date is the original as-of date, not the date the file is staged.
