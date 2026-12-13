# Deploying the public demo on Streamlit Community Cloud

The dashboard has an opt-in **public demo mode** for a shared, public instance such as
[Streamlit Community Cloud](https://streamlit.io/cloud) (free). It is switched on by one setting,
`LEAD_SCRAPER_PUBLIC_DEMO = "1"`. The demo uses a packaged, read-only Pakistan OSM database. Search
does not call public geocoding/Overpass services and never downloads or parses the regional extract.

## What the demo does and does not do

| | Public demo | Local app (default) |
|---|---|---|
| Source | Packaged OpenStreetMap Pakistan SQLite dataset or optional synthetic sample; there is no upload widget | Packaged OSM database, optional synthetic sample, or an authorized CSV |
| Drafts | **Template drafts only** (no AI calls). Groq is hidden and refused even if a key is present on the host | Template, Groq or none |
| Google Sheets | Hidden and refused (no tab, no checkbox, no sink) | Optional |
| Results | Up to **500** deduplicated OSM matches per search, shown in pages of at most **25**; synthetic sample remains capped at 25 leads per run | Up to 100 |
| Rate limit | One search every **5 s** per browser session | None |
| Storage | OSM snapshot is read-only. Results live only in the browser session; CSV and JSON downloads are built in memory | Same, plus optional Sheets export |

Kept in the demo: genuine OSM records with source links, validation, normalisation,
de-duplication, an optional phone-or-website filter, coordinate-only name warnings, template
drafts with grounding flags (**Review / data flags** column), bounded result pagination, run metrics,
rejected/duplicate views, CSV and JSON downloads, and dataset attribution/freshness/coverage.

The limits are enforced on the server, in `app.py` and `lead_scraper/config.py`. They do not rely on
hiding widgets. In demo mode `load_settings()` ignores every integration variable (`GROQ_*`,
`GOOGLE_*`, `SENDER_COMPANY`), so a key or sheet that happens to be configured on the host cannot be
used. The 5-second pause applies per browser session and is a courtesy limit: a visitor who opens a
new session starts a new one. Community Cloud's own resource limits are the real backstop.

## Deploy steps

**Do not replace the current deployment** until the packaged database and hosted searches have been
verified and the user gives consolidated approval. A local compatibility check alone does not
authorize deployment.

You need a GitHub account with access to `dayan-ai/lead-scraper`. Deploying is free and needs no
API keys.

1. Go to [share.streamlit.io](https://share.streamlit.io) and **sign in with GitHub**.
2. When asked, **authorize Streamlit** to access your GitHub repositories, including
   `dayan-ai/lead-scraper`. The repository can be public or private. The app itself is public
   unless you restrict it in the app's sharing settings.
3. Click **Create app** (or **New app**). Choose to deploy from an existing GitHub repository.
4. Fill in:
   - **Repository:** `dayan-ai/lead-scraper`
   - **Branch:** `main`. This assumes the public-demo work has been merged into `main`; until then,
     pick the branch that contains it.
   - **Main file path:** `app.py`
   - **App URL:** choose a subdomain (optional).
5. Open **Advanced settings**:
   - **Python version:** `3.12`. CI tests 3.10–3.13. Community Cloud defaults to its newest Python,
     which this project may not have been tested on. To change the version later you have to
     redeploy; see Community Cloud's "Upgrade Python" page.
   - **Secrets:** paste exactly this, and nothing else:

     ```toml
     LEAD_SCRAPER_PUBLIC_DEMO = "1"
     ```

     **Do not add API keys, a Groq key, Google credentials or a sheet name.** The demo ignores them
     anyway, but they should never sit on a public instance.
6. Click **Save**, then **Deploy**. The first build installs `requirements.txt` and takes a few
   minutes.
7. Check the deployed app. The blue banner should read *"Public demo · OpenStreetMap live search or
   packaged snapshot · template drafts only · no web scraping"*. The sidebar should offer live OSM search,
   the OSM Pakistan snapshot, CSV import and the optional synthetic sample, and the tabs should be **Results** and **Settings**. If the banner is
   missing, the secret was not applied: fix it under the app's **Settings → Secrets** and reboot
   the app.

### How the setting reaches the app

Community Cloud stores the Secrets box as a `secrets.toml` file. Streamlit exposes it through
`st.secrets` and also copies root-level keys into environment variables. The app checks both: the
`LEAD_SCRAPER_PUBLIC_DEMO` environment variable (read by `load_settings()`) and `st.secrets`
(read in `app.py`, which tolerates a missing secrets file). Either one switches the demo on. Values
`1`, `true`, `yes` and `on` count as on.

To try the demo locally:

```bash
LEAD_SCRAPER_PUBLIC_DEMO=1 streamlit run app.py          # macOS / Linux
$env:LEAD_SCRAPER_PUBLIC_DEMO = "1"; streamlit run app.py # Windows PowerShell
```

## Packaging notes

- **Entrypoint:** `app.py` at the repository root. Community Cloud runs `streamlit run` from the
  root, so `import lead_scraper` and the packaged database (`lead_scraper/data/osm_pakistan.sqlite`)
  resolve without installing the package.
- **Dependencies:** Community Cloud uses `requirements.txt`. It includes `streamlit` and `pandas`
  for the dashboard plus optional integrations. The OSM database is read with Python's standard
  library `sqlite3`; `osmium` and `shapely` are build-only dependencies and are not installed on
  the hosted app.
- **`.streamlit/config.toml`:**
  - `server.address = "localhost"` keeps local runs reachable only from your own machine. Community
    Cloud's manager process health-checks the app at `http://localhost:8501/healthz` from inside
    the same container, so a localhost binding should work there as well. Do not set
    `server.port`: Community Cloud expects 8501. The official
    [Community Cloud limitations page](https://docs.streamlit.io/deploy/streamlit-community-cloud/status) lists the
    options Cloud overrides (`client.showErrorDetails`, `runner.fastReruns`, `server.runOnSave`,
    `server.enableXsrfProtection`, `browser.gatherUsageStats`); `server.address` is not among them, and the docs
    do not say how Cloud's proxy reaches the app. **So the binding is confirmed only by the first deploy** (step 7
    checks it).
    If the app never becomes healthy and the logs show it listening only on `localhost`, remove the
    `address` line on the deployed branch, and run locally with
    `streamlit run app.py --server.address localhost`.
  - `headless = true` and `maxUploadSize = 5` are harmless on Community Cloud.
  - Community Cloud overrides some settings regardless of this file: `client.showErrorDetails = false`,
    `runner.fastReruns = true`, `server.runOnSave = true`, `server.enableXsrfProtection = false` and
    `browser.gatherUsageStats = true`. So **on Community Cloud, Streamlit's own usage statistics
    are on** even though this repository sets `gatherUsageStats = false`. This project adds no
    analytics of its own. Locally the file's values apply.
  - Do not commit `.streamlit/secrets.toml`. It is gitignored.

## Resource notes

- Community Cloud is free and the demo is **public**: anyone with the link can use it. The app is
  built from GitHub, so pushing to the deployed branch updates it.
- Apps with **no traffic for 12 hours go to sleep**. A visitor wakes the app with the
  *"Yes, get this app back up!"* button, which takes a short while.
- Resources are shared and limited. Community Cloud documents roughly up to 2 CPU cores and
  2.7 GB of memory per app, and says these limits can change. A demo run on the 22-row synthetic
  sample with template drafts takes well under a second and holds a few kilobytes per session.
- OSM searches make no outbound network calls: no Nominatim, Overpass, scraping, or PBF downloads.
  Refreshes are an offline maintainer task; verify the new database's size, freshness and hosted
  build before publishing it.

## Hosted demo link

After the first successful deploy, add the app's URL to the **Hosted demo** note in the README.
