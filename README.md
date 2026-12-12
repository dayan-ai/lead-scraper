# Lead Scraper

Collect business leads from **authorized sources**, validate and de-duplicate them, optionally draft
outreach notes (template or AI), and export structured results to CSV, JSON or Google Sheets.
Runs offline on a bundled **synthetic** dataset — no accounts, no API keys, $0.

![Results on the synthetic sample](docs/screenshots/01-results.jpg)

## What it does

| Step | Behaviour |
|---|---|
| Sources | Synthetic sample (default) · CSV you are entitled to use · your own `LeadSource` over data whose terms permit this use. No web-scraping source is included |
| Validation | Business-level fields only; bad rows are rejected with the row and reason; `javascript:`/`data:` URLs dropped; ratings/counts range-checked |
| Privacy | Personal names, e-mail addresses and social profiles are never read; CSV columns that usually hold them are ignored and reported |
| De-duplication | Website domain (social/marketplace hosts ignored), phone (last 10 digits), name + address — within the batch and against earlier runs or your Sheet |
| Drafts | Template (no AI) or Groq LLM: listing text treated as data, no invented figures allowed, figures flagged, every draft labelled for human review |
| Requests | AI and Sheets calls are rate-limited with bounded retries honouring `Retry-After`; result counts are capped |
| Output | CSV/JSON with spreadsheet-formula injection neutralised; Sheets written with `RAW`; structured run report |

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest --cov                                         # 91 tests (incl. a headless dashboard test), offline
python -m lead_scraper run --out leads.csv --report report.json
streamlit run app.py                                 # dashboard on http://localhost:8501 (local only)
```

The CLI with the sample/CSV sources needs only the Python standard library. Optional integrations
(Groq AI drafts, Google Sheets) are configured in `.env` — see [`.env.example`](.env.example).

## Project layout

`lead_scraper/` — `models.py` (immutable Lead), `sources.py`, `dedupe.py`, `enrichment.py`,
`http_policy.py`, `sanitize.py`, `sinks.py`, `pipeline.py`, `cli.py`, `data/sample_businesses.csv` ·
`app.py` (Streamlit) · `tests/` · `examples/` (a CLI run on the synthetic sample).

## Known limitations

- The Groq and Google Sheets adapters are tested against fake clients only (no keyed calls were made for this release).
- Earlier private versions included a Google Maps scraping adapter; it was removed and is not part of this release.
- Template drafts are generic; AI drafts can still be wrong — review before use. Nothing here sends messages.
- No website crawling or contact discovery by design.

## Roadmap

Per-source usage quotas · CRM export formats · optional consent/opt-out list matching.

## Responsible use and security

- [`docs/RESPONSIBLE_USE.md`](docs/RESPONSIBLE_USE.md) — data sources, what is never collected, adding a permitted source.
- [`SECURITY.md`](SECURITY.md) — security design and how to report a vulnerability.

## Credits and license

Developed by **Muhammad Dayan**, original developer and Founder & CEO of **Xiomics Systems LLC**.
Copyright © 2026 Muhammad Dayan. Released under the MIT License — see [`LICENSE`](LICENSE).
