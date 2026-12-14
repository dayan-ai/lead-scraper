# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/) (0.x: minor versions may change behaviour).

## [Unreleased]

### Added

- Experimental live OpenStreetMap business search for the CLI and local dashboard (`--source osm-live`): Nominatim
  geocoding plus one rate-limited Overpass query per run on a single endpoint (`OSM_OVERPASS_URL`, default
  overpass-api.de), retried on that endpoint only.
- The public dashboard accepts an authorized CSV import, processed in memory and never stored.
- Installation from PyPI in the README (`pip install lead-scraper` and the optional extras); v0.3.0 has been on
  PyPI since 2026-12-14. Publishing instructions for maintainers are in `docs/PUBLISHING.md`.

### Changed

- The public deployment does not offer live search: it depends on shared public Overpass servers, which failed
  every request during verification. Its discovery source stays the Pakistan snapshot. Other public Overpass
  mirrors are never rotated in to work around their limits.

## [0.3.0] — 2026-12-13

### Added (business discovery)

- Real business discovery from a packaged, read-only OpenStreetMap snapshot of Pakistan (49,393 business
  records from the Geofabrik Pakistan extract, built 2026-12-13; ODbL). Search by city, OSM category or keyword;
  every lead links to its OSM object. Built reproducibly with `tools/build_osm_dataset.py`.
- Paginated OSM results in the public dashboard, a contact filter (only businesses with a phone or website), and
  full-result CSV/JSON downloads; `--json-out` in the CLI.
- Parameterised SQLite search, bounded inputs, private-network website rejection and export-path collision checks.

### Hardening

A hardening pass after an independent quality audit. Finding IDs refer to that audit.

### Security (post-review)

- Contact exports: when a CSV has a person-name column, its generic `url`/`phone`/`telephone` columns are no longer read, and LinkedIn member-profile and Facebook `profile.php` URLs are never accepted as a business website (final-review finding NF-1; the behaviour also existed in 0.2.0).

### Changed (behaviour)
- CSV business names are read only from explicit business headers; `name` and `title` are treated
  as personal data and reported as ignored. A CSV with no business-name column is refused with the
  accepted headers listed (LS-H1, LS-L9).
- De-duplication no longer merges unrelated businesses on shared hosts (short links, map links,
  social networks, marketplaces, directories, site builders) and merges on domain, name or a
  toll-free number only when the addresses agree, so chain branches stay separate (LS-H2).
- Hosts, phones and names are normalised more thoroughly: registrable domain, IDNA, trailing dot,
  `m.`/`www.`, phone extensions, 7–9 digit numbers, NFKC and Unicode-aware names (LS-M7).
- `max_results` is applied after de-duplication (LS-L6).
- Leads from any source are re-validated with the CSV ingestion rules (LS-M6).
- **Breaking for existing Google Sheets:** a `Review Flags` column was added before `Status`. Use a
  new sheet or tab, or insert the column.
- Invalid numeric settings now stop the run with an error instead of being replaced (LS-L4).
- `plotly` is no longer a dependency (the dashboard uses `st.bar_chart`).

### Added
- Dashboard public demo mode for Streamlit Community Cloud (`LEAD_SCRAPER_PUBLIC_DEMO=1`, as an
  environment variable or a Streamlit secret): synthetic sample only (no upload), template drafts
  only, no Google Sheets, at most 25 new leads per run and a 5 s pause between runs per session;
  integration variables are ignored. Off by default. Deployment guide: `docs/DEPLOY_STREAMLIT.md`.
- Draft grounding checks (`grounding.py`): figures, links, e-mail addresses, phone numbers and
  claims not in the lead's record, and truncation; a `review_flags` field and report counts (LS-M5).
- Offline evaluation of the grounding checker on 66 labelled synthetic drafts (`evals/`).
- AI budget `GROQ_MAX_DRAFTS_PER_RUN`, a stop after 3 failed leads in a row, and
  `GROQ_TIMEOUT_SECONDS` (LS-L8, LS-M3).
- A synthetic de-duplication benchmark with known duplicate groups (`benchmarks/`).
- CLI `-v`/`-q` logging (LS-L11); the report's `input_truncated`, `over_limit`, `not_drafted` and
  `review_flagged` fields.
- mypy (strict) and a pip-audit job, a wheel-build job, and SHA-pinned actions in CI (LS-M10, LS-M11).
- `CHANGELOG.md`, `CONTRIBUTING.md`.

### Fixed
- An unparseable CSV (for example a huge field) is a clear source error naming the row; the
  10,000-row cap is reported instead of silent; `--out`/`--report` folders are checked before the
  run; a `.env` without python-dotenv no longer crashes (LS-M1, LS-M2).
- The Groq client is built with `max_retries=0` and a timeout, so there is one retry layer; SDK,
  httpx and requests timeouts are retried; a long `Retry-After` is never cut short (LS-M3).
- Template drafts match categories on whole words, and the city parser skips suite, state, postcode
  and country parts (LS-M9).
- Exported rows carry a short error code, not raw exception text (LS-L3).
- `Settings` no longer shows the API key in `repr` (LS-L2).
- Formula neutralisation sees through full-width and zero-width disguises, keeps `+` phone numbers
  intact and removes only its own apostrophe on read-back (LS-L5).
- A Sheets append is not retried after a timeout or 5xx, which could duplicate rows (LS-L7).
- Bidi override/isolate and C1 control characters are stripped from text (LS-L12).
- Dashboard: review flags visible in the table, Sheet summary loaded on request only, progress in a
  collapsible status box, Streamlit `showErrorDetails = "none"` and a 5 MB upload cap (LS-M8, LS-L10).
- Documentation corrected to match the code (LS-M4); the title now says "authorized-source lead
  pipeline" and "no web scraper included" (LS-M12).
- Tests no longer leak environment variables, and the dashboard test never reads a real `.env` (LS-L1).

## [0.2.0] — 2026-12-11

Initial public release: synthetic sample and CSV sources, validation, de-duplication against a
batch and earlier runs, template and Groq drafts with figure flagging, CSV/JSON/Google Sheets
output with formula neutralisation, a Streamlit dashboard and an offline test suite.

[Unreleased]: https://github.com/dayan-ai/lead-scraper/compare/main...HEAD
[0.2.0]: https://github.com/dayan-ai/lead-scraper/tree/main
