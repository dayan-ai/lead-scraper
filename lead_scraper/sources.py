"""Where leads come from.

  CsvSource                a CSV you are entitled to use (your CRM export, a list you
                           licensed, a directory whose terms allow this use)
  SampleSource             the bundled SYNTHETIC dataset (fictional businesses) -- the default

Every source returns validated, business-level Leads plus a list of rejected
records with the reason, so bad input is reported instead of silently dropped.
Columns that typically hold personal data (personal names, e-mail addresses,
social profiles) are never read.

Adding a source: implement ``LeadSource`` (a ``name`` and ``fetch(query) -> SourceResult``)
over data you are entitled to use for this purpose -- for example an official API whose
terms permit it -- and build Leads with ``lead_from_mapping``. See docs/RESPONSIBLE_USE.md.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Protocol

from .models import Lead, LeadValidationError, lead_from_mapping

MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_CSV_ROWS = 10_000
MAX_QUERY_RESULTS = 1_000
SAMPLE_PATH = Path(__file__).parent / "data" / "sample_businesses.csv"

# Accepted CSV headers (case-insensitive) for each Lead field.
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "business_name": ("business_name", "business", "name", "company", "company_name", "title"),
    "category": ("category", "categoryname", "industry", "type"),
    "website": ("website", "url", "site", "web"),
    "phone": ("phone", "business_phone", "telephone"),
    "address": ("address", "full_address", "location"),
    "rating": ("rating", "totalscore"),
    "reviews_count": ("reviews_count", "reviewscount", "reviews"),
}
# Recognised but deliberately not read: they usually hold personal data.
PERSONAL_DATA_COLUMNS = frozenset(
    {
        "first_name",
        "last_name",
        "full_name",
        "owner",
        "owner_name",
        "ownername",
        "contact",
        "contact_name",
        "email",
        "e-mail",
        "email_address",
        "personal_email",
        "linkedin",
        "linkedin_url",
        "mobile",
        "date_of_birth",
    }
)


class SourceError(RuntimeError):
    """A source could not produce leads (the message is safe to show to a user)."""


@dataclass(frozen=True)
class SearchQuery:
    keyword: str = ""
    location: str = ""
    max_results: int = 20

    def __post_init__(self) -> None:
        if not isinstance(self.max_results, int) or not 1 <= self.max_results <= MAX_QUERY_RESULTS:
            raise ValueError(f"max_results must be an integer from 1 to {MAX_QUERY_RESULTS}")


@dataclass(frozen=True)
class Rejected:
    ref: str
    reason: str


@dataclass(frozen=True)
class SourceResult:
    leads: tuple[Lead, ...]
    rejected: tuple[Rejected, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)


class LeadSource(Protocol):
    name: str

    def fetch(self, query: SearchQuery) -> SourceResult: ...


def _matches(lead: Lead, query: SearchQuery) -> bool:
    kw, loc = query.keyword.casefold().strip(), query.location.casefold().strip()
    if kw and kw not in f"{lead.category} {lead.business_name}".casefold():
        return False
    return not loc or loc in lead.address.casefold()


class CsvSource:
    """Leads from a CSV file or text. Unknown columns are ignored; personal-data columns are never read."""

    name = "csv"

    def __init__(self, path: str | Path | None = None, *, text: str | bytes | None = None, label: str | None = None) -> None:
        if (path is None) == (text is None):
            raise ValueError("CsvSource needs exactly one of `path` or `text`")
        self._path = Path(path) if path is not None else None
        self._text = text
        self._label = label or (self._path.name if self._path else "upload")

    def _read_text(self) -> str:
        if self._path is not None:
            if not self._path.is_file():
                raise SourceError(f"CSV file not found: {self._path}")
            if self._path.stat().st_size > MAX_CSV_BYTES:
                raise SourceError(f"CSV file is larger than {MAX_CSV_BYTES // (1024 * 1024)} MB")
            raw = self._path.read_bytes()
        else:
            raw = self._text if isinstance(self._text, bytes) else str(self._text).encode("utf-8")
        if len(raw) > MAX_CSV_BYTES:
            raise SourceError(f"CSV data is larger than {MAX_CSV_BYTES // (1024 * 1024)} MB")
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise SourceError("CSV must be UTF-8 encoded") from exc

    @staticmethod
    def _column_map(headers: Iterable[str]) -> tuple[dict[str, str], list[str]]:
        # "Company Name", "company-name" and "COMPANY_NAME" all match the alias "company_name".
        lowered = {re.sub(r"[\s\-]+", "_", h.strip().casefold()): h for h in headers if h}
        mapping = {}
        for target, aliases in COLUMN_ALIASES.items():
            found = next((lowered[a] for a in aliases if a in lowered), None)
            if found:
                mapping[target] = found
        ignored_personal = sorted(h for k, h in lowered.items() if k in PERSONAL_DATA_COLUMNS)
        return mapping, ignored_personal

    def fetch(self, query: SearchQuery) -> SourceResult:
        reader = csv.DictReader(io.StringIO(self._read_text()))
        mapping, ignored = self._column_map(reader.fieldnames or [])
        if "business_name" not in mapping:
            raise SourceError("CSV needs a business name column (one of: " + ", ".join(COLUMN_ALIASES["business_name"]) + ")")
        leads: list[Lead] = []
        rejected: list[Rejected] = []
        for row_number, row in enumerate(islice(reader, MAX_CSV_ROWS), start=2):
            record = {target: row.get(column) for target, column in mapping.items()}
            ref = f"{self._label}:row {row_number}"
            try:
                lead = lead_from_mapping(record, source=self.name, source_ref=ref)
            except LeadValidationError as exc:
                rejected.append(Rejected(ref, str(exc)))
                continue
            if _matches(lead, query):
                leads.append(lead)
            if len(leads) >= query.max_results:
                break
        notes = (f"ignored columns that may hold personal data: {', '.join(ignored)}",) if ignored else ()
        return SourceResult(tuple(leads), tuple(rejected), notes)


class SampleSource(CsvSource):
    """The bundled synthetic dataset: fictional businesses, reserved example domains, 555-01xx phones."""

    # A lead's `source` field says explicitly that the data is synthetic.
    name = "sample (synthetic)"

    def __init__(self) -> None:
        super().__init__(SAMPLE_PATH, label="sample")
