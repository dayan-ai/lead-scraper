"""Headless checks of the Streamlit dashboard (streamlit.testing.v1.AppTest)."""

import csv
import io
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
        "OpenStreetMap Pakistan (offline dataset)",
        "OpenStreetMap live search (worldwide)",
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
    assert list(table.columns[:2]) == ["Business", "Review / data flags"] and len(table) == 19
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
DEMO_BANNER = "Public demo · packaged OpenStreetMap data (Pakistan) · template drafts only · no web scraping"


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
    assert at.sidebar.radio[0].options == [  # no live search on the public deployment
        "OpenStreetMap Pakistan (offline dataset)",
        "Import an authorized CSV",
        "Synthetic sample (optional)",
    ]
    assert at.sidebar.radio[0].value == "osm"
    assert len(at.get("file_uploader")) == 0  # only shown once the CSV source is chosen
    assert at.sidebar.selectbox[0].options == ["Template drafts (no AI)"]  # no Groq although a key is set
    assert [c.label for c in at.sidebar.checkbox] == ["Only businesses with a phone or website"]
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
        "Download all 19 results from last successful search (CSV)",
        "Download all 19 results from last successful search (JSON)",
        "Download last successful run report (JSON)",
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
    assert any("Last successful query " in c.value and "source=" in c.value for c in at.caption)
    assert any("Downloads include all 19 results" in c.value for c in at.caption)


def test_public_demo_identifies_stale_results_and_their_exports(demo):
    at = run_clicked(AppTest.from_file(APP, default_timeout=60).run(), "sample")
    at.sidebar.text_input[2].set_value("Karachi").run()

    assert not at.exception
    assert any("Last successful query " in c.value and "city=any" in c.value for c in at.caption)
    assert any("Filters changed since this search" in w.value for w in at.warning)
    assert at.download_button[0].label == "Download all 19 results from last successful search (CSV)"


def test_failed_osm_attempt_keeps_previous_success_and_exports(hermetic, monkeypatch):
    import streamlit as st

    from lead_scraper.models import Lead
    from lead_scraper.osm_data import OsmDatabaseSource
    from lead_scraper.sources import SourceError, SourceResult

    downloads = {}
    real_download_button = st.download_button

    def spy(label, data, file_name, mime, **kwargs):
        downloads[file_name] = data
        return real_download_button(label, data, file_name, mime, **kwargs)

    def fetch(_self, query):
        if query.city == "Karachi":
            raise SourceError("fixture failure")
        return SourceResult(
            leads=(
                Lead(
                    business_name="Lahore Dental Clinic",
                    source=OsmDatabaseSource.name,
                    source_ref="https://www.openstreetmap.org/node/404",
                ),
            )
        )

    monkeypatch.setattr(st, "download_button", spy)
    monkeypatch.setattr(OsmDatabaseSource, "fetch", fetch)
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.sidebar.text_input[2].set_value("Lahore").run()
    at = run_clicked(at)
    assert not at.exception and at.dataframe[0].value.iloc[0]["Business"] == "Lahore Dental Clinic"

    at.sidebar.text_input[2].set_value("Karachi").run()
    at = run_clicked(at)

    assert not at.exception
    assert at.dataframe[0].value.iloc[0]["Business"] == "Lahore Dental Clinic"
    assert any("Latest attempt failed for query:" in error.value and "city=Karachi" in error.value for error in at.error)
    assert any("fetch: fixture failure" in error.value for error in at.error)
    assert at.download_button[0].label == "Download all 1 results from last successful search (CSV)"
    assert json.loads(downloads["leads.json"])[0]["business_name"] == "Lahore Dental Clinic"


def test_csv_identity_and_sheet_deduplication_mark_results_stale(hermetic, monkeypatch):
    import streamlit as st

    class Upload:
        name = "first.csv"

        def __init__(self):
            self.contents = b"business_name\nFirst Business\n"

        def getvalue(self):
            return self.contents

    (hermetic / "service-account.json").write_text("{}")
    monkeypatch.setenv("GOOGLE_SHEET_NAME", "Leads")
    monkeypatch.setenv("GOOGLE_SHEETS_CREDENTIALS_PATH", str(hermetic / "service-account.json"))
    upload = Upload()
    monkeypatch.setattr(st, "file_uploader", lambda *args, **kwargs: upload)
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.sidebar.radio[0].set_value("csv").run()
    at = run_clicked(at)

    assert not at.exception
    assert any("first.csv" in caption.value and "duplicate-skip=off" in caption.value for caption in at.caption)
    at = at.sidebar.checkbox[0].set_value(True).run()
    assert any("Filters changed since this search" in warning.value for warning in at.warning)
    at = at.sidebar.checkbox[0].set_value(False).run()
    assert not any("Filters changed since this search" in warning.value for warning in at.warning)

    upload.name = "second.csv"
    upload.contents = b"business_name\nSecond Business\n"
    at = at.run()

    assert any("Filters changed since this search" in warning.value for warning in at.warning)
    assert any("first.csv" in caption.value for caption in at.caption)


