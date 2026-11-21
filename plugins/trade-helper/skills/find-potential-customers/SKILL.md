---
name: find-potential-customers
description: Find, verify, enrich public business emails and other contact methods, deduplicate, score, and rank potential foreign-trade customers from current web search, customs or shipment records, procurement signals, company sites, registries, trade shows, directories, and other public B2B sources. Use when the user asks to 获取新客户, 找潜在客户, 开发客户, 找进口商/采购商/经销商, 补全潜客邮箱或联系方式, research recent buyers for a product and market, verify lead authenticity, or prepare a contactable shortlist before deciding which leads to add to the local customer database.
---

# Find Potential Customers

Research current public B2B evidence and return a ranked candidate shortlist. Keep every candidate outside the customer database until the user explicitly selects it.

## Workflow

1. Read both `references/source-and-evidence-policy.md` and `references/candidate-schema.md` before researching.
2. Convert the request into a brief containing product, product aliases, destination market, buyer roles, time window, and desired result count. Default to the last 12 months and 10 results when omitted. Ask only when a missing constraint would materially change the search.
3. Verify product terminology and candidate HS/HTS codes with an official tariff source. Treat a code as a search aid, not a legally binding classification.
4. Use current web or browser search. Run separate query groups for:
   - Google or another search engine for discovery;
   - authorized customs or bill-of-lading databases for company-level shipment signals;
   - official aggregate trade statistics for market context only;
   - procurement notices, buyer requests, company product pages, trade shows, associations, and reputable B2B directories.
5. Open the underlying source pages. Never count a search-result snippet as evidence. Collect two to five concise evidence items per candidate and keep their direct URLs.
6. Verify the legal/company identity, buyer role, product relevance, evidence date, and official website. Prefer two independent source domains and at least one dated demand signal.
7. Run a separate contact-enrichment pass for every retained candidate while the identity is still in context:
   - check the official site's contact, about, wholesale, dealer, vendor, procurement, privacy, terms, and imprint pages;
   - use search engines only to discover additional public pages, then open the direct page before accepting a contact;
   - prioritize a published role-based email on the verified company domain, then a published named business email, phone or WhatsApp, contact form, and company social page;
   - record each accepted contact's direct `source_url`, `verification_status`, business role, and verification date;
   - always set `contact_research.attempted` and `email_status`; use `not_found` when no verifiable email exists and retain fallback contacts.
8. Do not call `lead_rank_candidates` until every candidate has `contact_research.attempted: true`. Call it once with the complete batch. Let the tool deduplicate companies, validate contacts, calculate the fixed multidimensional score, apply risk penalties, and return both Markdown and structured contact data. Do not manually replace its scores.
9. Present the ranked report and stop. State that no candidate has been added. For each candidate, show the verified email or the explicit “已搜索未找到” status plus any fallback contact. Ask the user to select rank numbers or stable candidate IDs.
10. Add only explicitly selected candidates:
   - search by exact email when present, then run a separate exact-company duplicate check;
   - show any ambiguous or existing match before changing it;
   - call `customer_upsert` only for approved new or merged records;
   - use the strongest verified business email as the primary email, map verified phone or WhatsApp when available, and retain alternate contacts plus source URLs in notes;
   - store `source` as `potential-customer-research`, use stage `potential customer`, retain the product interest, and add concise evidence URLs and the research date to notes.

## Required safeguards

- Use only lawful, publicly available B2B information or sources the user is authorized to access. Do not bypass logins, paywalls, CAPTCHA, rate limits, or robots restrictions.
- Do not invent names, shipment records, dates, email addresses, phone numbers, HS codes, or source URLs. Never generate likely addresses from a domain or employee-name pattern. A syntactically plausible email is not a verified contact.
- Do not collect sensitive personal data. Prefer company contact pages and public role-based business contacts.
- Accept an email only from an opened public page with a direct source URL. Treat same-domain emails on an official page as strongest; retain other published business emails only with an explicit lower verification status.
- Distinguish market-level demand from company-specific demand. Aggregate trade growth cannot prove that a named company is buying.
- Treat customs data as one signal, not conclusive proof. Note aliases, notify-party ambiguity, sea-only coverage, and stale records when applicable.
- If current web access is unavailable, stop and say that live lead research cannot be verified. Offer to process a user-provided customs export or candidate list instead.
- Do not send outreach email, modify customer records, or create follow-up events during research.

## Output behavior

Use the Markdown report returned by `lead_rank_candidates`. Keep source links clickable, show email-enrichment status, and surface evidence gaps. The tool's `structuredContent.ranked[]` also includes `verified_emails`, `contacts`, and `contact_research`; use those fields instead of reconstructing contacts from prose. Avoid raw JSON unless requested. After explicit import, report which candidates were added, merged, skipped, or left unchanged.

## Workbench staging

When the user asks to put researched leads in the workbench, save the complete evidence input as a local JSON object with `research_request` and `candidates` per the candidate schema. Use the verified Trade Helper runtime to run `python -m trade_helper.cli leads stage --input PATH`. Supply `--db PATH` if the workbench was opened with an explicit database. Read the JSON result and use `status`, `batch_id`, and `candidate_count`; staging is not customer creation. The user can also select the same research JSON under 潜客. Direct the user to the relevant batch and candidate, and let them review duplicates and evidence before confirming in the workbench. For this flow, do not call customer_upsert as a fallback for a blocked or unconfirmed promotion. The existing chat-only selection flow remains available when the user is not staging leads for the workbench.
