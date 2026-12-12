"""Duplicate detection across a batch and against leads you already have.

The original tool compared exact company names only, so "Bright Smile Dental"
and "Bright Smile Dental, LLC" -- or the same business listed twice under two
names -- slipped through. Here a lead is a duplicate when it shares ANY of:

  domain   the registrable domain of the website (see ``normalize.py``: lowercase,
           IDNA, no trailing dot, ``www.``/``m.`` and other subdomains removed);
           social/marketplace hosts are ignored
  phone    the phone key (extension removed, last 10 digits)
  name     the business name (Unicode-aware, legal suffixes removed from the end)
           plus the street line of the address
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from .models import Lead
from .normalize import name_tokens, normalize_host, phone_key, registrable_domain, street_line

# Hosts shared by many unrelated businesses: never an identity on their own.
SHARED_HOSTS = frozenset(
    {
        "facebook.com",
        "instagram.com",
        "linktr.ee",
        "yelp.com",
        "google.com",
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


def domain_key(website: str) -> str:
    host = normalize_host(website)
    if not host or host in SHARED_HOSTS or any(host.endswith("." + s) for s in SHARED_HOSTS):
        return ""
    return registrable_domain(host)


def name_key(name: str, address: str = "") -> str:
    base = " ".join(name_tokens(name))
    if not base:
        return ""
    return base + "|" + street_line(address)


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
