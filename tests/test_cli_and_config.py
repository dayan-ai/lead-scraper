import csv
import json

import pytest

from lead_scraper.cli import main
from lead_scraper.config import DEFAULT_GROQ_MODEL, Settings, load_settings


def test_load_settings_from_env_without_side_effects():
    s = load_settings(
        {
            "GROQ_API_KEY": "k",
            "GROQ_MIN_INTERVAL_SECONDS": "bad",
            "SENDER_COMPANY": "Example Co",
        }
    )
    assert s.groq_ready and s.groq_model == DEFAULT_GROQ_MODEL and s.groq_min_interval == 2.5
    assert s.sender_company == "Example Co" and not s.sheets_ready


def test_describe_never_reveals_secrets():
    s = Settings(groq_api_key="secret-key")
    text = json.dumps(s.describe())
    assert "secret" not in text
    assert s.describe()["Groq AI enrichment"].startswith("configured")
    assert set(s.describe()) == {"Groq AI enrichment", "Google Sheets"}


def test_load_settings_reads_dotenv(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_MODEL=from-dotenv\n")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    assert load_settings(dotenv_path=env_file).groq_model == "from-dotenv"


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
