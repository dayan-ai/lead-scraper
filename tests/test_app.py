"""Headless checks of the Streamlit dashboard (streamlit.testing.v1.AppTest)."""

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
)


@pytest.fixture
def hermetic(tmp_path, monkeypatch):
    """No real .env (the app reads ./.env) and no integration variables from the caller's environment."""
    monkeypatch.chdir(tmp_path)
    for name in APP_ENV:
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def run_clicked(at):
    return next(b for b in at.sidebar.button if b.label == "Run pipeline").click().run()


def test_dashboard_offers_only_permitted_sources_and_runs_on_the_sample(hermetic):
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert at.sidebar.radio[0].options == ["Synthetic sample (offline)", "Upload a CSV you are allowed to use"]
    assert "no web scraper included" in at.markdown[0].value.casefold()

    at = run_clicked(at)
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
    at = run_clicked(AppTest.from_file(APP, default_timeout=60).run())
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
