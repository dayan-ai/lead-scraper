import csv
import json
import os
import sys

import pytest

from lead_scraper.cli import main
from lead_scraper.config import DEFAULT_GROQ_MODEL, Settings, SettingsError, load_settings


def test_load_settings_from_env_without_side_effects():
    s = load_settings({"GROQ_API_KEY": "k", "SENDER_COMPANY": "Example Co", "GROQ_MAX_DRAFTS_PER_RUN": "10"})
    assert s.groq_ready and s.groq_model == DEFAULT_GROQ_MODEL and s.groq_min_interval == 2.5
    assert s.groq_max_drafts == 10 and s.groq_timeout == 30.0
    assert s.sender_company == "Example Co" and not s.sheets_ready


def test_describe_and_repr_never_reveal_secrets():
    s = Settings(groq_api_key="secret-key")
    assert "secret" not in json.dumps(s.describe())
    assert "secret" not in repr(s) and "secret" not in str(s)  # audit probe A7
    assert s.describe()["Groq AI enrichment"].startswith("configured")
    assert set(s.describe()) == {"Groq AI enrichment", "Google Sheets"}


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("GROQ_MIN_INTERVAL_SECONDS", "inf"),  # audit probe A6: every lead then failed with OverflowError
        ("GROQ_MIN_INTERVAL_SECONDS", "nan"),
        ("GROQ_MIN_INTERVAL_SECONDS", "-1"),
        ("GROQ_MIN_INTERVAL_SECONDS", "bad"),
        ("GROQ_TIMEOUT_SECONDS", "0"),
        ("GROQ_MAX_DRAFTS_PER_RUN", "2.5"),
        ("GROQ_MAX_DRAFTS_PER_RUN", "100000"),
    ],
)
def test_invalid_numeric_settings_are_refused_by_name(name, value):
    with pytest.raises(SettingsError, match=name):
        load_settings({name: value})


def test_dotenv_is_read_without_changing_the_process_environment(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_MODEL=from-dotenv\nSENDER_COMPANY=Dotenv Co\n")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    monkeypatch.setenv("SENDER_COMPANY", "From Env")
    settings = load_settings(dotenv_path=env_file)
    assert settings.groq_model == "from-dotenv" and settings.sender_company == "From Env"  # the environment wins
    assert "GROQ_MODEL" not in os.environ  # audit probe T1: the value used to leak into later tests


def test_dotenv_without_python_dotenv_is_skipped_with_a_warning(tmp_path, monkeypatch, caplog):
    # Audit probe P3: a .env plus a missing python-dotenv raised ModuleNotFoundError.
    (tmp_path / ".env").write_text("GROQ_MODEL=x\n")
    monkeypatch.setitem(sys.modules, "dotenv", None)  # makes "import dotenv" fail
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    assert load_settings(dotenv_path=tmp_path / ".env").groq_model == DEFAULT_GROQ_MODEL
    assert "python-dotenv is not installed" in caplog.text


def test_cli_runs_offline_on_the_sample(tmp_path, capsys):
    out, report = tmp_path / "leads.csv", tmp_path / "report.json"
    code = main(["run", "--keyword", "dent", "--out", str(out), "--report", str(report)], settings=Settings())
    assert code == 0
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert rows and all("Dent" in r["category"] or "Orthodont" in r["category"] for r in rows)
    data = json.loads(report.read_text())
    assert data["ok"] and data["new_leads"] == len(rows)
    assert "new=" in capsys.readouterr().out


def test_cli_dedupes_against_a_previous_run(tmp_path):
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    assert main(["run", "--out", str(first)], settings=Settings()) == 0
    assert main(["run", "--existing", str(first), "--out", str(second)], settings=Settings()) == 0
    assert list(csv.DictReader(second.open(encoding="utf-8"))) == []


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["run", "--source", "csv"], "--csv PATH"),
        (["run", "--enricher", "groq"], "GROQ_API_KEY"),
        (["run", "--max-results", "0"], "max_results"),
        (["run", "--sheet"], "GOOGLE_SHEET_NAME"),
    ],
)
def test_cli_configuration_errors_exit_2(argv, message, tmp_path, capsys):
    assert main([*argv, "--out", str(tmp_path / "x.csv")], settings=Settings()) == 2
    assert message in capsys.readouterr().err


def test_scraping_sources_are_not_offered():
    with pytest.raises(SystemExit) as exc:
        main(["run", "--source", "apify"], settings=Settings())
    assert exc.value.code == 2


def test_cli_rejects_unknown_arguments():
    with pytest.raises(SystemExit) as exc:
        main(["run", "--source", "linkedin"], settings=Settings())
    assert exc.value.code == 2
