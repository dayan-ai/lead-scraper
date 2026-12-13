"""The lead record.

Business-level contact data only: the business name, category, website, the
business's listed phone and address, and public rating figures. No personal
names, personal e-mail addresses or social-media profiles are collected or
stored -- see docs/RESPONSIBLE_USE.md.

Leads are immutable; every pipeline step returns a new Lead
(``dataclasses.replace``) instead of editing one in place.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields
from typing import Any
from urllib.parse import urlsplit

MAX_TEXT_LENGTH = 300
MIN_PHONE_DIGITS = 7
MAX_RATING = 5.0

STATUS_NEW = "New"
STATUS_ENRICHED = "Enriched"
STATUS_ENRICHMENT_FAILED = "Enrichment Failed"

# C0 and C1 control characters (except tab/newline/CR, which become spaces) and the Unicode
# bidirectional embedding/override/isolate controls, which can make text display misleadingly.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
_WHITESPACE = re.compile(r"\s+")
_LOCAL_HOST_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa", ".intranet")


class LeadValidationError(ValueError):
    """A record that cannot become a Lead (the message says why)."""


@dataclass(frozen=True)
class Lead:
    business_name: str
    category: str = ""
    website: str = ""
    phone: str = ""
    address: str = ""
    rating: float | None = None
    reviews_count: int | None = None
    source: str = ""
    source_ref: str = ""
    collected_at: str = ""
    icebreaker: str = ""
    ai_use_case: str = ""
    enrichment_note: str = ""
    review_flags: str = ""  # grounding flags for the drafts, e.g. "figure; url" (see grounding.py)
    status: str = STATUS_NEW

    def to_row(self) -> dict[str, Any]:
        return asdict(self)


FIELD_NAMES: tuple[str, ...] = tuple(f.name for f in fields(Lead))


def clean_text(value: Any, max_length: int = MAX_TEXT_LENGTH) -> str:
    """Strip control characters, collapse whitespace, trim, truncate."""
    if value is None:
        return ""
    text = _WHITESPACE.sub(" ", _CONTROL_CHARS.sub("", str(value))).strip()
    return text[:max_length]


def _is_personal_profile(host: str, path: str) -> bool:
    """A URL that identifies a person, never a business website (LinkedIn member profiles, Facebook profile.php)."""
    bare = host.removeprefix("www.").removeprefix("m.")
    lowered = path.lower()
    if bare.endswith("linkedin.com") and lowered.startswith(("/in/", "/pub/")):
        return True
    return bare.endswith("facebook.com") and lowered.startswith("/profile.php")


def _is_non_public_host(host: str) -> bool:
    host = host.rstrip(".").lower()
    if host == "localhost" or host.endswith(_LOCAL_HOST_SUFFIXES):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not address.is_global


def normalize_url(value: Any) -> str:
    """A public http(s) URL, or '' for unsafe, malformed, or non-HTTP destinations."""
    text = clean_text(value)
    if not text:
        return ""
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        return ""
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or "." not in host:
        return ""
    if _is_non_public_host(host):
        return ""
    if _is_personal_profile(host, parts.path or ""):
        return ""
    netloc = host + (f":{port}" if port else "")
    return f"{parts.scheme.lower()}://{netloc}{parts.path or ''}" + (f"?{parts.query}" if parts.query else "")


def normalize_phone(value: Any) -> str:
    """The listed business phone as text, or '' when it has too few digits to be a number."""
    text = clean_text(value, max_length=40)
    digits = re.sub(r"\D", "", text)
    return text if len(digits) >= MIN_PHONE_DIGITS else ""


def _to_rating(value: Any) -> float | None:
    try:
        rating = float(value)
    except (TypeError, ValueError):
        return None
    return rating if 0.0 <= rating <= MAX_RATING else None


def _to_count(value: Any) -> int | None:
    try:
        count = int(float(value))
    except (TypeError, ValueError, OverflowError):
        return None
    return count if count >= 0 else None


def validate_lead(lead: Lead, *, source: str) -> Lead:
    """Re-apply the ingestion rules to a Lead built elsewhere (e.g. by a custom LeadSource).

    Only the business fields are kept; drafts and status are reset, as for any newly fetched lead.
    Raises LeadValidationError when the lead has no usable business name.
    """
    return lead_from_mapping(lead.to_row(), source=lead.source or source, source_ref=lead.source_ref)


def lead_from_mapping(record: Mapping[str, Any], *, source: str, source_ref: str = "") -> Lead:
    """Build a validated Lead from a plain mapping that already uses Lead field names."""
    name = clean_text(record.get("business_name"))
    if not name:
        raise LeadValidationError("missing business name")
    return Lead(
        business_name=name,
        category=clean_text(record.get("category"), 120),
        website=normalize_url(record.get("website")),
        phone=normalize_phone(record.get("phone")),
        address=clean_text(record.get("address")),
        rating=_to_rating(record.get("rating")),
        reviews_count=_to_count(record.get("reviews_count")),
        source=clean_text(source, 60),
        source_ref=clean_text(source_ref or record.get("source_ref")),
    )
