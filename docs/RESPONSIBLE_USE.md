# Responsible use

This tool organises **business** contact information for B2B outreach. It is designed so that the
default path uses only data you are entitled to use and collects no personal data.

## Data sources

| Source | Default | Your responsibility |
|---|---|---|
| OpenStreetMap snapshot (`lead_scraper/data/osm_pakistan.sqlite`) | **On** | OSM business data and the derived database are ODbL 1.0; preserve attribution and share-alike terms |
| Synthetic sample (`lead_scraper/data/sample_businesses.csv`) | Optional | None — every business, domain (`.example`, RFC 2606) and phone (555-01xx) is fictional |
| CSV import | Available in local mode | Only import lists you are entitled to use for this purpose (your own CRM export, a licensed list, a directory whose terms permit it) |
| Your own source (implement `LeadSource`) | — | Use data you are entitled to use for this purpose, e.g. an official API whose terms permit it |

### OpenStreetMap snapshot

The app searches a preprocessed, read-only SQLite database built from Geofabrik's free Pakistan
regional extract. The website does not make live Nominatim or Overpass requests, download map data,
or process PBF files during a visitor's search. City assignment uses OSM administrative boundaries
from the same extract when explicit address-city tags are absent. This is a geographic filter, not
an invented street address; missing business names, addresses, websites and phone numbers remain
empty. Each OSM result links to its source object. The UI shows snapshot coverage, build time,
latest included OSM object timestamp, record counts and ODbL attribution.

The derived SQLite database is licensed separately from the MIT application code. See
[`lead_scraper/data/OSM-DATA-LICENSE.md`](../lead_scraper/data/OSM-DATA-LICENSE.md) and
[OpenStreetMap's attribution/license page](https://www.openstreetmap.org/copyright).

### Sources deliberately not included

This release contains **no web-scraping source**. An earlier private version used a third-party
actor to extract Google Maps listings; it was removed because Google's terms restrict automated
extraction of Maps content and listing data can include personal data. If you add a source, check the
provider's terms and the privacy and marketing law where you and the businesses are located
(for example GDPR/ePrivacy in the EU and UK, or CAN-SPAM in the US for any e-mail you later send).
The app does not use public Overpass as a hosted search backend; the dataset is built offline from
the permitted Geofabrik regional extract instead.

## What is never collected

Personal names, job titles, personal e-mail addresses and phone numbers, social-media profiles,
reviewer identities. The business name is read only from an explicit business-name header
(`business_name`, `company`, `organization`, …); an unqualified `name` or `title` column is treated as
personal data, because in contact exports it usually holds a person's name or job title. CSV columns
that usually hold personal data (`name`, `first_name`, `contact`, `job_title`, `email`/`E-mail`,
`mobile`, `owner_name`, `linkedin`, …) are ignored and reported as ignored. The output schema has no
field for them (`tests/test_models.py`), and leads from any source are re-validated before output.

## No CAPTCHA bypass, no authentication bypass

The tool does not solve CAPTCHAs, rotate proxies to evade blocking, log in to sites, or crawl websites.
OSM searches query the packaged local database; optional Groq and Google Sheets integrations use
their documented APIs and your own credentials.

## AI drafts

Opening lines and automation ideas are **drafts**: every row says so in `enrichment_note`. The prompts
forbid inventing numbers, results, claims, links or contact details, and every draft is checked anyway:
figures, links, e-mail addresses and phone numbers that are not in the lead's record, promotional
claims, and truncated replies are listed in `review_flags`. The checker is a heuristic (see `evals/`
for its measured precision and recall) and cannot catch every invented statement, so read each draft.
AI runs have a per-run budget (`GROQ_MAX_DRAFTS_PER_RUN`). Nothing in this project sends messages; a
person reviews and sends. Respect opt-outs and applicable marketing law.

## Retention

Run output (`*.csv`, reports) is gitignored. Keep collected data only as long as you need it, and
delete it when a business asks.
