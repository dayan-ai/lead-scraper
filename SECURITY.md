# Security

## Reporting a vulnerability

Use GitHub's **private vulnerability reporting** for this repository (Security → Report a
vulnerability). Please do not open a public issue for a security problem, and do not include real
personal or business data in a report. This is a small project maintained by one person; there is no
response-time guarantee.

## Design

| Concern | Control | Tested by |
|---|---|---|
| Secrets | Read from environment variables or a gitignored `.env`; never printed (`Settings.describe()` reports only whether each integration is configured) | `tests/test_cli_and_config.py` |
| Credentials on disk | `credentials/` is gitignored except `.gitkeep`; service-account JSON files are ignored everywhere | `.gitignore`, CI secret scan |
| Spreadsheet formula injection | Values starting with `= + - @` (or tab/CR) are prefixed with `'` in CSV output; Google Sheets is written with `RAW`, never `USER_ENTERED` | `tests/test_sinks.py` |
| HTML injection in the dashboard | Only static markup is rendered as HTML; all source/user values go through Streamlit's escaped widgets | code review (`app.py`) |
| Prompt injection via listing text | Listing values are placed in a delimited `<business>` block with angle brackets neutralised and are declared data, not instructions; drafts with figures are flagged | `tests/test_enrichment.py` |
| Untrusted URLs | Only `http`/`https` URLs with a plausible host are kept (`javascript:`, `data:` are dropped) | `tests/test_models.py` |
| Abuse / cost | Result counts capped; AI calls rate-limited with bounded retries honouring `Retry-After` | `tests/test_sources.py`, `tests/test_http_policy.py` |
| Least privilege (Google) | Service-account scopes: Sheets read/write and Drive **read-only** (to find the sheet by name) | code review (`sinks.py`) |
| Input size | CSV input capped at 5 MB and 10,000 rows; UTF-8 required | `tests/test_sources.py` |
| Network exposure | The dashboard binds to `localhost` by default (`.streamlit/config.toml`); usage statistics are off | configuration |

## Before using real credentials

- Create a dedicated Groq key and Google service account for this tool, with no other access.
- Share only the one target sheet with the service account.
- Keep `.env` and key files out of the repository (already ignored) and rotate them if they are ever exposed.

## Known gaps

- The Groq and Google Sheets adapters are tested against fake clients; they were not called
  live while preparing this release.
- No automated dependency scanning is configured.
