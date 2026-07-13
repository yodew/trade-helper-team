# Source and Evidence Policy

## Source roles

Use sources according to what they can actually prove:

| Channel | Good for | Cannot prove alone |
|---|---|---|
| Search engines | Discovering names, aliases, pages, and query terms | Company authenticity or demand; snippets are not evidence |
| Company-level customs/BOL databases | Dated sea-shipment relationships and product descriptions | Current intent, all transport modes, or exact corporate identity without cross-checking |
| USITC DataWeb, Census trade API, UN Comtrade, national statistics | Market size, trend, product/country context | A named company is a buyer |
| Official company website | Identity, product portfolio, locations, public business contacts | Independent verification or recent purchasing intent |
| Government registry or SEC EDGAR | Legal existence, registered name, filings, address | Product demand unless the filing says so |
| Procurement notice or buyer request | Direct dated demand | Legal identity without a second source |
| Trade-show/association directory | Industry role and participation | A purchase occurred |
| Product/catalog page | Product relevance and active assortment | Import activity or open demand |
| Reputable news or industry directory | Independent context | Identity/contact accuracy without primary-source confirmation |

For U.S. research, official aggregate statistics are available through [USITC DataWeb](https://dataweb.usitc.gov/) and the [U.S. Census International Trade API](https://www.census.gov/data/developers/data-sets/international-trade.html). Public-company identity checks can use [SEC EDGAR](https://www.sec.gov/search-filings). Company-level public sea-shipment records may be available through services such as [ImportYeti](https://www.importyeti.com/); paid services may be used only through the user's authorized access.

## Evidence acceptance

Accept an evidence item only when:

- the underlying page was opened;
- the URL points to that page, not a search-result page;
- the title and summary match visible content;
- an event date is recorded for shipment, procurement, buyer-request, or other time-sensitive demand;
- the named company can be connected to the page without guessing.

Prefer at least:

1. one company-specific demand signal;
2. one official identity source;
3. two independent source domains;
4. one official-domain or official-page business contact.

When one requirement is unavailable, retain the candidate only with an explicit evidence gap and lower confidence.

## Mandatory contact enrichment

Complete this pass for every candidate after the official company identity and domain are established:

1. Open likely first-party pages: contact, about, wholesale, dealer/distributor, vendor, procurement, sourcing, privacy, terms, imprint, and location pages.
2. Search the verified domain for visibly published email addresses and role terms such as sourcing, procurement, wholesale, sales, trade, vendor, or info. Search results are discovery only; open the destination page.
3. Check verified company profiles, trade-show or association profiles, and registries for public business contacts when the official site has none.
4. Prefer role-based company inboxes. Accept named employee emails only when the page clearly publishes them for a relevant business function. Do not collect unrelated personal contacts.
5. Verify syntax, direct source URL, company identity, source-page visibility, and domain relationship. Record `verified_official_domain` only when both the email and source page match the official website domain.
6. Record the attempt in `contact_research`. If no acceptable email is found, use `email_status: not_found`, retain verified fallback contacts, and keep the candidate eligible with lower contactability.

Never probe mail servers, send test messages, bypass access controls, scrape gated people-search services, or generate addresses from naming patterns. Domain matching improves confidence but does not prove an address exists unless it is visibly published on an opened page.

## Search matrix

Build short query groups instead of one large query:

- Product: exact product, spelling variants, material aliases, commercial names, and verified HS/HTS descriptions.
- Buyer role: importer, distributor, wholesaler, retailer, brand, procurement, sourcing, buyer request.
- Market: country, state/region when useful, port, trade show, industry association.
- Time: current year, prior year, recent month/quarter, or the requested date range.
- Validation: company legal name, website, registry, address, contact, privacy/about page, shipment alias.

Search both the exact product and broader category. Keep broader matches below exact matches during scoring.

## Common false positives

- Suppliers or manufacturers presented as buyers.
- Freight forwarders, notify parties, customs brokers, or warehouses mistaken for importers.
- Company names shared by unrelated entities.
- Old shipment records presented as demand within the requested window.
- Marketplace seller pages with no evidence of importing or buying.
- Aggregate import growth attributed to a named company.
- Emails guessed from a domain pattern.
- Search snippets, AI summaries, or copied lead lists with no primary URLs.

Add the corresponding risk flag from the candidate schema whenever a conflict remains unresolved.
