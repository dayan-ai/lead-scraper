# Responsible use

This tool organises **business** contact information for B2B outreach. It is designed so that the
default path uses only data you are entitled to use and collects no personal data.

## Data sources

| Source | Default | Your responsibility |
|---|---|---|
| Synthetic sample (`lead_scraper/data/sample_businesses.csv`) | **On** | None — every business, domain (`.example`, RFC 2606) and phone (555-01xx) is fictional |
| CSV import | Available | Only import lists you are entitled to use for this purpose (your own CRM export, a licensed list, a directory whose terms permit it) |
| Your own source (implement `LeadSource`) | — | Use data you are entitled to use for this purpose, e.g. an official API whose terms permit it |

### Sources deliberately not included

This release contains **no web-scraping source**. An earlier private version used a third-party
actor to extract Google Maps listings; it was removed because Google's terms restrict automated
extraction of Maps content and listing data can include personal data. If you add a source, check the
provider's terms and the privacy and marketing law where you and the businesses are located
(for example GDPR/ePrivacy in the EU and UK, or CAN-SPAM in the US for any e-mail you later send).

## What is never collected

Personal names, personal e-mail addresses, social-media profiles, reviewer identities. CSV columns that
usually hold such data (`email`, `first_name`, `owner_name`, `linkedin`, …) are ignored and reported as
ignored. The output schema has no field for them (`tests/test_models.py`).

## No CAPTCHA bypass, no authentication bypass

The tool does not solve CAPTCHAs, rotate proxies to evade blocking, log in to sites, or crawl websites.
It talks only to documented APIs (Groq, Google Sheets) with your own credentials.

## AI drafts

Opening lines and automation ideas are **drafts**: every row says so in `enrichment_note`, drafts that
contain figures are flagged, and the prompts forbid inventing numbers, results or claims. Nothing in this
project sends messages; a person reviews and sends. Respect opt-outs and applicable marketing law.

## Retention

Run output (`*.csv`, reports) is gitignored. Keep collected data only as long as you need it, and
delete it when a business asks.
