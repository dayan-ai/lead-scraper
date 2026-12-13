"""Streamlit dashboard for Lead Scraper -- OpenStreetMap business discovery.

    streamlit run app.py

Defaults to the packaged Pakistan OpenStreetMap snapshot and offline template
drafts, so discovery needs no accounts, API keys, or live external requests.
AI drafts and Google Sheets appear only when configured in .env.

Runs are synchronous: the page waits while a run is in progress (with AI drafts,
about two paced requests per lead). Progress is shown in a collapsible status
box. The Google Sheet is read only when you press "Load sheet summary".

Only static markup is rendered as HTML; every value that comes from a data
source or the user is shown through Streamlit's text widgets (escaped).

Public demo mode (LEAD_SCRAPER_PUBLIC_DEMO=1 as an environment variable or a
Streamlit secret) searches the packaged, read-only OSM snapshot or optional
synthetic sample. It uses template drafts only, no uploads or Google Sheets,
a smaller run size and a per-session pause between runs.
"""

from __future__ import annotations

import json
import logging
import math
import time

import pandas as pd
import streamlit as st

from lead_scraper import __version__
from lead_scraper.config import PUBLIC_DEMO_ENV, Settings, SettingsError, is_enabled, load_settings
from lead_scraper.dedupe import keys_for_existing
from lead_scraper.enrichment import Enricher, GroqEnricher, TemplateEnricher
from lead_scraper.models import Lead
from lead_scraper.osm_data import MAX_SEARCH_TERM_LENGTH, OsmDatabaseSource, database_summary
from lead_scraper.osm_live import OsmLiveSource
from lead_scraper.pipeline import PipelineReport, run_pipeline
from lead_scraper.sinks import GoogleSheetSink, SinkError, leads_to_csv, leads_to_json
from lead_scraper.sources import MAX_CSV_ROWS, CsvSource, LeadSource, SampleSource, SearchQuery, SourceError

logger = logging.getLogger("lead_scraper.app")
TITLE = "Lead Scraper — OpenStreetMap business discovery"
RESULT_COLUMNS = {
    "business_name": "Business",
    "review_flags": "Review flags",
    "category": "Category",
    "website": "Website",
    "phone": "Phone",
    "address": "Address",
    "source_ref": "Source reference",
    "rating": "Rating",
    "icebreaker": "Opening line (draft)",
    "ai_use_case": "Automation idea (draft)",
    "status": "Status",
}
SOURCE_LABELS = {
    "osm_live": "OpenStreetMap live search (worldwide)",
    "osm": "OpenStreetMap Pakistan (offline dataset)",
    "csv": "Import an authorized CSV",
    "sample": "Synthetic sample (optional)",
}
ENRICHER_LABELS = {"template": "Template drafts (no AI)", "groq": "AI drafts via Groq", "none": "No drafts"}
DEMO_BANNER = "Public demo · packaged OpenStreetMap data · template drafts only · no external search calls"

st.set_page_config(page_title=TITLE, page_icon="⚡", layout="wide", initial_sidebar_state="expanded")

# Static styling only.
st.markdown(
    """
<style>
  .stApp { background: linear-gradient(135deg, #0a0a0f 0%, #0d1117 50%, #0a0f1a 100%); }
  section[data-testid="stSidebar"] { background: linear-gradient(180deg, #0d1117 0%, #161b22 100%);
      border-right: 1px solid rgba(56, 189, 248, 0.1); }
  div[data-testid="stMetric"] { background: rgba(15,23,42,0.85); border: 1px solid rgba(56,189,248,0.15);
      border-radius: 14px; padding: 16px 20px; }
  div[data-testid="stMetric"] label { color: #94a3b8 !important; text-transform: uppercase; letter-spacing: .05em; }
  .banner { border: 1px solid rgba(56,189,248,0.15); border-radius: 18px; padding: 24px 32px; margin-bottom: 20px;
      background: linear-gradient(135deg, rgba(14,165,233,0.08), rgba(99,102,241,0.08)); }
  .banner h1 { margin: 0; font-size: 1.7rem; color: #e2e8f0; }
  .banner p { margin: 6px 0 0 0; color: #94a3b8; }
  #MainMenu, footer { visibility: hidden; }
</style>
<div class="banner">
  <h1>⚡ Lead Scraper — OpenStreetMap business discovery</h1>
  <p>Search a local OSM snapshot → validate → de-duplicate → optional outreach drafts → CSV / JSON.
     No web scraping or live third-party search calls.</p>
</div>
""",
    unsafe_allow_html=True,
)


