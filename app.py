"""Streamlit dashboard for the lead scraper.

    streamlit run app.py

Defaults to the bundled SYNTHETIC sample and offline template drafts, so it
runs with no accounts and no API keys. Live sources and AI drafts appear only
when configured in .env (see .env.example and docs/RESPONSIBLE_USE.md).

Only static markup is rendered as HTML; every value that comes from a data
source or the user is shown through Streamlit's text widgets (escaped).
"""

from __future__ import annotations

import json

import pandas as pd
import plotly.express as px
import streamlit as st

from lead_scraper import __version__
from lead_scraper.config import MAX_RESULTS_CAP, load_settings
from lead_scraper.dedupe import keys_for_existing
from lead_scraper.enrichment import GroqEnricher, TemplateEnricher
from lead_scraper.pipeline import PipelineReport, run_pipeline
from lead_scraper.sinks import GoogleSheetSink, SinkError, leads_to_csv
from lead_scraper.sources import CsvSource, SampleSource, SearchQuery

st.set_page_config(page_title="Lead Scraper", page_icon="⚡", layout="wide", initial_sidebar_state="expanded")

# Static styling only (the original dashboard's dark theme, trimmed).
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
  <h1>⚡ Lead Scraper</h1>
  <p>Authorized sources → validate → de-duplicate → optional outreach drafts → CSV / Google Sheets.
     Drafts are for a person to review; nothing here sends messages.</p>
</div>
""",
    unsafe_allow_html=True,
)

settings = load_settings()

SOURCE_LABELS = {
    "sample": "Synthetic sample (offline)",
    "csv": "Upload a CSV you are allowed to use",
}
ENRICHER_LABELS = {"template": "Template drafts (no AI)", "groq": "AI drafts via Groq", "none": "No drafts"}

# ── Sidebar ─────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Run")
    source_key = st.radio("Source", list(SOURCE_LABELS), format_func=SOURCE_LABELS.get)
    upload = st.file_uploader("CSV file", type=["csv"]) if source_key == "csv" else None
    keyword = st.text_input("Business type / keyword", placeholder="e.g. dentist, restaurant")
    location = st.text_input("Location contains", placeholder="e.g. Austin")
    max_results = st.slider("Max results", 5, MAX_RESULTS_CAP, 25, 5)
    enricher_key = st.selectbox("Outreach drafts", list(ENRICHER_LABELS), format_func=ENRICHER_LABELS.get)
    if enricher_key == "groq" and not settings.groq_ready:
        st.warning("Set GROQ_API_KEY to enable AI drafts.")
    use_sheet = st.checkbox("Skip leads already in my Google Sheet and append new ones", disabled=not settings.sheets_ready)
    run_clicked = st.button("Run pipeline", type="primary", width="stretch")
    st.caption(f"v{__version__} · synthetic demo data · see docs/RESPONSIBLE_USE.md")


def build_source():
    if source_key == "sample":
        return SampleSource()
    if upload is None:
        raise ValueError("Choose a CSV file first.")
    return CsvSource(text=upload.getvalue(), label=upload.name)


def build_enricher():
    if enricher_key == "template":
        return TemplateEnricher()
    if enricher_key == "groq":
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
    return None


def run() -> PipelineReport | None:
    log = st.empty()
    lines: list[str] = []

    def progress(message: str) -> None:
        lines.append(message)
        log.code("\n".join(lines[-12:]), language=None)  # plain text, never HTML

    try:
        query = SearchQuery(keyword=keyword, location=location, max_results=max_results)
        source, enricher = build_source(), build_enricher()
        sink, existing = None, []
        if use_sheet:
            sink = GoogleSheetSink.open(settings.google_credentials_path, settings.google_sheet_name)
            sink.ensure_header()
            existing = sink.existing_leads()
    except (ValueError, SinkError) as exc:
        st.error(str(exc))
        return None
    return run_pipeline(
        source, query, enricher=enricher, existing_keys=keys_for_existing(existing), sink=sink, on_progress=progress
    )


tab_run, tab_sheet, tab_settings = st.tabs(["Results", "Google Sheet", "Settings"])

with tab_run:
    if run_clicked:
        st.session_state["report"] = run()
    report: PipelineReport | None = st.session_state.get("report")
    if report is None:
        st.info("Choose a source in the sidebar and click **Run pipeline**. The synthetic sample needs no setup.")
    else:
        cols = st.columns(5)
        for col, (label, value) in zip(
            cols,
            [
                ("Fetched", report.fetched),
                ("Rejected", len(report.rejected)),
                ("Duplicates", len(report.duplicates)),
                ("New leads", len(report.leads)),
                ("Drafted", report.enriched),
            ],
            strict=True,
        ):
            col.metric(label, value)
        for error in report.errors:
            st.error(error)
        for note in report.notes:
            st.caption(f"Note: {note}")
        if report.leads:
            frame = pd.DataFrame([lead.to_row() for lead in report.leads])
            st.dataframe(
                frame[
                    ["business_name", "category", "website", "phone", "address", "rating", "icebreaker", "ai_use_case", "status"]
                ],
                width="stretch",
                hide_index=True,
                column_config={"website": st.column_config.LinkColumn("website")},
            )
            st.download_button("Download CSV", leads_to_csv(report.leads), "leads.csv", "text/csv")
            st.download_button(
                "Download run report (JSON)",
                json.dumps(report.summary(), indent=2, default=str),
                "report.json",
                "application/json",
            )
        with st.expander(f"Rejected records ({len(report.rejected)})"):
            st.dataframe(pd.DataFrame(report.rejected), width="stretch", hide_index=True)
        with st.expander(f"Duplicates skipped ({len(report.duplicates)})"):
            st.dataframe(pd.DataFrame(report.duplicates), width="stretch", hide_index=True)

with tab_sheet:
    if not settings.sheets_ready:
        st.info("Google Sheets is not configured (GOOGLE_SHEET_NAME and a service-account credentials file).")
    else:
        try:
            counts = GoogleSheetSink.open(settings.google_credentials_path, settings.google_sheet_name).status_counts()
            if counts:
                st.plotly_chart(px.bar(x=list(counts), y=list(counts.values()), labels={"x": "Status", "y": "Leads"}))
            else:
                st.info("The sheet has no leads yet.")
        except SinkError as exc:
            st.error(str(exc))

with tab_settings:
    st.subheader("Integrations")
    st.table(pd.DataFrame(settings.describe().items(), columns=["Integration", "Status"]))
    st.markdown(
        "- Secrets are read from `.env` / environment variables and are never displayed.\n"
        "- Only business-level fields are collected; personal names, e-mail addresses and social profiles are not.\n"
        "- AI drafts are labelled as drafts and must be reviewed before use. Figures in a draft are flagged.\n"
        "- Read **docs/RESPONSIBLE_USE.md** before enabling any live data source."
    )