def test_public_demo_paginates_stably_and_exports_all_returned_records(demo, monkeypatch):
    import streamlit as st

    from lead_scraper.models import Lead
    from lead_scraper.osm_data import OsmDatabaseSource
    from lead_scraper.sources import SourceResult

    downloads = {}
    real_download_button = st.download_button

    def spy(label, data, file_name, mime, **kwargs):
        downloads[file_name] = data
        return real_download_button(label, data, file_name, mime, **kwargs)

    def fetch(_self, query):
        assert query.max_results == 500
        return SourceResult(
            leads=tuple(
                Lead(
                    business_name=("31.5204, 74.3587" if index == 0 else f"Business {index:03d}"),
                    source=OsmDatabaseSource.name,
                    source_ref=f"https://www.openstreetmap.org/node/{index + 1}",
                )
                for index in range(520)
            )
        )

    monkeypatch.setattr(st, "download_button", spy)
    monkeypatch.setattr(OsmDatabaseSource, "fetch", fetch)
    at = run_clicked(AppTest.from_file(APP, default_timeout=60).run())

    assert not at.exception and not at.error
    assert {m.label: m.value for m in at.metric}["New leads"] == "500"
    assert len(at.dataframe[0].value) == 25
    assert at.dataframe[0].value.iloc[0]["Business"] == "31.5204, 74.3587"
    assert at.dataframe[0].value.iloc[0]["Review / data flags"] == "⚠ questionable name (coordinates only)"
    first_page = set(at.dataframe[0].value["Business"])
    assert any("Showing 1-25 of 500 accessible results; 520 deduplicated matches found." in c.value for c in at.caption)

    at = at.sidebar.slider[0].set_value(10).run()
    assert len(at.dataframe[0].value) == 10
    assert not any("Filters changed since this search" in warning.value for warning in at.warning)
    assert any("Showing 1-10 of 500 accessible results" in c.value for c in at.caption)
    at = at.sidebar.slider[0].set_value(25).run()

    at = next(b for b in at.button if b.label == "Next page").click().run()
    second_page = at.dataframe[0].value["Business"].tolist()
    assert len(second_page) == 25
    assert second_page[0] == "Business 025" and second_page[-1] == "Business 049"
    assert set(second_page).isdisjoint(first_page)
    assert any("Showing 26-50 of 500 accessible results; 520 deduplicated matches found." in c.value for c in at.caption)
    expected_names = ["31.5204, 74.3587", *(f"Business {index:03d}" for index in range(1, 500))]
    expected_refs = [f"https://www.openstreetmap.org/node/{index}" for index in range(1, 501)]
    exported_json = json.loads(downloads["leads.json"])
    exported_csv = list(csv.DictReader(io.StringIO(downloads["leads.csv"])))
    assert [row["business_name"] for row in exported_json] == expected_names
    assert [row["source_ref"] for row in exported_json] == expected_refs
    assert len({row["source_ref"] for row in exported_json}) == 500
    assert [row["business_name"] for row in exported_csv] == expected_names
    assert "questionable name (coordinates only)" in downloads["leads.csv"]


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
        "OpenStreetMap Pakistan (offline dataset)",
        "Import an authorized CSV",
        "Synthetic sample (optional)",
    ]


def test_public_demo_refuses_live_search_even_if_requested(demo, monkeypatch):
    from lead_scraper import osm_live

    def no_network(*_args, **_kwargs):
        raise AssertionError("the public deployment must not call the live OSM services")

    monkeypatch.setattr(osm_live, "_http_json", no_network)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert "OpenStreetMap live search (worldwide)" not in at.sidebar.radio[0].options
    assert "osm_live" not in at.sidebar.radio[0].options
