# Lead Scraper — OpenStreetMap business discovery and lead pipeline

[![CI](https://github.com/dayan-ai/lead-scraper/actions/workflows/ci.yml/badge.svg)](https://github.com/dayan-ai/lead-scraper/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/dayan-ai/lead-scraper)](https://github.com/dayan-ai/lead-scraper/releases)
[![PyPI](https://img.shields.io/pypi/v/lead-scraper)](https://pypi.org/project/lead-scraper/)
[![Python versions](https://img.shields.io/pypi/pyversions/lead-scraper)](https://pypi.org/project/lead-scraper/)
[![License: MIT](https://img.shields.io/badge/code-MIT-green)](LICENSE)

Find real businesses by category and location, clean and de-duplicate them, draft outreach notes for a person to
review, and export the result as CSV, JSON or a Google Sheet. Discovery runs on a packaged, read-only
**OpenStreetMap snapshot of Pakistan** (49,393 businesses), so searches are fast, offline and free.
**No web scraper is included**, and only business fields are read.

**Live app:** [lead-pipeline.streamlit.app](https://lead-pipeline.streamlit.app/) (public, rate-limited configuration).
**Install:** `pip install lead-scraper` from [PyPI](https://pypi.org/project/lead-scraper/) (v0.3.0; see [Quick start](#quick-start)).

### What is available where

| Capability | [v0.3.0](https://github.com/dayan-ai/lead-scraper/releases/tag/v0.3.0) (GitHub release and [PyPI](https://pypi.org/project/lead-scraper/)) | Current `main` (unreleased) | Public app |
|---|---|---|---|
| Pakistan snapshot search, contact filter, CSV/JSON export | yes | yes | yes (paged, 500 results max) |
| Import an authorized CSV | CLI and local dashboard | CLI and local dashboard | yes, in memory only |
| Live worldwide search (`--source osm-live`) | no | experimental, CLI and local dashboard only | no |
| Groq AI drafts, Google Sheets | where configured | where configured | no |

The public app runs current `main`. It does not offer live search: that feature depends on shared, volunteer-run
Overpass servers, which failed every request during verification on 2026-12-13. Live search uses a single
endpoint (`overpass-api.de`, or your own via `OSM_OVERPASS_URL`) and never switches to other public mirrors; it
will be offered publicly only with a sustainable, explicitly permitted provider.

![Public configuration: Lahore restaurants with a phone or website](docs/screenshots/01-results.jpg)

## Features

| | |
|---|---|
| **Discovery** | Search the offline Pakistan snapshot by city, OSM category (`amenity=restaurant`, `shop=bakery`) or name keyword. Every lead links to its OpenStreetMap object. Current `main` adds an experimental live search for local use (see the table above). |
| **Other sources** | Import a CSV you are entitled to use, run the synthetic sample, or plug in your own `LeadSource`. |
| **Validation** | Business fields only; `http`/`https` websites (private-network hosts rejected); size caps; control and bidi characters removed. Rows without a business name are rejected with the reason. |
| **Privacy** | CSV columns that usually hold personal data (contact names, e-mail, personal phones, social profiles) are never read, and LinkedIn `/in/` and Facebook `profile.php` URLs are rejected as websites. Values in business fields are not screened further: a sole trader's name or phone in OSM or your CSV can still identify a person, so review exports before use. |
| **De-duplication** | By registrable domain, phone, and name + street, within a run and against an earlier run or your Sheet. Shared hosts (link shorteners, social, marketplaces) are never an identity, and chain branches stay separate. |
| **Results** | Results table with review flags (paged in the public deployment), a contact filter (only businesses with a phone or website), and downloads of the full result as CSV or JSON plus a JSON run report. |
| **Drafts** | Template drafts (no AI) or optional Groq drafts. Every draft is checked for figures, links, e-mail addresses, phone numbers and claims that are not in the lead's record. |
| **Exports** | CSV with spreadsheet formula-injection protection, JSON, and Google Sheets (`RAW` writes) when configured. |

## Architecture

```mermaid
flowchart LR
    API[(Nominatim + Overpass<br/>main only, local use)] --> S0[OsmLiveSource]
    DB[(OSM Pakistan snapshot<br/>SQLite + FTS5, ODbL)] --> S1[OsmDatabaseSource]
    CSV[Authorized CSV] --> S2[CsvSource]
    SAMPLE[Synthetic sample] --> S3[SampleSource]
    S0 & S1 & S2 & S3 --> V[validate_lead<br/>models.py]
    V --> D[dedupe<br/>dedupe.py + normalize.py]
    D --> L[limit / paginate]
    L --> E{Enricher}
    E -->|template| T[TemplateEnricher]
    E -->|AI, optional| G[GroqEnricher<br/>rate limit + bounded retries]
    T & G --> C[check_draft<br/>grounding.py]
    C --> O[CSV / JSON / Google Sheets<br/>sinks.py + sanitize.py]
    CLI[cli.py] --> P[run_pipeline]
    APP[app.py · Streamlit] --> P
```

The core package uses only the Python standard library; Streamlit, Groq and gspread are optional extras.
`run_pipeline` returns a report with counts, notes and per-step errors instead of raising, so the CLI and the
dashboard can show partial results.

## Dataset: OpenStreetMap Pakistan

| | |
|---|---|
| Source | [Geofabrik Pakistan extract](https://download.geofabrik.de/asia/pakistan.html) of OpenStreetMap |
| Built / data current to | 2026-12-13 / latest OSM object 2026-12-12 |
| Business records | 49,393 (49,300 with a city; 7,654 with a business phone; 1,776 with a website) |
| City assignment | OSM address tags or matching OSM administrative boundaries (940 polygons) |
| Size | 16.8 MiB SQLite with full-text search, opened read-only |
| Licence | © OpenStreetMap contributors, [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) — see [`lead_scraper/data/OSM-DATA-LICENSE.md`](lead_scraper/data/OSM-DATA-LICENSE.md) |

Coverage reflects what volunteers have mapped: many businesses have no phone or website in OSM, and some areas
are mapped more completely than others. To rebuild: `pip install -e ".[osm-build]"`, then
`python tools/build_osm_dataset.py --help`.

## Quick start

### Install from PyPI

Requires Python 3.10–3.13. The package includes the Pakistan snapshot and has no required dependencies.

```bash
pip install lead-scraper
lead-scraper run --city Lahore --category amenity=restaurant --out lahore.csv
```

The second command writes `lahore.csv` with the first 20 new leads (`--max-results` raises that, up to 1000) and
prints a run summary with the OpenStreetMap attribution. More commands are under [CLI examples](#cli-examples).

Optional extras (keep the quotes, so the shell leaves the brackets alone):

| Command | Adds |
|---|---|
| `pip install "lead-scraper[ai]"` | Groq AI drafts: `--enricher groq`, with `GROQ_API_KEY` set |
| `pip install "lead-scraper[sheets]"` | Google Sheets export: `--sheet`, with `GOOGLE_SHEET_NAME` and a service-account file |
| `pip install "lead-scraper[dotenv]"` | Settings read from a `.env` file in the working directory |
| `pip install "lead-scraper[dashboard]"` | Streamlit and pandas for the dashboard. The dashboard itself (`app.py`) is not in the package; run it from a clone |
| `pip install "lead-scraper[dashboard,ai,sheets,dotenv]"` | All of the above |

The `osm-build` and `dev` extras are for working on the project from a clone.

### Run from a clone (dashboard and development)

```bash
git clone https://github.com/dayan-ai/lead-scraper.git && cd lead-scraper
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt -e .             # or: pip install -e ".[dashboard,ai,sheets,dotenv]"
streamlit run app.py                                 # http://localhost:8501, bound to localhost only
```

PyPI has v0.3.0; a clone of `main` also has the unreleased changes listed under
[What is available where](#what-is-available-where). The v0.3.0 wheel and source package are also attached to the
[GitHub release](https://github.com/dayan-ai/lead-scraper/releases/tag/v0.3.0).

### CLI examples

```bash
lead-scraper run --source osm-live --category dentist --city Austin --country USA --out austin.csv   # main only, not in v0.3.0
lead-scraper run --city Lahore --category amenity=restaurant --out lahore.csv --json-out lahore.json
lead-scraper run --city Karachi --keyword dental --max-results 50 --report run.json
lead-scraper run --source csv --csv my_list.csv --existing lahore.csv --out new.csv   # skip known leads
lead-scraper run --source sample --enricher template                                 # offline synthetic run
```

From a clone, `python -m lead_scraper` works the same without installing. Exit status: **0** success, **1** the run reported
errors (the CSV is still written), **2** bad arguments or configuration (checked before any work).

### Dashboard

Choose a source, enter a city, category or keyword, optionally tick *Only businesses with a phone or website*,
and run. The download buttons export **all** results of the last successful search as CSV or JSON, plus the run
report. The public deployment offers the Pakistan snapshot, CSV import and the synthetic sample; it pages OSM
results (up to 500 per search, 25 per page), allows one search every 5 seconds, and turns off live search, AI
drafts and Google Sheets; an uploaded CSV is processed in memory and never stored. A local run has no such limits.
Deployment notes: [`docs/DEPLOY_STREAMLIT.md`](docs/DEPLOY_STREAMLIT.md).

| Pakistan snapshot: results and downloads | Public-configuration settings |
|---|---|
| ![Lahore restaurants with websites, phones and addresses](docs/screenshots/02-results-table.jpg) | ![Integrations turned off in the public configuration](docs/screenshots/03-settings.jpg) |

## Configuration

All settings are optional environment variables (or a `.env` file; see [`.env.example`](.env.example)).

| Variable | Default | Used for |
|---|---|---|
| `GROQ_API_KEY` | — | AI drafts (`--enricher groq`); never printed |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model id |
| `GROQ_MIN_INTERVAL_SECONDS` / `GROQ_TIMEOUT_SECONDS` | `2.5` / `30` | Request pacing and timeout |
| `GROQ_MAX_DRAFTS_PER_RUN` | `50` | AI budget per run |
| `GOOGLE_SHEETS_CREDENTIALS_PATH` / `GOOGLE_SHEET_NAME` | `credentials/service_account.json` / — | Google Sheets export |
| `OSM_CONTACT` / `OSM_NOMINATIM_URL` / `OSM_OVERPASS_URL` | project URL / nominatim.openstreetmap.org / overpass-api.de | Live search (`main` only): client identification and the single endpoint used |
| `LEAD_SCRAPER_PUBLIC_DEMO` | off | Public-hosting limits (set as a Streamlit secret) |

CSV imports accept common business headers (`business_name`, `company`, `website`, `phone`, `address`, …). The
full list, and the personal-data columns that are never read, are defined in
[`lead_scraper/sources.py`](lead_scraper/sources.py).

## Testing and verification

```bash
pytest                                   # 301 tests, offline; 96% coverage of lead_scraper
ruff check . && ruff format --check . && mypy
```

CI runs lint, strict type checks and the test suite on Python 3.10–3.13, builds and smoke-tests the wheel, audits
dependencies with `pip-audit`, and scans for secrets with gitleaks.

Live acceptance (2026-12-13, signed-out visitor on the public app): `amenity=restaurant` in Lahore matched 150
records, removed 2 duplicates and returned 148 new leads with CSV and JSON downloads of all 148. With *Only
businesses with a phone or website* ticked, the same search returned 17 leads, each with a phone or website.
The installed 0.3.0 wheel ran the same query from the CLI outside the repository. Live search (current `main`,
local run): `dentist` in Austin, USA matched 75 records and kept 25; later that day the public Overpass service
failed every request, from the public app and from a local machine, so the public app no longer offers it.

## Limitations

- The offline snapshot covers Pakistan as of its build date and is not refreshed automatically. OSM completeness
  varies; most records have no website.
- Live search (current `main`, local use only) depends on the shared public Overpass and Nominatim services. It
  uses one endpoint, honours their rate limits, refuses areas larger than about 1° across and returns at most 300
  records per run; when the service is busy the search fails with a message rather than trying other mirrors.
- No web scraper is included by design.
- AI drafts have not been evaluated against live model output; the grounding checker is evaluated offline on
  synthetic drafts (`python -m evals.grounding_eval`).
- The dashboard runs searches synchronously; the public app has no accounts and is rate-limited per session.

## Responsible use, security and contributing

- [Responsible use](docs/RESPONSIBLE_USE.md): permitted sources, what is never collected, attribution duties.
- [Security policy](SECURITY.md): how to report a vulnerability privately.
- [Contributing](CONTRIBUTING.md), the [changelog](CHANGELOG.md) and, for maintainers,
  [publishing to PyPI](docs/PUBLISHING.md).

## Licence and author

Code: MIT, © 2026 Muhammad Dayan — see [`LICENSE`](LICENSE). Bundled OpenStreetMap data: ODbL 1.0,
© OpenStreetMap contributors; exports derived from it must keep the attribution and the ODbL terms.

Developed by **Muhammad Dayan**, original developer and Founder & CEO of Xiomics Systems LLC.
