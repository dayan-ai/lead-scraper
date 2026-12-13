import csv
import json
import os
import sys

import pytest

from lead_scraper.cli import main
from lead_scraper.config import DEFAULT_GROQ_MODEL, MAX_RESULTS_CAP, Settings, SettingsError, is_enabled, load_settings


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


def test_public_demo_ignores_every_integration_variable():
    env = {
        "LEAD_SCRAPER_PUBLIC_DEMO": "1",
        "GROQ_API_KEY": "secret-key",
        "GOOGLE_SHEET_NAME": "Leads",
        "GOOGLE_SHEETS_CREDENTIALS_PATH": __file__,  # an existing file: sheets would otherwise be ready
        "GROQ_TIMEOUT_SECONDS": "0",  # invalid, but irrelevant to the demo: it must not stop the page
    }
    s = load_settings(env)
    assert s.public_demo and not s.groq_ready and not s.sheets_ready
    assert s.max_results_cap == 25 and s.run_cooldown_seconds == 5.0
    assert "secret" not in json.dumps(s.describe()) and "secret" not in repr(s)
    assert {k: v for k, v in s.describe().items() if k != "Public demo mode"} == dict.fromkeys(
        ["CSV upload", "Groq AI enrichment", "Google Sheets"], "disabled in the public demo"
    )


def test_public_demo_is_off_unless_explicitly_enabled():
    local = load_settings({"GROQ_API_KEY": "k"})
    assert not local.public_demo and local.groq_ready
    assert local.max_results_cap == MAX_RESULTS_CAP and local.run_cooldown_seconds == 0.0
    assert load_settings({}, public_demo=True).public_demo  # the dashboard passes a Streamlit secret this way


@pytest.mark.parametrize(
    ("value", "enabled"),
    [("1", True), ("true", True), (" YES ", True), ("on", True), (1, True), (True, True)]
    + [("0", False), ("false", False), ("", False), ("no", False), ("2", False), (None, False)],
)
def test_public_demo_flag_values(value, enabled):
    assert is_enabled(value) is enabled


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
    code = main(
        ["run", "--source", "sample", "--keyword", "dent", "--out", str(out), "--report", str(report)],
        settings=Settings(),
    )
    assert code == 0
    rows = list(csv.DictReader(out.open(encoding="utf-8")))
    assert rows and all("Dent" in r["category"] or "Orthodont" in r["category"] for r in rows)
    data = json.loads(report.read_text())
    assert data["ok"] and data["new_leads"] == len(rows)
    assert "new=" in capsys.readouterr().out


def test_cli_dedupes_against_a_previous_run(tmp_path):
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    assert main(["run", "--source", "sample", "--out", str(first)], settings=Settings()) == 0
    assert main(["run", "--source", "sample", "--existing", str(first), "--out", str(second)], settings=Settings()) == 0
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


@pytest.mark.parametrize("flag", ["--out", "--report"])
def test_unwritable_output_fails_before_the_run(flag, tmp_path, capsys):
    # Audit probe P1: a missing --out folder failed only after the run (and any Sheets append), exit 1.
    missing = tmp_path / "missing" / "file"
    argv = ["run", "--out", str(tmp_path / "leads.csv"), flag, str(missing)]
    assert main(argv, settings=Settings()) == 2
    captured = capsys.readouterr()
    assert f"{flag}: folder does not exist" in captured.err and "Fetching" not in captured.err
    assert not (tmp_path / "leads.csv").exists()


def test_output_path_that_is_a_folder_is_refused(tmp_path, capsys):
    assert main(["run", "--out", str(tmp_path)], settings=Settings()) == 2
    assert "is a folder" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("first_flag", "second_flag"),
    [("--out", "--report"), ("--out", "--json-out"), ("--report", "--json-out")],
)
def test_cli_rejects_shared_output_paths_before_writing(first_flag, second_flag, tmp_path, capsys):
    output = tmp_path / "existing-output"
    output.write_text("preserve this file", encoding="utf-8")
    argv = ["run", "--source", "sample", first_flag, str(output), second_flag, str(output)]

    assert main(argv, settings=Settings()) == 2
    captured = capsys.readouterr()
    assert "must use different output paths" in captured.err
    assert "Fetching" not in captured.err
    assert output.read_text(encoding="utf-8") == "preserve this file"


def test_invalid_environment_setting_exits_2(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)  # no .env here
    monkeypatch.setenv("GROQ_MIN_INTERVAL_SECONDS", "inf")
    assert main(["run", "--out", str(tmp_path / "x.csv")]) == 2
    assert "GROQ_MIN_INTERVAL_SECONDS must be a number from 0 to 60" in capsys.readouterr().err


def test_cli_warns_when_the_input_was_truncated(tmp_path, capsys):
    big = tmp_path / "big.csv"
    big.write_text("business_name\n" + "\n".join(f"Shop {i}" for i in range(10_001)) + "\n", encoding="utf-8")
    code = main(["run", "--source", "csv", "--csv", str(big), "--enricher", "none", "-q", "--out", str(tmp_path / "o.csv")])
    captured = capsys.readouterr()
    assert code == 0 and "warning: the input was truncated" in captured.err
    assert "note: only the first 10,000 data rows were read" in captured.out
    assert "Fetching" not in captured.err  # -q hides progress


def test_cli_sheet_option_dedupes_against_and_appends_to_the_sheet(tmp_path, monkeypatch, capsys):
    from lead_scraper.models import Lead
    from lead_scraper.sinks import SHEET_HEADERS, GoogleSheetSink
    from tests.test_sinks import FakeWorksheet

    ws = FakeWorksheet([list(SHEET_HEADERS)])
    GoogleSheetSink(ws).append([Lead(business_name="Known", website="https://brightsmile-dental.example")])
    monkeypatch.setattr(GoogleSheetSink, "open", classmethod(lambda cls, path, name: cls(ws)))
    settings = Settings(google_sheet_name="Leads")
    assert (
        main(
            ["run", "--source", "sample", "--sheet", "--max-results", "100", "--out", str(tmp_path / "o.csv")],
            settings=settings,
        )
        == 0
    )
    assert "saved_to_sheet=18" in capsys.readouterr().out  # 19 new on the sample, 1 already in the sheet
    assert len(ws.values) == 1 + 1 + 18


def test_cli_exports_full_lead_records_as_json(tmp_path):
    output = tmp_path / "leads.json"
    csv_output = tmp_path / "leads.csv"
    code = main(
        [
            "run",
            "--source",
            "sample",
            "--enricher",
            "none",
            "--json-out",
            str(output),
            "--out",
            str(csv_output),
        ],
        settings=Settings(),
    )
    assert code == 0
    rows = json.loads(output.read_text(encoding="utf-8"))
    assert rows and rows[0]["business_name"]
