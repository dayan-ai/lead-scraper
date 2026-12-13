import csv
import io
import json

import pytest

from lead_scraper.models import FIELD_NAMES, Lead
from lead_scraper.sanitize import safe_row, spreadsheet_safe
from lead_scraper.sinks import (
    SHEET_HEADERS,
    GoogleSheetSink,
    SinkError,
    leads_to_csv,
    leads_to_json,
    read_leads_csv,
    write_csv,
    write_json,
)

HOSTILE = Lead(business_name='=HYPERLINK("http://evil.example","x")', category="@SUM(1)", phone="+1 512 555 0101")


@pytest.mark.parametrize(
    ("value", "expected"),
    [("=1+1", "'=1+1"), ("+x", "'+x"), ("-x", "'-x"), ("@x", "'@x"), ("\tx", "'\tx"), ("safe", "safe"), (4.5, 4.5), (None, None)],
)
def test_spreadsheet_safe(value, expected):
    assert spreadsheet_safe(value) == expected


def test_safe_row_returns_a_new_dict():
    row = {"a": "=x"}
    assert safe_row(row) == {"a": "'=x"} and row == {"a": "=x"}


def test_csv_output_neutralises_formulas_and_has_all_fields(tmp_path):
    rows = list(csv.DictReader(io.StringIO(leads_to_csv([HOSTILE]))))
    assert list(rows[0]) == list(FIELD_NAMES)
    assert rows[0]["business_name"].startswith("'=") and rows[0]["category"] == "'@SUM(1)"
    path = tmp_path / "out.csv"
    assert write_csv([HOSTILE, Lead(business_name="Plain")], path) == 2
    back = read_leads_csv(path)
    assert [lead.business_name for lead in back] == ['=HYPERLINK("http://evil.example","x")', "Plain"]


def test_write_json(tmp_path):
    write_json({"a": 1}, tmp_path / "r.json")
    assert json.loads((tmp_path / "r.json").read_text()) == {"a": 1}


def test_leads_to_json_exports_full_records_and_source_links():
    lead = Lead(business_name="Acme", source_ref="https://www.openstreetmap.org/node/7")
    rows = json.loads(leads_to_json([lead]))
    assert rows[0]["business_name"] == "Acme"
    assert rows[0]["source_ref"] == "https://www.openstreetmap.org/node/7"


class FakeWorksheet:
    def __init__(self, values=None, fail_first=0):
        self.values = [list(r) for r in (values or [])]
        self.appended = []
        self.updates = []
        self.fail_first = fail_first

    def _maybe_fail(self):
        if self.fail_first:
            self.fail_first -= 1
            err = Exception("rate limited")
            err.status_code = 429
            raise err

    def row_values(self, n):
        self._maybe_fail()
        return self.values[n - 1] if len(self.values) >= n else []

    def update(self, *, values, range_name, value_input_option):
        self.updates.append((values, range_name, value_input_option))
        self.values = [list(values[0])] + self.values[1:]

    def get_all_values(self):
        return self.values

    def append_rows(self, rows, value_input_option):
        self.appended.append((rows, value_input_option))
        self.values.extend(rows)


def test_sheet_sink_writes_header_then_appends_raw_and_safe():
    ws = FakeWorksheet(fail_first=1)
    sink = GoogleSheetSink(ws, sleep=lambda _s: None)
    sink.ensure_header()
    assert ws.updates[0][0] == [list(SHEET_HEADERS)] and ws.updates[0][2] == "RAW"
    assert sink.append([HOSTILE]) == 1
    rows, mode = ws.appended[0]
    assert mode == "RAW" and rows[0][0].startswith("'=")
    assert sink.append([]) == 0


def test_sheet_sink_refuses_a_foreign_header():
    sink = GoogleSheetSink(FakeWorksheet([["First Name", "Last Name"]]))
    with pytest.raises(SinkError, match="different headers"):
        sink.ensure_header()


