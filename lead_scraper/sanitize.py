"""Spreadsheet (CSV / formula) injection protection.

Business names and descriptions come from third-party listings. A value such
as ``=HYPERLINK("http://evil.example","Click")`` would run as a formula when
the CSV is opened in a spreadsheet, or when written to Google Sheets with
USER_ENTERED (which the original tool used). Values that start with a formula
trigger (``= + - @``, tab, CR, LF) get a leading apostrophe, which spreadsheets
treat as text.

The check looks through disguises first: Unicode NFKC normalisation (so a
full-width ``＝`` counts as ``=``), and leading spaces, zero-width and
bidirectional control characters are ignored.

One exception keeps phone numbers intact: in the phone column, a value made only
of ``+``, digits, spaces, parentheses, dots and hyphens (``+44 20 7946 0958``) is
not prefixed -- it cannot call a function. Some spreadsheet apps may still try to
evaluate such a value as arithmetic when a CSV is opened directly; import that
column as text.

Google Sheets is written with ``RAW``, so nothing is ever evaluated there; the
apostrophe is still added (defence in depth for later exports) and is then
stored as a visible character in the cell. ``unescape_cell`` removes exactly one
apostrophe that this module added when leads are read back.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")
_INVISIBLE = re.compile("[​-‏‪-‮⁠-⁤⁦-⁩﻿]")
_PHONE_TEXT = re.compile(r"\+?[0-9][0-9 ().\-]*")


def looks_like_formula(value: str) -> bool:
    probe = unicodedata.normalize("NFKC", _INVISIBLE.sub("", value)).lstrip(" ")
    return probe.startswith(FORMULA_TRIGGERS)


def _is_quoted_formula(value: str) -> bool:
    return value.startswith("'") and looks_like_formula(value[1:])


def spreadsheet_safe(value: Any, *, is_phone: bool = False) -> Any:
    # A value that already looks escaped ("'=x") is escaped again, so reading it back is lossless.
    if not isinstance(value, str) or not (looks_like_formula(value) or _is_quoted_formula(value)):
        return value
    if is_phone and _PHONE_TEXT.fullmatch(value):
        return value
    return "'" + value


def safe_row(row: dict[str, Any]) -> dict[str, Any]:
    return {key: spreadsheet_safe(value, is_phone=key == "phone") for key, value in row.items()}


def unescape_cell(value: str) -> str:
    """Undo ``spreadsheet_safe``: drop one leading apostrophe only when it guards a formula-like value."""
    if _is_quoted_formula(value) or (value.startswith("'") and _is_quoted_formula(value[1:])):
        return value[1:]
    return value
