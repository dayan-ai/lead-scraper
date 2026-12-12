"""Spreadsheet (CSV / formula) injection protection.

Business names and descriptions come from third-party listings. A value such
as ``=HYPERLINK("http://evil.example","Click")`` would run as a formula when
the CSV is opened in a spreadsheet, or when written to Google Sheets with
USER_ENTERED (which the original tool used). Values starting with a formula
trigger character get a leading apostrophe, which spreadsheets display as text.
"""

from __future__ import annotations

from typing import Any

FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def spreadsheet_safe(value: Any) -> Any:
    if isinstance(value, str) and value.startswith(FORMULA_TRIGGERS):
        return "'" + value
    return value


def safe_row(row: dict[str, Any]) -> dict[str, Any]:
    return {key: spreadsheet_safe(value) for key, value in row.items()}
