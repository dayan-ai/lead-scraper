"""Duplicate detection across a batch and against leads you already have.

The original tool compared exact company names only, so "Bright Smile Dental"
and "Bright Smile Dental, LLC" -- or the same business listed twice under two
names -- slipped through. Here a lead is a duplicate when it shares ANY of:

  domain   website host without "www." (social/marketplace hosts are ignored:
           many businesses list a Facebook page as their website)
  phone    the last 10 digits of the listed phone
  name     the business name without legal suffixes or punctuation, plus the
           first part of the address (so two branches of a chain in different
           places are NOT merged)
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from .models import Lead

PHONE_KEY_DIGITS = 10
MIN_PHONE_DIGITS = 7

# Hosts shared by many unrelated businesses: never an identity on their own.
SHARED_HOSTS = frozenset(
    {
        "facebook.com",
        "m.facebook.com",
        "instagram.com",
        "linktr.ee",
        "yelp.com",
        "google.com",
        "sites.google.com",
        "business.site",
        "wixsite.com",
        "squarespace.com",
        "godaddysites.com",
        "tiktok.com",
        "x.com",
        "twitter.com",
        "linkedin.com",
        "youtube.com",
    }
)
_LEGAL_SUFFIXES = re.compile(
    r"\b(the|llc|l\.l\.c|inc|incorporated|ltd|limited|co|corp|corporation|pllc|pc|plc|lp|llp)\b\.?", re.I
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def domain_key(website: str) -> str:
    if not website:
        return ""
    try:
        host = (urlsplit(website if "://" in website else "https://" + website).hostname or "").lower()
    except ValueError:
        return ""
    host = host[4:] if host.startswith("www.") else host
    if not host or "." not in host or host in SHARED_HOSTS or any(host.endswith("." + s) for s in SHARED_HOSTS):
        return ""
    return host


def phone_key(phone: str) -> str:
    digits = re.sub(r"\D", "", phone or "")
    return digits[-PHONE_KEY_DIGITS:] if len(digits) >= MIN_PHONE_DIGITS else ""


def name_key(name: str, address: str = "") -> str:
    base = _NON_ALNUM.sub(" ", _LEGAL_SUFFIXES.sub(" ", (name or "").casefold())).strip()
    if not base:
        return ""
    first_line = (address or "").split(",")[0].casefold()
    return base + "|" + _NON_ALNUM.sub(" ", first_line).strip()


def lead_keys(lead: Lead) -> frozenset[str]:
    parts = (
        ("domain", domain_key(lead.website)),
        ("phone", phone_key(lead.phone)),
        ("name", name_key(lead.business_name, lead.address)),
    )
    return frozenset(f"{kind}:{value}" for kind, value in parts if value)


@dataclass(frozen=True)
class Duplicate:
    lead: Lead
    matched_on: str  # e.g. "domain:brightsmile.example"
    against: str  # "earlier in this batch" or "existing leads"


@dataclass(frozen=True)
class DedupeResult:
    unique: tuple[Lead, ...]
    duplicates: tuple[Duplicate, ...]


def keys_for_existing(leads: Iterable[Lead]) -> frozenset[str]:
    return frozenset(k for lead in leads for k in lead_keys(lead))


def dedupe(leads: Iterable[Lead], existing_keys: frozenset[str] = frozenset()) -> DedupeResult:
    """Keep the first occurrence of each business; report every dropped lead and why."""
    seen: dict[str, str] = {k: "existing leads" for k in existing_keys}
    unique: list[Lead] = []
    duplicates: list[Duplicate] = []
    for lead in leads:
        keys = lead_keys(lead)
        hit = next((k for k in sorted(keys) if k in seen), None)
        if hit:
            duplicates.append(Duplicate(lead, hit, seen[hit]))
            continue
        unique.append(lead)
        seen.update({k: "earlier in this batch" for k in keys})
    return DedupeResult(tuple(unique), tuple(duplicates))
