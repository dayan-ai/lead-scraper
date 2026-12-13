"""Headless checks of the Streamlit dashboard (streamlit.testing.v1.AppTest)."""

import json
from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parents[1] / "app.py")
APP_ENV = (
    "GROQ_API_KEY",
    "GROQ_MODEL",
    "GROQ_MIN_INTERVAL_SECONDS",
    "GROQ_TIMEOUT_SECONDS",
    "GROQ_MAX_DRAFTS_PER_RUN",
    "GOOGLE_SHEET_NAME",
    "GOOGLE_SHEETS_CREDENTIALS_PATH",
    "SENDER_COMPANY",
    "LEAD_SCRAPER_PUBLIC_DEMO",
)


@pytest.fixture
def hermetic(tmp_path, monkeypatch):
    """No real .env (the app reads ./.env) and no integration variables from the caller's environment."""
    monkeypatch.chdir(tmp_path)
    for name in APP_ENV:
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def run_clicked(at, source=None):
    if source is not None:
        at.sidebar.radio[0].set_value(source)
    return next(b for b in at.sidebar.button if b.label == "Run pipeline").click().run()


def test_dashboard_offers_only_permitted_sources_and_runs_on_the_sample(hermetic):
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert at.sidebar.radio[0].options == [
        "OpenStreetMap live search (worldwide)",
        "OpenStreetMap Pakistan (offline dataset)",
        "Import an authorized CSV",
        "Synthetic sample (optional)",
    ]
    assert "no web scraping" in at.markdown[0].value.casefold()

    at = run_clicked(at, "sample")
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Fetched"] == "22" and metrics["Rejected"] == "1" and metrics["Duplicates"] == "3"
    assert metrics["New leads"] == "19" and metrics["Flagged for review"] == "0"
    table = at.dataframe[0].value
    assert list(table.columns[:2]) == ["Business", "Review flags"] and len(table) == 19
    assert [s.label for s in at.status] == ["Run finished: 19 new lead(s)"]  # progress log collapsed afterwards


def test_dashboard_warns_when_the_input_was_truncated(hermetic, monkeypatch):
    big = hermetic / "big.csv"
    big.write_text("business_name\n" + "\n".join(f"Shop {i}" for i in range(10_001)) + "\n", encoding="utf-8")
    monkeypatch.setattr("lead_scraper.sources.SAMPLE_PATH", big)
    at = run_clicked(AppTest.from_file(APP, default_timeout=60).run(), "sample")
    assert not at.exception
    assert any("only the first 10,000 were read" in w.value for w in at.warning)


def test_sheet_summary_is_loaded_only_on_request(hermetic, monkeypatch):
    from lead_scraper.models import Lead
    from lead_scraper.sinks import SHEET_HEADERS, GoogleSheetSink
    from tests.test_sinks import FakeWorksheet

    (hermetic / "sa.json").write_text("{}")
    monkeypatch.setenv("GOOGLE_SHEET_NAME", "Leads")
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENTIALS_PATH", str(hermetic / "sa.json"))
    ws = FakeWorksheet([list(SHEET_HEADERS)])
    GoogleSheetSink(ws).append([Lead(business_name="A", status="Enriched"), Lead(business_name="B")])
    opened = []
    monkeypatch.setattr(GoogleSheetSink, "open", classmethod(lambda cls, path, name: opened.append(name) or cls(ws)))

    at = AppTest.from_file(APP, default_timeout=60).run()
    assert opened == []  # rendering the page does not call the Sheets API
    at = next(b for b in at.button if b.label == "Load sheet summary").click().run()
    assert not at.exception and opened == ["Leads"]
    assert at.dataframe[-1].value.to_dict("records") == [{"Status": "Enriched", "Leads": 1}, {"Status": "New", "Leads": 1}]


def test_invalid_settings_are_shown_not_raised(hermetic, monkeypatch):
    monkeypatch.setenv("GROQ_TIMEOUT_SECONDS", "0")
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert "GROQ_TIMEOUT_SECONDS must be a number from 1 to 120" in at.error[0].value


# ── Public demo mode (LEAD_SCRAPER_PUBLIC_DEMO=1, e.g. on Streamlit Community Cloud) ──────────────
DEMO_BANNER = "Public demo · packaged OpenStreetMap data · template drafts only · no external search calls"


@pytest.fixture
def demo(hermetic, monkeypatch):
    """Demo mode on a host where a Groq key and a Google Sheet ARE configured: the demo must ignore both."""
    (hermetic / "sa.json").write_text("{}")
    monkeypatch.setenv("LEAD_SCRAPER_PUBLIC_DEMO", "1")
    monkeypatch.setenv("GROQ_API_KEY", "test-key-not-real")
    monkeypatch.setenv("GOOGLE_SHEET_NAME", "Leads")
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENTIALS_PATH", str(hermetic / "sa.json"))
    return hermetic


