# Contributing

Thanks for your interest. This is a small project maintained by one person; issues and focused
pull requests are welcome.

## Ground rules

- **No scraping.** Do not add sources that scrape websites or map services, bypass CAPTCHAs or
  log-ins, or collect personal data (names of people, personal e-mail addresses or phones, social
  profiles). New sources must use data whose terms permit this use — see
  [`docs/RESPONSIBLE_USE.md`](docs/RESPONSIBLE_USE.md).
- **No real data** in issues, tests or fixtures: use fictional names, `.example` domains and
  555-01xx phone numbers.
- **No live API calls in tests.** Use the existing fakes for Groq and Google Sheets.

## Development

```bash
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
pytest --cov=lead_scraper --cov-branch
ruff check . && ruff format --check . && mypy
python -m evals.grounding_eval                   # if you change grounding.py
python -m benchmarks.dedupe_benchmark            # if you change dedupe.py / normalize.py
```

Every behaviour change needs a test that fails without it. Keep functions small, keep `Lead`
immutable (return new objects), and update `CHANGELOG.md` under *Unreleased*.

## Dependencies

There is no lockfile: requirement ranges have lower bounds that were verified by running the full
suite with exactly those versions in a fresh virtual environment. If you raise or lower a bound,
repeat that check (for example `pip install "streamlit==1.49.0" ...` and `pytest`) and say so in
the pull request. ruff and mypy are pinned exactly.

## Commits

Use [Conventional Commits](https://www.conventionalcommits.org/) (`fix(dedupe): ...`,
`feat(cli): ...`, `docs: ...`).
