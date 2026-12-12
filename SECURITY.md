# Security

## Reporting a vulnerability

Use GitHub's **private vulnerability reporting** for this repository (Security → Report a
vulnerability). Please do not open a public issue for a security problem, and do not include real
personal or business data in a report. This is a small project maintained by one person; there is no
response-time guarantee.

## Design

| Concern | Control | Tested by |
|---|---|---|
| Secrets | Read from environment variables or a gitignored `.env` (read without changing the process environment); never printed: `Settings.describe()` reports only whether each integration is configured and `repr(Settings)` leaves the API key out | `tests/test_cli_and_config.py` |
| Credentials on disk | `credentials/` is gitignored except `.gitkeep`; service-account JSON files are ignored everywhere | `.gitignore`, CI secret scan (gitleaks) |
| Personal data | The business name is read only from explicit business-name headers; columns that usually hold personal data (names, job titles, e-mail, personal phones, profiles) are never read and are reported | `tests/test_sources.py` |
| Spreadsheet formula injection | CSV and Google Sheets values that start with `= + - @`, tab, CR or LF — also after NFKC normalisation and ignoring leading spaces, zero-width and bidi characters — get a `'` prefix. Exception: phone-column values made only of `+`, digits and separators. Sheets is written with `RAW`, never `USER_ENTERED`. The JSON run report keeps raw values and is not meant to be opened as a spreadsheet | `tests/test_sinks.py` |
| Untrusted values from any source | Every lead is re-validated in the pipeline: `http`/`https` URLs only, length caps, C0/C1 control and bidi override characters stripped, ratings/counts range-checked | `tests/test_models.py`, `tests/test_pipeline.py` |
| HTML injection in the dashboard | Only static markup is rendered as HTML; all source/user values go through Streamlit's escaped widgets | code review (`app.py`) |
| Prompt injection via listing text | Listing values are placed in a delimited `<business>` block with angle brackets neutralised and declared data, not instructions. Outputs are checked: figures, links, e-mail addresses, phone numbers and claims not in the record, and truncation, are flagged for review. This is hygiene, not a guarantee | `tests/test_enrichment.py`, `tests/test_grounding.py`, `evals/` |
| Abuse / cost | Result counts capped; AI calls paced, with one bounded retry layer (SDK retries off) that honours `Retry-After` and never retries earlier than asked; a per-run AI budget and a stop after 3 failed leads in a row; Sheets appends are not retried after errors that may have been applied | `tests/test_http_policy.py`, `tests/test_enrichment.py`, `tests/test_sinks.py` |
| Least privilege (Google) | Service-account scopes: Sheets read/write and Drive **read-only** (to find the sheet by name) | code review (`sinks.py`) |
| Input size | CSV input capped at 5 MB and 10,000 data rows (a larger input is reported as truncated); UTF-8 required; unparseable CSV is a clear error | `tests/test_sources.py` |
| Error details | Exported rows carry short error codes, not exception text; details go to the local log. The dashboard hides tracebacks (`client.showErrorDetails = "none"`) | `tests/test_enrichment.py`, configuration |
| Network exposure | The dashboard binds to `localhost` (`.streamlit/config.toml`), usage statistics are off, uploads are capped at 5 MB | configuration |
| Supply chain | CI pins GitHub Actions to commit SHAs, pins ruff and mypy, and runs `pip-audit` on the requirements | `.github/workflows/ci.yml` |

## Before using real credentials

- Create a dedicated Groq key and Google service account for this tool, with no other access.
- Share only the one target sheet with the service account.
- Keep `.env` and key files out of the repository (already ignored) and rotate them if they are ever exposed.

## Known gaps

- The Groq and Google Sheets adapters are tested against fake clients; they were not called
  live while preparing this release.
- Dependency versions are ranges (no lockfile); `pip-audit` in CI checks the versions resolved on
  each run, so a newly disclosed vulnerability can make CI fail without a code change.
- In Google Sheets the protective apostrophe is stored as a visible character (inferred from the
  `RAW` input mode; not verified against the live API).
