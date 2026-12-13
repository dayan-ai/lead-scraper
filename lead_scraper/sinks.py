"""Where leads go: CSV / JSON files, or a Google Sheet.

All values pass through ``spreadsheet_safe`` (no formula injection) and the
Sheets sink writes with value_input_option="RAW" so text is never evaluated.
"""

from __future__ import annotations

import csv
import io
import json
import logging
import time
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any, Protocol, TypeVar, cast

from .http_policy import is_rate_limited, with_retries
from .models import FIELD_NAMES, Lead, LeadValidationError, lead_from_mapping
from .sanitize import safe_row, spreadsheet_safe, unescape_cell

logger = logging.getLogger(__name__)

SHEET_HEADERS: tuple[str, ...] = (
    "Business Name",
    "Category",
    "Website",
    "Phone",
    "Address",
    "Rating",
    "Reviews",
    "Source",
    "Source Ref",
    "Collected At (UTC)",
    "Opening Line (draft)",
    "Automation Idea (draft)",
    "Draft Note",
    "Review Flags",
    "Status",
)
if len(SHEET_HEADERS) != len(FIELD_NAMES):  # keep the sheet columns in step with the Lead fields
    raise RuntimeError("SHEET_HEADERS must have one label per Lead field")
_HEADER_TO_FIELD = dict(zip(SHEET_HEADERS, FIELD_NAMES, strict=True))
# Least privilege: write to sheets, read Drive only to find the sheet by name.
SHEETS_SCOPES = ("https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.readonly")


T = TypeVar("T")


class SinkError(RuntimeError):
    """A sink could not save (the message is safe to show to a user)."""


class Worksheet(Protocol):
    """The part of a gspread worksheet this module uses."""

    def row_values(self, row: int, /) -> list[str]: ...

    def update(self, *, values: list[list[str]], range_name: str, value_input_option: str) -> object: ...

    def get_all_values(self) -> list[list[str]]: ...

    def append_rows(self, values: list[list[str]], /, value_input_option: str) -> object: ...


def leads_to_csv(leads: Iterable[Lead]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(FIELD_NAMES), lineterminator="\n")
    writer.writeheader()
    for lead in leads:
        writer.writerow(safe_row(lead.to_row()))
    return buffer.getvalue()


def leads_to_json(leads: Iterable[Lead]) -> str:
    """Serialize full lead records as JSON; unlike spreadsheet exports, values stay unchanged."""
    return json.dumps([lead.to_row() for lead in leads], indent=2, ensure_ascii=False, default=str) + "\n"


def write_csv(leads: Iterable[Lead], path: str | Path) -> int:
    rows = list(leads)
    Path(path).write_text(leads_to_csv(rows), encoding="utf-8", newline="")
    return len(rows)


def write_json(data: Any, path: str | Path) -> None:
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")


def read_leads_csv(path: str | Path) -> list[Lead]:
    """Leads previously written by ``write_csv`` (used for de-duplication against past runs)."""
    with open(path, encoding="utf-8-sig", newline="") as handle:
        leads = []
        for row in csv.DictReader(handle):
            try:
                leads.append(
                    lead_from_mapping({k: unescape_cell(v or "") for k, v in row.items()}, source=row.get("source") or "")
                )
            except LeadValidationError:
                continue
        return leads


def _cell(field_name: str, value: Any) -> str:
    return "" if value is None else str(spreadsheet_safe(str(value), is_phone=field_name == "phone"))


class GoogleSheetSink:
    """Appends leads to the first worksheet of a Google Sheet shared with a service account."""

    name = "google_sheets"

    def __init__(self, worksheet: Worksheet, *, sleep: Callable[[float], None] = time.sleep) -> None:
        self._ws = worksheet
        self._sleep = sleep

    @classmethod
    def open(cls, credentials_path: str | Path, sheet_name: str) -> GoogleSheetSink:
        if not Path(credentials_path).is_file():
            raise SinkError(f"Google credentials file not found: {credentials_path}")
        try:
            import gspread  # optional dependency
            from google.oauth2.service_account import Credentials

            creds = Credentials.from_service_account_file(  # type: ignore[no-untyped-call]  # google-auth is untyped
                str(credentials_path), scopes=list(SHEETS_SCOPES)
            )
            return cls(cast(Worksheet, gspread.authorize(creds).open(sheet_name).sheet1))  # gspread accepts 'RAW' strings
        except Exception as exc:  # noqa: BLE001
            raise SinkError(
                f"Could not open Google Sheet '{sheet_name}' ({type(exc).__name__}). Share the sheet with the "
                "service account's client_email and check the name."
            ) from exc

    def _call(self, fn: Callable[[], T], *, idempotent: bool = True) -> T:
        """Run a Sheets request with bounded retries; failures become SinkError with a safe message.

        Reads and the header write are idempotent and retried on any transient error. An append is
        NOT idempotent: a timeout or 5xx may have been applied server-side, so it is retried only on
        HTTP 429 (the request was refused), never on errors that could duplicate rows.
        """
        try:
            if idempotent:
                return with_retries(fn, sleep=self._sleep)
            return with_retries(fn, sleep=self._sleep, is_retryable=is_rate_limited)
        except SinkError:
            raise
        except Exception as exc:  # noqa: BLE001 -- the library's message may be long; log it, show the type
            logger.warning("Google Sheets request failed", exc_info=True)
            raise SinkError(f"Google Sheets request failed ({type(exc).__name__}); see the log for details") from exc

    def ensure_header(self) -> None:
        first = [c.strip() for c in self._call(lambda: self._ws.row_values(1))]
        if not any(first):
            self._call(lambda: self._ws.update(values=[list(SHEET_HEADERS)], range_name="A1", value_input_option="RAW"))
        elif tuple(first[: len(SHEET_HEADERS)]) != SHEET_HEADERS:
            raise SinkError("The sheet's first row has different headers. Use an empty sheet (or tab) for this tool.")

    def existing_leads(self) -> list[Lead]:
        values: Sequence[Sequence[str]] = self._call(self._ws.get_all_values)
        if len(values) <= 1:
            return []
        header = [h.strip() for h in values[0]]
        leads = []
        for row in values[1:]:
            record = {
                _HEADER_TO_FIELD[h]: unescape_cell(row[i] if i < len(row) else "")
                for i, h in enumerate(header)
                if h in _HEADER_TO_FIELD
            }
            try:
                leads.append(lead_from_mapping(record, source=record.get("source", "")))
            except LeadValidationError:
                continue
        return leads

    def append(self, leads: Sequence[Lead]) -> int:
        if not leads:
            return 0
        rows = [[_cell(name, value) for name, value in lead.to_row().items()] for lead in leads]
        self._call(lambda: self._ws.append_rows(rows, value_input_option="RAW"), idempotent=False)
        return len(rows)

    def status_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for lead_row in self._call(lambda: self._ws.get_all_values())[1:]:
            status = lead_row[len(SHEET_HEADERS) - 1] if len(lead_row) >= len(SHEET_HEADERS) else ""
            counts[status or "(blank)"] = counts.get(status or "(blank)", 0) + 1
        return counts
