"""Where leads come from.

  CsvSource                a CSV you are entitled to use (your CRM export, a list you
                           licensed, a directory whose terms allow this use)
  SampleSource             the bundled SYNTHETIC dataset (fictional businesses) -- optional
  OsmDatabaseSource        a locally built, ODbL OpenStreetMap business database

Every source returns validated, business-level Leads plus a list of rejected
records with the reason, so bad input is reported instead of silently dropped.
Columns that typically hold personal data (personal names, job titles, e-mail
addresses, personal phones, social profiles) are never read; they are listed in
the run notes as ignored. The business name is read ONLY from an explicit
business-name header (``BUSINESS_NAME_HEADERS``): an ambiguous ``name`` or
``title`` column is treated as personal data, because in contact exports it
usually holds a person's name or job title.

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

# Accepted CSV headers for each Lead field. Headers are matched case-insensitively after
# turning spaces, hyphens and other punctuation into "_" ("Company Name" -> "company_name").
BUSINESS_NAME_HEADERS: tuple[str, ...] = (
    "business_name",
    "business",
    "company",
    "company_name",
    "organization",
    "organisation",
    "organization_name",
    "organisation_name",
    "firm_name",
    "practice_name",
    "store_name",
    "shop_name",
    "trading_name",
)
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "business_name": BUSINESS_NAME_HEADERS,
    "category": ("category", "categoryname", "industry", "type"),
    "website": ("website", "url", "site", "web"),
    "phone": ("phone", "business_phone", "telephone", "main_phone", "office_phone"),
    "address": ("address", "full_address", "location", "business_address"),
    "rating": ("rating", "totalscore"),
    "reviews_count": ("reviews_count", "reviewscount", "reviews"),
}
# Generic headers that hold a person's profile URL or own phone number in contact exports
# (e.g. a LinkedIn connections export). Not read when the file has a person-name column.
PERSON_EXPORT_GENERIC_HEADERS = frozenset({"url", "phone", "telephone"})
# Columns naming the person a row is about. Their presence marks a contact export; owner or
# contact fields alone do not, because business lists often carry them beside the business phone.
PERSON_IDENTITY_HEADERS = frozenset(
    {"name", "full_name", "first_name", "last_name", "firstname", "lastname", "given_name", "family_name", "surname"}
)
# Recognised but deliberately not read: they usually hold data about a person.
PERSONAL_DATA_COLUMNS = frozenset(
    {
        # people's names (an unqualified "name" is ambiguous, so it is treated as personal)
        "name",
        "full_name",
        "fullname",
        "first_name",
        "firstname",
        "last_name",
        "lastname",
        "middle_name",
        "given_name",
        "surname",
        "family_name",
        "owner",
        "owner_name",
        "ownername",
        "contact",
        "contact_name",
        "contact_person",
        # roles
        "title",
        "job_title",
        "jobtitle",
        "position",
        "role",
        # e-mail and personal phones
        "email",
        "e_mail",
        "email_address",
        "e_mail_address",
        "personal_email",
        "work_email",
        "mobile",
        "mobile_phone",
        "mobile_number",
        "cell",
        "cell_phone",
        "cellphone",
        "personal_phone",
        "phone_personal",
        "home_phone",
        "direct_phone",
        "direct_dial",
        # profiles and identity
        "linkedin",
        "linkedin_url",
        "twitter",
        "instagram",
        "facebook",
        "date_of_birth",
        "dob",
        "birthday",
        "home_address",
    }
)
_HEADER_PUNCTUATION = re.compile(r"[^\w]+")


def normalize_header(header: str) -> str:
    """'Company Name', 'company-name' and 'COMPANY_NAME' all become 'company_name'."""
    return _HEADER_PUNCTUATION.sub("_", header.strip().casefold()).strip("_")


def _missing_business_name_message(ignored_personal: list[str]) -> str:
    message = "CSV needs a business-name column. Accepted headers: " + ", ".join(BUSINESS_NAME_HEADERS) + "."
    if ignored_personal:
        message += (
            " Columns that may hold personal data are never read (" + ", ".join(ignored_personal) + "); "
            "if one of them really holds the business name, rename it to business_name."
        )
    return message


class SourceError(RuntimeError):
    """A source could not produce leads (the message is safe to show to a user)."""


@dataclass(frozen=True)
class SearchQuery:
    keyword: str = ""
    location: str = ""
    max_results: int = 20
    category: str = ""
    city: str = ""
    country: str = ""
    require_business_contact: bool = False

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
    input_truncated: bool = False  # the source stopped early (e.g. the CSV row cap) and data was left unread


class LeadSource(Protocol):
    name: str

    def fetch(self, query: SearchQuery) -> SourceResult: ...


def _matches(lead: Lead, query: SearchQuery) -> bool:
    if query.require_business_contact and not (lead.phone or lead.website):
        return False
    kw = query.keyword.casefold().strip()
    category = query.category.casefold().strip()
    if kw and kw not in f"{lead.category} {lead.business_name} {lead.address}".casefold():
        return False
    if category and category not in lead.category.casefold():
        return False
    address = lead.address.casefold()
    return (
        (not query.location or query.location.casefold().strip() in address)
        and (not query.city or query.city.casefold().strip() in address)
        and (not query.country or query.country.casefold().strip() in address)
    )


class CsvSource:
    """Leads from a CSV file or text. Unknown columns are ignored; personal-data columns are never read.

    Every matching row (up to ``MAX_CSV_ROWS`` data rows) is returned; the pipeline applies
    ``max_results`` after de-duplication. Rows beyond the cap are not read, and the result says so.
    """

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
        lowered = {normalize_header(h): h for h in headers if h and normalize_header(h)}
        ignored_personal = sorted(h for k, h in lowered.items() if k in PERSONAL_DATA_COLUMNS)
        # A file with a person-name column is a contact export: its generic "URL" is usually a
        # person's profile and its "Phone" the person's own number, so only explicitly
        # business-labelled website/phone headers are read from it.
        skip = PERSON_EXPORT_GENERIC_HEADERS if PERSON_IDENTITY_HEADERS & lowered.keys() else frozenset()
        mapping = {}
        for target, aliases in COLUMN_ALIASES.items():
            found = next((lowered[a] for a in aliases if a in lowered and a not in skip), None)
            if found:
                mapping[target] = found
        ignored_personal += sorted(h for k, h in lowered.items() if k in skip)
        return mapping, ignored_personal

    def fetch(self, query: SearchQuery) -> SourceResult:
        reader = csv.DictReader(io.StringIO(self._read_text()))
        try:
            headers = reader.fieldnames or []
        except csv.Error as exc:
            raise SourceError(f"{self._label}: the header row could not be parsed ({exc})") from exc
        mapping, ignored = self._column_map(headers)
        if "business_name" not in mapping:
            raise SourceError(_missing_business_name_message(ignored))
        leads, rejected, truncated = self._read_rows(reader, mapping, query)
        notes = [f"ignored columns that may hold personal data: {', '.join(ignored)}"] if ignored else []
        if truncated:
            notes.append(f"only the first {MAX_CSV_ROWS:,} data rows were read; the rest of the file was ignored")
        return SourceResult(tuple(leads), tuple(rejected), tuple(notes), input_truncated=truncated)

    def _read_rows(
        self, reader: csv.DictReader[str], mapping: dict[str, str], query: SearchQuery
    ) -> tuple[list[Lead], list[Rejected], bool]:
        leads: list[Lead] = []
        rejected: list[Rejected] = []
        rows = iter(reader)
        row_number = 1  # the header is row 1
        try:
            for row_number, row in enumerate(islice(rows, MAX_CSV_ROWS), start=2):
                record = {target: row.get(column) for target, column in mapping.items()}
                ref = f"{self._label}:row {row_number}"
                try:
                    lead = lead_from_mapping(record, source=self.name, source_ref=ref)
                except LeadValidationError as exc:
                    rejected.append(Rejected(ref, str(exc)))
                    continue
                if _matches(lead, query):
                    leads.append(lead)
            truncated = next(rows, None) is not None
        except csv.Error as exc:  # e.g. a field over the csv module's size limit
            raise SourceError(f"{self._label}: CSV row {row_number + 1} could not be parsed ({exc})") from exc
        return leads, rejected, truncated


class SampleSource(CsvSource):
    """The bundled synthetic dataset: fictional businesses, reserved example domains, 555-01xx phones."""

    # A lead's `source` field says explicitly that the data is synthetic.
    name = "sample (synthetic)"

    def __init__(self) -> None:
        super().__init__(SAMPLE_PATH, label="sample")
