"""Headless check of the Streamlit dashboard (streamlit.testing.v1.AppTest)."""

from pathlib import Path

import pytest

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parents[1] / "app.py")


def test_dashboard_offers_only_permitted_sources_and_runs_on_the_sample(monkeypatch):
    for name in ("GROQ_API_KEY", "GOOGLE_SHEET_NAME"):
        monkeypatch.delenv(name, raising=False)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert at.sidebar.radio[0].options == ["Synthetic sample (offline)", "Upload a CSV you are allowed to use"]

    run_button = next(b for b in at.sidebar.button if b.label == "Run pipeline")
    at = run_button.click().run()
    assert not at.exception
    metrics = {m.label: m.value for m in at.metric}
    assert metrics["Fetched"] == "22" and metrics["Rejected"] == "1" and metrics["Duplicates"] == "3"
    assert metrics["New leads"] == "19"