def test_sheet_sink_reads_existing_leads_and_counts_status():
    ws = FakeWorksheet([list(SHEET_HEADERS)])
    sink = GoogleSheetSink(ws)
    sink.append([Lead(business_name="Acme", website="acme.example", status="Enriched"), Lead(business_name="Beta")])
    ws.values.append(["", "x"])  # an invalid row is skipped
    assert [lead.business_name for lead in sink.existing_leads()] == ["Acme", "Beta"]
    assert sink.status_counts() == {"Enriched": 1, "New": 1, "(blank)": 1}
    assert GoogleSheetSink(FakeWorksheet([list(SHEET_HEADERS)])).existing_leads() == []


def test_sheet_sink_open_reports_missing_credentials(tmp_path):
    with pytest.raises(SinkError, match="credentials file not found"):
        GoogleSheetSink.open(tmp_path / "nope.json", "Leads")


class FlakyAppendWorksheet(FakeWorksheet):
    def __init__(self, error_status):
        super().__init__([list(SHEET_HEADERS)])
        self.error_status, self.calls = error_status, 0

    def append_rows(self, rows, value_input_option):
        self.calls += 1
        if self.calls == 1:
            err = Exception("server error")
            err.status_code = self.error_status
            raise err
        super().append_rows(rows, value_input_option)


def test_append_is_not_retried_when_it_may_have_been_applied():
    # Audit LS-L7: a 5xx after a server-side write would have duplicated rows on retry.
    ws = FlakyAppendWorksheet(503)
    with pytest.raises(SinkError, match="Google Sheets request failed"):
        GoogleSheetSink(ws, sleep=lambda _s: None).append([Lead(business_name="Acme")])
    assert ws.calls == 1 and ws.appended == []


def test_append_is_retried_after_a_refused_429():
    ws = FlakyAppendWorksheet(429)
    assert GoogleSheetSink(ws, sleep=lambda _s: None).append([Lead(business_name="Acme")]) == 1
    assert ws.calls == 2 and len(ws.appended) == 1


@pytest.mark.parametrize(
    "value",
    [
        "\uff1d1+1",  # full-width equals sign (audit probe F2)
        "\uff0bcmd",  # full-width plus
        "\u200b=1+1",  # zero-width space first
        "\u00a0=1+1",  # no-break space first
        "\u202e=1+1",  # bidi override first
        "\n=1+1",
    ],
)
def test_disguised_formulas_are_neutralised(value):
    assert spreadsheet_safe(value) == "'" + value


def test_phone_numbers_keep_their_plus_but_formulas_in_the_phone_column_do_not():
    assert spreadsheet_safe("+44 20 7946 0958", is_phone=True) == "+44 20 7946 0958"
    assert spreadsheet_safe("+1 (512) 555-0101", is_phone=True) == "+1 (512) 555-0101"
    assert spreadsheet_safe("+cmd|' /C calc'!A0", is_phone=True).startswith("'")
    assert spreadsheet_safe("+44 20 7946 0958") == "'+44 20 7946 0958"  # other columns: always prefixed
    lead = Lead(business_name="+44 Fish Bar", phone="+44 20 7946 0958")
    row = next(csv.DictReader(io.StringIO(leads_to_csv([lead]))))
    assert row["phone"] == "+44 20 7946 0958" and row["business_name"] == "'+44 Fish Bar"
    ws = FakeWorksheet([list(SHEET_HEADERS)])
    GoogleSheetSink(ws).append([lead])
    assert ws.appended[0][0][0][:4] == ["'+44 Fish Bar", "", "", "+44 20 7946 0958"]


def test_reading_back_removes_only_the_apostrophe_this_tool_added(tmp_path):
    names = ["'Til Midnight Diner", "=SUM(A1)", "'=already quoted"]
    path = tmp_path / "out.csv"
    write_csv([Lead(business_name=name) for name in names], path)
    assert [lead.business_name for lead in read_leads_csv(path)] == names
    ws = FakeWorksheet([list(SHEET_HEADERS)])
    GoogleSheetSink(ws).append([Lead(business_name=name) for name in names])
    assert [lead.business_name for lead in GoogleSheetSink(ws).existing_leads()] == names
