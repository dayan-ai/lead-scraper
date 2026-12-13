# Lead Scraper — authorized-source lead pipeline

[![CI](https://github.com/dayan-ai/lead-scraper/actions/workflows/ci.yml/badge.svg)](https://github.com/dayan-ai/lead-scraper/actions/workflows/ci.yml)

**No web scraper or live third-party search API is included.** This is a lead pipeline backed by
a locally built OpenStreetMap business snapshot for Pakistan, an optional synthetic sample, and
authorized CSV imports. It validates and de-duplicates records, optionally drafts outreach notes
for a person to review, and exports CSV and JSON. Search runs offline with no accounts or API keys.

**Live app:** [lead-pipeline.streamlit.app](https://lead-pipeline.streamlit.app/). Search the
packaged Pakistan OpenStreetMap snapshot by city, category, or keyword; results link to their OSM
source objects, and CSV and JSON downloads are available. Searches are offline and do not call
live third-party search services. See [`docs/DEPLOY_STREAMLIT.md`](docs/DEPLOY_STREAMLIT.md) for
the public-demo safeguards and hosted configuration.

![Results on the synthetic sample](docs/screenshots/01-results.jpg)

## What it does

| Step | Behaviour |
|---|---|
| Sources | Packaged OpenStreetMap Pakistan database (default) · authorized CSV import (local mode) · optional synthetic sample · your own permitted `LeadSource` |
| Validation | Every lead from every source is re-validated: business fields only, `http`/`https` URLs only, size caps, control and bidi characters stripped, ratings 0–5 and non-negative counts (otherwise blank); rows without a business name are rejected with the row and reason |
| Privacy | The business name is read only from an explicit business-name header. Columns that usually hold personal data (`name`, first/last name, contact, job title, e-mail, personal phones, social profiles) are never read and are listed as ignored |
| De-duplication | Registrable website domain, phone and name + street, within a batch and against an earlier run or your Sheet. Shared hosts (short links, social, marketplaces, site builders) are never an identity; domain, name and toll-free matches only merge when the addresses agree, so chain branches stay separate |
| Limits | `max_results` counts new leads *after* de-duplication; CSV input is capped at 5 MB and 10,000 data rows, and a truncated input is reported |
| Drafts | Template (no AI) or Groq. Listing text is passed as delimited data; every draft is checked for figures, links, e-mail addresses, phone numbers and claims that are not in the lead's record, and for truncation; flags go to a `review_flags` column. AI runs have a per-run budget and stop after 3 failed leads in a row |
| Requests | AI calls are paced (`GROQ_MIN_INTERVAL_SECONDS`) with one bounded retry layer (SDK retries off) that honours `Retry-After`. Sheets reads are retried; an append is retried only after HTTP 429 |
| Output | CSV/Sheets formula injection is neutralised; full lead records and a separate run summary are available as JSON |
| OSM search | Indexed SQLite snapshot filtered by city boundary/address, OSM category, keyword, and optionally businesses with a phone or website; the public demo paginates up to 500 deduplicated results (25 per page), flags coordinate-only names, links each result to its OSM object, and shows dataset freshness/coverage |

## Architecture

```mermaid
flowchart LR
    subgraph Sources
        S0[OsmDatabaseSource<br/>read-only ODbL SQLite]
        S1[SampleSource<br/>optional synthetic CSV]
        S2[CsvSource<br/>your CSV]
        S3[Your LeadSource]
    end
    S0 & S1 & S2 & S3 --> V[validate_lead<br/>models.py]
    V --> D[dedupe<br/>dedupe.py + normalize.py]
    X[(Earlier run CSV<br/>or Google Sheet)] -.known keys.-> D
    D --> L[limit to max_results]
    L --> E{Enricher}
    E -->|template| T[TemplateEnricher]
    E -->|AI| G[GroqEnricher<br/>RateLimiter + with_retries]
    T & G --> C[check_draft<br/>grounding.py]
    C --> O1[CSV / JSON report<br/>sinks.py + sanitize.py]
    C --> O2[Google Sheet<br/>RAW writes]
    P[run_pipeline<br/>pipeline.py] -. orchestrates .- V
    CLI[cli.py] --> P
    APP[app.py<br/>Streamlit] --> P
```

`run_pipeline` never raises for an expected failure: it returns a `PipelineReport` with counts,
notes and per-step errors, so the CLI and the dashboard can show partial results.

## Quick start

```bash
python -m venv .venv && . .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt                    # or: pip install -e ".[dashboard,ai,sheets,dotenv,dev]"
python -m lead_scraper run --city Lahore --category amenity=restaurant --out leads.csv --report report.json
streamlit run app.py                                   # http://localhost:8501, bound to localhost only
```

The CLI with the sample and CSV sources and template drafts needs only the Python standard library
(Python 3.10–3.13). After `pip install .` the same CLI is available as `lead-scraper`.

### Demo commands

```bash
python -m lead_scraper run --city Lahore --category dentist --max-results 5
python -m lead_scraper run --source sample --keyword dental --max-results 5
python -m lead_scraper run --source csv --csv my_list.csv --existing leads.csv --out new.csv
python tools/build_osm_dataset.py --input pakistan-latest.osm.pbf       # maintain the packaged OSM database
python -m lead_scraper run --enricher groq -v                          # needs GROQ_API_KEY; -v shows retries
python -m evals.grounding_eval                                         # offline guardrail evaluation
python -m benchmarks.dedupe_benchmark                                  # de-duplication quality and speed
```

`python -m lead_scraper run --help` lists every option: `--source osm|sample|csv`, `--csv PATH`,
`--keyword`, `--category`, `--city`, `--country`, `--location`, `--max-results N` (1–1000, after
de-duplication), `--enricher none|template|groq`, `--existing PATH`, `--out PATH`, `--json-out PATH`,
`--report PATH`, `--sheet`, `-v`/`-q`.
Exit status: **0** success, **1** the run reported errors (for example a failed Sheets append; the
CSV is still written), **2** bad arguments or configuration, checked before anything is fetched or
written (including an `--out`/`--report` folder that does not exist or is not writable).

## Accepted CSV headers

Headers are matched case-insensitively; spaces and punctuation count as `_` (`Company Name` =
`company_name`). Other columns are ignored.

| Field | Accepted headers |
|---|---|
| Business name (required) | `business_name`, `business`, `company`, `company_name`, `organization`, `organisation`, `organization_name`, `organisation_name`, `firm_name`, `practice_name`, `store_name`, `shop_name`, `trading_name` |
| Category | `category`, `categoryname`, `industry`, `type` |
| Website | `website`, `url`, `site`, `web` |
| Phone (the business's listed number) | `phone`, `business_phone`, `telephone`, `main_phone`, `office_phone` |
| Address | `address`, `full_address`, `location`, `business_address` |
| Rating / reviews | `rating`, `totalscore` / `reviews_count`, `reviewscount`, `reviews` |

**Never read** (reported as ignored): `name`, `full_name`, `first_name`, `last_name`, `contact`,
`contact_name`, `contact_person`, `owner`, `owner_name`, `title`, `job_title`, `position`, `role`,
`email`, `e_mail`, `email_address`, `mobile`, `cell`, `personal_phone`, `home_phone`, `direct_dial`,
`linkedin`, `twitter`, `instagram`, `facebook`, `date_of_birth` and similar (`sources.py`). A CSV with
no business-name header fails with the list above; if a `name` column really holds the business
name, rename it to `business_name`.

**Contact exports.** If a file has a column naming a person (`name`, `first_name`, `last_name`,
`full_name` and similar), it is treated as a contact export: its generic `url`, `phone` and `telephone`
columns are not read either (they usually hold the person's profile and own number), only explicit
business headers such as `website` and `business_phone`. LinkedIn member-profile URLs (`/in/`, `/pub/`)
and Facebook `profile.php` links are never accepted as a business website from any source.

## OpenStreetMap dataset

The hosted app includes a compact SQLite database derived from Geofabrik's free Pakistan OSM
regional extract. The database is built offline; the app never downloads or parses the regional
PBF during a search. City boundaries are resolved from offline OSM administrative polygons.
Missing names, addresses, websites and business phone numbers remain blank.

Each OSM record includes a clickable node/way source link. The Settings tab reports dataset build
time, latest included OSM object timestamp, coverage, available-contact counts and database size.
OSM business data and the derived SQLite database are licensed under ODbL 1.0; application code
remains MIT. See [`lead_scraper/data/OSM-DATA-LICENSE.md`](lead_scraper/data/OSM-DATA-LICENSE.md)
and [OpenStreetMap attribution](https://www.openstreetmap.org/copyright).

To rebuild from a fresh Geofabrik extract:

```powershell
curl.exe -L https://download.geofabrik.de/asia/pakistan-latest.osm.pbf -o .\pakistan-latest.osm.pbf
$expected = (curl.exe -fsSL https://download.geofabrik.de/asia/pakistan-latest.osm.pbf.md5).Split()[0]
$actual = (Get-FileHash .\pakistan-latest.osm.pbf -Algorithm MD5).Hash.ToLowerInvariant()
if ($actual -ne $expected) { throw "Geofabrik checksum mismatch" }
python -m pip install -e ".[osm-build]"
python tools/build_osm_dataset.py --input .\pakistan-latest.osm.pbf
```

The build requires `osmium` and `shapely` only for offline dataset generation; hosted searches
use Python's standard-library SQLite reader. The commands verify the downloaded extract against
Geofabrik's published MD5 sidecar before processing it. `latest` changes over time, so each refresh
is a new snapshot; retain the exact PBF and its checksum outside the repository if you need to repeat
that build. Keep the PBF out of the repository. Verify the generated database size and metadata
before publishing a refreshed snapshot.

## Configuration

All settings are optional and read from environment variables or a `.env` file (see
[`.env.example`](.env.example)). Real environment variables win over `.env`; the file never changes
the process environment. Invalid numbers stop the run with a message naming the variable.

| Variable | Default | Range | Used for |
|---|---|---|---|
| `GROQ_API_KEY` | — | — | AI drafts (`--enricher groq`). Never printed or shown |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | — | Groq model id (Groq retires models; check their list) |
| `GROQ_MIN_INTERVAL_SECONDS` | `2.5` | 0–60 | Minimum seconds between AI requests |
| `GROQ_TIMEOUT_SECONDS` | `30` | 1–120 | Timeout per AI request |
| `GROQ_MAX_DRAFTS_PER_RUN` | `50` | 1–1000 | AI budget: leads drafted per run (two requests each) |
| `SENDER_COMPANY` | `our team` | — | Named in the drafting prompt only |
| `GOOGLE_SHEETS_CREDENTIALS_PATH` | `credentials/service_account.json` | — | Service-account key file (gitignored folder) |
| `GOOGLE_SHEET_NAME` | — | — | Sheet to append to (`--sheet`, dashboard checkbox) |
| `LEAD_SCRAPER_PUBLIC_DEMO` | off | `1`/`true`/`yes`/`on` | Dashboard public demo mode: packaged OSM or optional synthetic data, template drafts only, no uploads/Sheets, up to 500 OSM results per search (25 per page) or 25 synthetic leads per run, 5 s between searches. Also read from Streamlit secrets ([deploy guide](docs/DEPLOY_STREAMLIT.md)) |

The dashboard's `.streamlit/config.toml` binds to `localhost`, turns off usage statistics, hides
tracebacks in the browser (`showErrorDetails = "none"`) and caps uploads at 5 MB. Streamlit
Community Cloud overrides some of these (it turns usage statistics on); see
[`docs/DEPLOY_STREAMLIT.md`](docs/DEPLOY_STREAMLIT.md).

## Testing

```bash
pytest                                                   # all tests, offline (fakes for Groq and Sheets)
pytest --cov=lead_scraper --cov-branch --cov-report=term-missing
ruff check . && ruff format --check .
mypy                                                     # strict for lead_scraper/, evals/, benchmarks/
```

The suite includes a headless dashboard test (`streamlit.testing.v1.AppTest`) that runs in an
empty folder with the integration variables removed, so a local `.env` is never read. CI runs the
suite on Python 3.10–3.13, plus a wheel build, `pip-audit` and a gitleaks secret scan.

- **Grounding evaluation** — [`evals/README.md`](evals/README.md): 66 hand-written synthetic
  drafts; the checker's measured draft-level precision is 0.941 and recall 0.865. No model was
  called; it measures the guardrail, not LLM quality.
- **De-duplication benchmark** — [`benchmarks/RESULTS.md`](benchmarks/RESULTS.md): pairwise
  precision 1.0 and recall 0.976 on 10,000 synthetic records with known duplicate groups, and
  thousands to tens of thousands of records per second on a laptop.

## Technical decisions and trade-offs

- **Standard-library core.** Sources, validation, de-duplication, template drafts and file output
  need no third-party package; the dashboard, Groq, Sheets and `.env` support are optional extras.
- **Conservative de-duplication.** A wrongly merged lead is lost silently, a missed duplicate is
  visible in the output, so ambiguous matches do not merge: shared hosts give no identity and
  domain/name/toll-free matches need agreeing addresses. An ordinary local phone number merges on
  its own (the same number reaches the same business). Domain handling uses a small built-in list
  of multi-part suffixes (`co.uk`, `com.au`, …) rather than the full Public Suffix List, to keep
  the core dependency-free.
- **Guardrails over trust.** The prompt forbids invented content, but the code checks every draft
  anyway and labels it; a heuristic that over-flags is preferred to one that misses.
- **One retry layer.** The SDK's own retries are off, so the rate limiter sees every request and a
  completion costs at most three requests. Non-idempotent Sheets appends are retried only on 429.
- **Synchronous dashboard.** Runs block the page (progress is shown in a status box). This keeps
  the app simple; a background worker would be needed for long AI runs.
- **No lockfile.** This is a small library-style package with optional extras across four Python
  versions. Requirements use ranges whose lower bounds were verified by running the whole test
  suite with exactly those versions; CI installs the newest allowed versions and audits them with
  `pip-audit`, and the linters and type checker are pinned exactly.

## Security summary

Secrets come from the environment or a gitignored `.env` and are never printed (`repr` included).
Spreadsheet formula injection is neutralised, including full-width and zero-width disguises. Only
static HTML is rendered in the dashboard. Prompt-injection defence is limited to treating listing
text as delimited data and checking outputs. See [`SECURITY.md`](SECURITY.md) for the full
control list and how to report a vulnerability, and
[`docs/RESPONSIBLE_USE.md`](docs/RESPONSIBLE_USE.md) for data-source rules.

## Known limitations

- The Groq and Google Sheets adapters are tested against fakes only; no keyed call was made for
  this release. The default model with `max_tokens=400` is unverified live (truncation is flagged).
- Phone keys do not understand country codes on short national numbers (`+65 6123 4567` vs
  `6123 4567`), and vanity numbers (`1-800-FLOWERS`) are dropped. Names with typos do not merge.
- The grounding checker cannot recognise invented qualitative claims that use none of its trigger
  words, and it flags some harmless number words.
- CSV input must be UTF-8 and comma-separated; Excel cp1252 or semicolon files are refused.
- In the phone column, values like `+44 20 7946 0958` are left as they are (they cannot call a
  function), but some spreadsheet apps may still treat them as arithmetic; import that column as text.
- In Google Sheets (`RAW`), the protective apostrophe is stored as a visible character.
- Earlier private versions included a Google Maps scraping adapter; it was removed and is not part
  of this project. There is no website crawling or contact discovery, by design.

## Roadmap

Per-source usage quotas · CRM export formats · optional consent/opt-out list matching ·
background runs for long AI jobs in the dashboard.

## Project layout

`lead_scraper/` — `models.py` (immutable `Lead`, validation), `sources.py`, `normalize.py`,
`dedupe.py`, `enrichment.py`, `grounding.py`, `http_policy.py`, `sanitize.py`, `sinks.py`,
`pipeline.py`, `config.py`, `cli.py`, `data/sample_businesses.csv` · `app.py` (Streamlit) ·
`tests/` · `evals/` · `benchmarks/` · `examples/` (a CLI run on the synthetic sample) ·
[`CHANGELOG.md`](CHANGELOG.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Credits and license

Developed by **Muhammad Dayan**, original developer and Founder & CEO of **Xiomics Systems LLC**.
Copyright © 2026 Muhammad Dayan. Released under the MIT License — see [`LICENSE`](LICENSE).
