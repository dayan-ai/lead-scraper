"""Duplicate detection across a batch and against leads you already have.

The original tool compared exact company names only, so "Bright Smile Dental"
and "Bright Smile Dental, LLC" -- or the same business listed twice under two
names -- slipped through. A lead has up to three identity keys:

  domain   the registrable domain of its website (``normalize.py``: lowercase, IDNA,
           no trailing dot, subdomains removed). Websites on hosts shared by many
           unrelated businesses give NO domain key: link shorteners (bit.ly, g.page,
           goo.gl, wa.me, linktr.ee, ...), social networks, marketplaces and
           directories (Facebook, Instagram, Yelp, Tripadvisor, Yellow Pages, Etsy,
           Amazon, ...) and free site builders (wixsite.com, business.site, ...).
  phone    the phone key (extension removed, last 10 digits).
  name     the business name (Unicode-aware, legal suffixes removed from the end)
           plus the street line of the address.

Two leads are the same business when they share a key, with one condition: a
match on the domain, on the name, or on a North American toll-free phone number
(800, 833, 844, 855, 866, 877, 888) only counts when their LOCATIONS AGREE.
Locations agree when either address is empty, or when the normalised address
tokens of one contain the other's ("100 Example Ave" agrees with "100 Example
Avenue, Austin, TX"; "1 Main St, Austin" and "1 Main St, Dallas" do not). So
branches of a chain that share a website or a franchise hotline stay separate.
An ordinary (non-toll-free) phone number is a strong identity and merges on
its own: two listings with the same local number reach the same business.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from .models import Lead
from .normalize import address_tokens, name_tokens, normalize_host, phone_key, registrable_domain, street_line

# Registrable domains shared by many unrelated businesses: never an identity on their own.
SHARED_HOSTS = frozenset(
    {
        # link shorteners and map/chat links
        "bit.ly",
        "tinyurl.com",
        "t.co",
        "goo.gl",
        "g.page",
        "g.co",
        "ow.ly",
        "buff.ly",
        "rebrand.ly",
        "cutt.ly",
        "is.gd",
        "shorturl.at",
        "tiny.cc",
        "rb.gy",
        "lnkd.in",
        "wa.me",
        "t.me",
        "fb.me",
        "fb.com",
        "youtu.be",
        "linktr.ee",
        "linkin.bio",
        "beacons.ai",
        # social networks
        "x.com",
        "threads.net",
        "snapchat.com",
        "whatsapp.com",
        # marketplaces, booking and directory sites
        "yell.com",
        "foursquare.com",
        "opentable.com",
        "ubereats.com",
        "doordash.com",
        "grubhub.com",
        "houzz.com",
        "angi.com",
        "thumbtack.com",
        "nextdoor.com",
        "bbb.org",
        "zocdoc.com",
        "healthgrades.com",
        "avvo.com",
        "mapquest.com",
        "apple.com",
        "bing.com",
        # free site builders and hosted shops (the subdomain is not a reliable identity)
        "wixsite.com",
        "squarespace.com",
        "godaddysites.com",
        "business.site",
        "square.site",
        "weebly.com",
        "wordpress.com",
        "blogspot.com",
        "myshopify.com",
        "carrd.co",
        "github.io",
    }
)
# Brands whose sites are shared under several country domains (tripadvisor.co.uk, amazon.de, ...).
SHARED_BRANDS = frozenset(
    {
        "amazon",
        "booking",
        "airbnb",
        "ebay",
        "etsy",
        "facebook",
        "google",
        "instagram",
        "linkedin",
        "pinterest",
        "tiktok",
        "tripadvisor",
        "twitter",
        "yellowpages",
        "yelp",
        "youtube",
    }
)
TOLL_FREE_PREFIXES = frozenset({"800", "833", "844", "855", "866", "877", "888"})

Location = frozenset[str]


def domain_key(website: str) -> str:
    domain = registrable_domain(normalize_host(website))
    if not domain or domain in SHARED_HOSTS or domain.split(".")[0] in SHARED_BRANDS:
        return ""
    return domain


def is_toll_free(key: str) -> bool:
    return len(key) == 10 and key[:3] in TOLL_FREE_PREFIXES


def name_key(name: str, address: str = "") -> str:
    base = " ".join(name_tokens(name))
    if not base:
        return ""
    return base + "|" + street_line(address)


def location_of(lead: Lead) -> Location:
    return frozenset(address_tokens(lead.address))


def same_place(a: Location, b: Location) -> bool:
    """Locations agree when either is unknown or one address contains the other."""
    return not a or not b or a <= b or b <= a


@dataclass(frozen=True, order=True)
class Identity:
    key: str  # e.g. "domain:brightsmile.example"
    needs_same_place: bool


def lead_identities(lead: Lead) -> tuple[Identity, ...]:
    domain = domain_key(lead.website)
    phone = phone_key(lead.phone)
    name = name_key(lead.business_name, lead.address)
    found = (
        (f"domain:{domain}", True) if domain else None,
        (f"phone:{phone}", is_toll_free(phone)) if phone else None,
        (f"name:{name}", True) if name else None,
    )
    return tuple(sorted(Identity(key, needs_place) for key, needs_place in filter(None, found)))


def lead_keys(lead: Lead) -> frozenset[str]:
    return frozenset(identity.key for identity in lead_identities(lead))


@dataclass(frozen=True)
class Duplicate:
    lead: Lead
    matched_on: str  # e.g. "domain:brightsmile.example"
    against: str  # "earlier in this batch" or "existing leads"
    match: Lead | None = None  # the kept lead it duplicates (None when it matched an existing lead)


@dataclass(frozen=True)
class DedupeResult:
    unique: tuple[Lead, ...]
    duplicates: tuple[Duplicate, ...]


@dataclass(frozen=True)
class KnownKeys:
    """Identity keys of leads you already have, with the location seen for each key."""

    entries: Mapping[str, tuple[Location, ...]] = field(default_factory=lambda: MappingProxyType({}))

    def __len__(self) -> int:
        return len(self.entries)


def keys_for_existing(leads: Iterable[Lead]) -> KnownKeys:
    entries: dict[str, list[Location]] = {}
    for lead in leads:
        location = location_of(lead)
        for identity in lead_identities(lead):
            entries.setdefault(identity.key, []).append(location)
    return KnownKeys(MappingProxyType({key: tuple(locations) for key, locations in entries.items()}))


_Seen = dict[str, list[tuple[Location, Lead | None]]]


def _find_match(identities: tuple[Identity, ...], location: Location, seen: _Seen) -> tuple[str, Lead | None] | None:
    for identity in identities:
        for other_location, other in seen.get(identity.key, ()):
            if not identity.needs_same_place or same_place(location, other_location):
                return identity.key, other
    return None


def dedupe(leads: Iterable[Lead], existing: KnownKeys | None = None) -> DedupeResult:
    """Keep the first occurrence of each business; report every dropped lead, why, and what it matched."""
    seen: _Seen = {key: [(loc, None) for loc in locations] for key, locations in (existing or KnownKeys()).entries.items()}
    unique: list[Lead] = []
    duplicates: list[Duplicate] = []
    for lead in leads:
        identities = lead_identities(lead)
        location = location_of(lead)
        hit = _find_match(identities, location, seen)
        if hit:
            key, other = hit
            against = "existing leads" if other is None else "earlier in this batch"
            duplicates.append(Duplicate(lead, key, against, other))
            continue
        unique.append(lead)
        for identity in identities:
            seen.setdefault(identity.key, []).append((location, lead))
    return DedupeResult(tuple(unique), tuple(duplicates))