def public_demo_secret() -> bool:
    """True when the Streamlit secrets (Community Cloud's Secrets box) switch the public demo on."""
    try:
        return is_enabled(st.secrets.get(PUBLIC_DEMO_ENV))
    except FileNotFoundError:  # no secrets.toml, the normal local case (Streamlit raises a subclass of it)
        return False


try:
    settings: Settings = load_settings(public_demo=public_demo_secret())
except SettingsError as exc:
    st.error(f"Configuration error: {exc}")
    st.stop()
DEMO = settings.public_demo
if DEMO:
    st.info(DEMO_BANNER)

# ── Sidebar ─────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Run")
    source_options = list(SOURCE_LABELS)
    source_key = str(st.radio("Source", source_options, format_func=lambda key: SOURCE_LABELS[key]))
    upload = st.file_uploader("CSV file", type=["csv"]) if source_key == "csv" else None
    category = st.text_input("Category", placeholder="e.g. amenity=restaurant, dentist", max_chars=MAX_SEARCH_TERM_LENGTH)
    keyword = st.text_input("Business type / keyword", placeholder="e.g. dentist, restaurant", max_chars=MAX_SEARCH_TERM_LENGTH)
    city = st.text_input("City", placeholder="e.g. Lahore", max_chars=MAX_SEARCH_TERM_LENGTH)
    country = st.text_input(
        "Country",
        value="Pakistan" if source_key == "osm" else "",
        key=f"country_{source_key}",
        placeholder="e.g. Pakistan",
        max_chars=MAX_SEARCH_TERM_LENGTH,
    )
    cap = settings.max_results_cap
    max_results = st.slider("Max new leads", 5, cap, min(25, cap), 5, help="Counted after duplicates are removed.")
    enricher_options = ["template"] if DEMO else list(ENRICHER_LABELS)
    enricher_key = str(st.selectbox("Outreach drafts", enricher_options, format_func=lambda key: ENRICHER_LABELS[key]))
    if enricher_key == "groq" and not settings.groq_ready:
        st.warning("Set GROQ_API_KEY to enable AI drafts.")
    if enricher_key == "groq" and settings.groq_ready:
        st.caption(f"AI budget: up to {settings.groq_max_drafts} leads per run, two requests each.")
    if DEMO:
        use_sheet = False
        st.caption(
            f"Public demo limits: up to {cap} new leads per run and one run every "
            f"{settings.run_cooldown_seconds:g} s. AI drafts and Google Sheets are off; an uploaded CSV is processed in memory "
            "and never stored."
        )
    else:
        use_sheet = st.checkbox("Skip leads already in my Google Sheet and append new ones", disabled=not settings.sheets_ready)
    run_clicked = st.button("Run pipeline", type="primary", width="stretch")
    st.caption(f"v{__version__} · OpenStreetMap live search or local snapshot · see docs/RESPONSIBLE_USE.md")


def build_source() -> LeadSource:
    if source_key == "osm_live":
        return OsmLiveSource()
    if source_key == "osm":
        return OsmDatabaseSource()
    if source_key == "sample":
        return SampleSource()
    if upload is None:
        raise ValueError("Choose a CSV file first.")
    return CsvSource(text=upload.getvalue(), label=upload.name)


def build_enricher() -> Enricher | None:
    if enricher_key == "template":
        return TemplateEnricher()
    if DEMO:  # no AI calls (and no other enrichers) on a public instance
        raise ValueError("The public demo uses template drafts only.")
    if enricher_key != "groq":
        return None
    if not settings.groq_ready:
        raise ValueError("GROQ_API_KEY is not set.")
    return GroqEnricher(
        settings.groq_api_key,
        model=settings.groq_model,
        sender_company=settings.sender_company,
        min_interval=settings.groq_min_interval,
        timeout=settings.groq_timeout,
        max_drafts=settings.groq_max_drafts,
    )