def test_public_demo_offers_osm_and_optional_sample_with_template_drafts(demo):
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert [i.value for i in at.info][0] == DEMO_BANNER
    assert at.sidebar.radio[0].options == [
        "OpenStreetMap live search (worldwide)",
        "OpenStreetMap Pakistan (offline dataset)",
        "Import an authorized CSV",
        "Synthetic sample (optional)",
    ]
    assert at.sidebar.radio[0].value == "osm_live"
    assert len(at.get("file_uploader")) == 0  # only shown once the CSV source is chosen
    assert at.sidebar.selectbox[0].options == ["Template drafts (no AI)"]  # no Groq although a key is set
    assert len(at.sidebar.checkbox) == 0  # no Google Sheets option although a sheet is configured
    assert [t.label for t in at.tabs] == ["Results", "Settings"]
    assert at.sidebar.slider[0].max == 25
    status = dict(at.table[0].value.itertuples(index=False))
    assert status["Groq AI enrichment"] == status["Google Sheets"] == "disabled in the public demo"


def test_public_demo_searches_the_packaged_osm_database_without_synthetic_fallback(demo):
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.sidebar.radio[0].set_value("osm").run()  # the packaged snapshot: no network in tests
    at.sidebar.text_input[0].set_value("amenity=restaurant")
    at.sidebar.text_input[2].set_value("Lahore")
    at = run_clicked(at)

    assert not at.exception and not at.error
    count = int({m.label: m.value for m in at.metric}["New leads"])
    if count:
        refs = at.dataframe[0].value["OpenStreetMap source"]
        assert all(ref.startswith("https://www.openstreetmap.org/") for ref in refs)
    else:
        assert any("No source-backed businesses matched" in info.value for info in at.info)


def test_public_demo_sample_export_stays_in_memory(demo, monkeypatch):
    import streamlit as st

    downloads = {}
    real_download_button = st.download_button

    def spy(label, data, file_name, mime, **kwargs):
        downloads[file_name] = data
        return real_download_button(label, data, file_name, mime, **kwargs)

    monkeypatch.setattr(st, "download_button", spy)
    before = sorted(demo.rglob("*"))

    at = run_clicked(AppTest.from_file(APP, default_timeout=60).run(), "sample")
    assert not at.exception and not at.error
    metrics = {m.label: m.value for m in at.metric}
    assert metrics == {
        "Fetched": "22",
        "Rejected": "1",
        "Duplicates": "3",
        "New leads": "19",
        "Drafted": "19",
        "Flagged for review": "0",
    }
    assert [b.label for b in at.download_button] == [
        "Download CSV",
        "Download leads (JSON)",
        "Download run report (JSON)",
    ]
    assert len(downloads["leads.csv"].splitlines()) == 1 + 19  # header + the new leads, built as a string
    assert len(json.loads(downloads["leads.json"])) == 19
    assert json.loads(downloads["report.json"])["fetched"] == 22
    assert sorted(demo.rglob("*")) == before  # nothing was written to disk


def test_public_demo_caps_new_leads_even_for_a_larger_request(demo, monkeypatch):
    big = demo / "big.csv"
    big.write_text("business_name\n" + "\n".join(f"Shop {i}" for i in range(60)) + "\n", encoding="utf-8")
    monkeypatch.setattr("lead_scraper.sources.SAMPLE_PATH", big)
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.sidebar.slider[0].set_value(100)  # a crafted request above the demo cap (Streamlit and app.py both bound it)
    at = run_clicked(at, "sample")
    assert not at.exception
    assert {m.label: m.value for m in at.metric}["New leads"] == "25"


def test_public_demo_makes_a_session_wait_between_runs(demo):
    at = run_clicked(AppTest.from_file(APP, default_timeout=60).run(), "sample")
    assert [s.label for s in at.status] == ["Run finished: 19 new lead(s)"]
    at = run_clicked(at)  # immediately again
    assert not at.exception
    assert len(at.status) == 0  # the pipeline did not run a second time
    assert any("please wait" in w.value for w in at.warning)
    assert {m.label: m.value for m in at.metric}["New leads"] == "19"  # the previous results stay visible


def test_public_demo_can_be_switched_on_by_a_streamlit_secret(hermetic):
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert DEMO_BANNER not in [i.value for i in at.info]  # off by default
    assert len(at.sidebar.radio[0].options) == 4 and at.sidebar.slider[0].max == 100

    at = AppTest.from_file(APP, default_timeout=60)
    at.secrets["LEAD_SCRAPER_PUBLIC_DEMO"] = "1"  # what Community Cloud's Secrets box provides
    at.run()
    assert not at.exception
    assert [i.value for i in at.info][0] == DEMO_BANNER
    assert at.sidebar.radio[0].options == [
        "OpenStreetMap live search (worldwide)",
        "OpenStreetMap Pakistan (offline dataset)",
        "Import an authorized CSV",
        "Synthetic sample (optional)",
    ]