def open_sheet() -> GoogleSheetSink:
    if DEMO:
        raise SinkError("Google Sheets is disabled in the public demo.")
    return GoogleSheetSink.open(settings.google_credentials_path, settings.google_sheet_name)


def cooldown_left() -> float:
    """Seconds this session must still wait before another run (0 outside the public demo)."""
    finished: float | None = st.session_state.get("last_run_finished")
    if finished is None:
        return 0.0
    return max(0.0, settings.run_cooldown_seconds - (time.monotonic() - finished))


def run() -> PipelineReport | None:
    with st.status("Running the pipeline…", expanded=True) as status:
        log = st.empty()
        lines: list[str] = []

        def progress(message: str) -> None:
            lines.append(message)
            log.code("\n".join(lines[-12:]), language=None)  # plain text, never HTML

        try:
            query = SearchQuery(
                keyword=keyword,
                category=category,
                city=city,
                country=country,
                max_results=min(max_results, settings.max_results_cap),
            )
            source, enricher = build_source(), build_enricher()
            sink: GoogleSheetSink | None = None
            existing: list[Lead] = []
            if use_sheet:
                sink = open_sheet()
                sink.ensure_header()
                existing = sink.existing_leads()
        except (ValueError, SinkError) as exc:
            status.update(label="Run not started", state="error", expanded=False)
            st.error(str(exc))
            return None
        report = run_pipeline(
            source, query, enricher=enricher, existing_keys=keys_for_existing(existing), sink=sink, on_progress=progress
        )
        label = f"Run finished: {len(report.leads)} new lead(s)" + ("" if report.ok else " with errors")
        status.update(label=label, state="complete" if report.ok else "error", expanded=False)
    return report


def show_report(report: PipelineReport) -> None:
    figures = [
        ("Fetched", report.fetched),
        ("Rejected", len(report.rejected)),
        ("Duplicates", len(report.duplicates)),
        ("New leads", len(report.leads)),
        ("Drafted", report.enriched),
        ("Flagged for review", report.review_flagged),
    ]
    for col, (label, value) in zip(st.columns(len(figures)), figures, strict=True):
        col.metric(label, value)
    if report.input_truncated:
        if report.source in {"csv", "sample (synthetic)"}:
            st.warning(f"The input has more than {MAX_CSV_ROWS:,} data rows; only the first {MAX_CSV_ROWS:,} were read.")
        else:
            st.warning("The source result limit was reached; narrow the city, category, or keyword.")
    for error in report.errors:
        st.error(error)
    for note in report.notes:
        st.caption(f"Note: {note}")
    if report.leads:
        if report.review_flagged:
            st.warning("Some drafts contain content not found in the listing (see **Review flags**). Check them before use.")
        columns = dict(RESULT_COLUMNS)
        is_osm = report.source.startswith("OpenStreetMap")
        if is_osm:
            columns["source_ref"] = "OpenStreetMap source"
        frame = pd.DataFrame([lead.to_row() for lead in report.leads])[list(columns)].rename(columns=columns)
        frame["Review flags"] = frame["Review flags"].map(lambda flags: f"⚠ {flags}" if flags else "")
        column_config = {"Website": st.column_config.LinkColumn("Website")}
        if is_osm:
            column_config["OpenStreetMap source"] = st.column_config.LinkColumn("OpenStreetMap source")
        st.dataframe(
            frame,
            width="stretch",
            hide_index=True,
            column_config=column_config,
        )
        st.download_button("Download CSV", leads_to_csv(report.leads), "leads.csv", "text/csv")
        st.download_button("Download leads (JSON)", leads_to_json(report.leads), "leads.json", "application/json")
        st.download_button(
            "Download run report (JSON)", json.dumps(report.summary(), indent=2, default=str), "report.json", "application/json"
        )
    elif report.ok and report.fetched == 0:
        st.info("No source-backed businesses matched this search. No synthetic results are substituted.")
    with st.expander(f"Rejected records ({len(report.rejected)})"):
        st.dataframe(pd.DataFrame(report.rejected), width="stretch", hide_index=True)
    with st.expander(f"Duplicates skipped ({len(report.duplicates)})"):
        st.dataframe(pd.DataFrame(report.duplicates), width="stretch", hide_index=True)


def load_sheet_counts() -> dict[str, int] | None:
    try:
        return open_sheet().status_counts()
    except SinkError as exc:
        st.error(str(exc))
    except Exception:  # noqa: BLE001 -- show a short message; the details go to the log
        logger.warning("loading the sheet summary failed", exc_info=True)
        st.error("Could not read the Google Sheet; see the log for details.")
    return None


tabs = st.tabs(["Results", "Settings"] if DEMO else ["Results", "Google Sheet", "Settings"])
tab_run, tab_settings = tabs[0], tabs[-1]

with tab_run:
    if run_clicked and (wait := cooldown_left()) > 0:
        st.warning(f"Public demo: please wait {math.ceil(wait)} s before the next run.")
    elif run_clicked:
        st.session_state["report"] = run()
        st.session_state["last_run_finished"] = time.monotonic()
    current: PipelineReport | None = st.session_state.get("report")
    if current is None:
        st.info("Choose OpenStreetMap Pakistan and enter a city, category, or keyword to search real listings.")
    else:
        show_report(current)

if not DEMO:
    with tabs[1]:
        if not settings.sheets_ready:
            st.info("Google Sheets is not configured (GOOGLE_SHEET_NAME and a service-account credentials file).")
        else:
            if st.button("Load sheet summary"):  # an explicit action: the Sheets API is not called on every rerun
                st.session_state["sheet_counts"] = load_sheet_counts()
            counts: dict[str, int] | None = st.session_state.get("sheet_counts")
            if counts:
                st.bar_chart(pd.Series(counts, name="Leads"))
                st.dataframe(pd.DataFrame(counts.items(), columns=["Status", "Leads"]), hide_index=True)
            elif counts is not None:
                st.info("The sheet has no leads yet.")

with tab_settings:
    st.subheader("Integrations")
    st.table(pd.DataFrame(settings.describe().items(), columns=["Integration", "Status"]))
    try:
        osm_metadata = database_summary()
        st.subheader("OpenStreetMap dataset")
        st.caption(
            f"Coverage: {osm_metadata.get('coverage', 'unknown')} · built: {osm_metadata.get('built_at', 'unknown')} · "
            f"latest included OSM object timestamp: {osm_metadata.get('latest_object_timestamp', 'unknown')}"
        )
        st.caption(
            f"{osm_metadata.get('business_records', '0')} business records · "
            f"{osm_metadata.get('records_with_city', '0')} have city assignment · "
            f"{osm_metadata.get('records_with_website', '0')} have a website · "
            f"{osm_metadata.get('records_with_phone', '0')} have a business phone · "
            f"{int(osm_metadata.get('database_size_bytes', '0')) / (1024 * 1024):.1f} MiB database."
        )
        st.caption(
            "Coverage reflects mapped OpenStreetMap objects and tags; sparse city/address/contact data may produce "
            "fewer results. Blank fields mean the source did not provide that value."
        )
        st.markdown(
            "© OpenStreetMap contributors · Database available under the "
            "[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) · "
            "[Attribution and data terms](https://www.openstreetmap.org/copyright)."
        )
    except SourceError as exc:
        st.error(str(exc))
    if DEMO:
        st.markdown(
            "- **Public demo:** packaged OpenStreetMap data or the optional synthetic sample; template drafts only "
            "(no AI calls), no uploads and no Google Sheets. Search uses the read-only local database with no external "
            "requests. Results live only in this browser session; downloads are generated in memory.\n"
            f"- Limits: up to {settings.max_results_cap} new leads per run and one run every "
            f"{settings.run_cooldown_seconds:g} s per session.\n"
            "- To import your own authorized CSV or use AI drafts or Google Sheets, run the app locally (see the README)."
        )
    st.markdown(
        "- Secrets are read from `.env` / environment variables and are never displayed.\n"
        "- Only business-level fields are read; columns with personal names, job titles, e-mail addresses, "
        "personal phones and social profiles are ignored.\n"
        "- Drafts are labelled as drafts. Figures, links, contact details and claims that are not in the "
        "listing are flagged in **Review flags**.\n"
        "- Runs are synchronous; with AI drafts each lead takes two paced requests.\n"
        "- OSM business data and the derived search database are ODbL; application code remains MIT.\n"
        "- Read **docs/RESPONSIBLE_USE.md** before adding any data source."
    )
