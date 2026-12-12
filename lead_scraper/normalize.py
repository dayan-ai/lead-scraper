"""Normalisation used to compare leads (de-duplication) and to check drafts (grounding).

Hosts    lowercase, trailing dot removed, IDNA (punycode) encoded, leading ``www.``/``m.``
         removed, then reduced to the registrable domain (``shop.acme.co.uk`` -> ``acme.co.uk``).
         The registrable domain uses a SMALL built-in list of multi-part public suffixes
         (``MULTI_PART_SUFFIXES``). This is a heuristic, not the Public Suffix List: an
         unlisted multi-part suffix (e.g. ``gov.example``) is treated as a normal domain.
Phones   an extension (``x22``, ``ext. 22``, ``#22``) is removed; the key is the last 10
         digits when there are at least 10, otherwise all digits when there are at least 7,
         otherwise there is no phone key. Country codes of shorter national numbers are not
         recognised (``+65 6123 4567`` and ``6123 4567`` get different keys).
Text     NFKC-normalised and case-folded, ``&`` read as "and", split into Unicode letter/digit
         tokens, so non-Latin names (``東京歯科``) work and ``Müller`` stays distinct from ``Möller``.
"""

from __future__ import annotations

import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit

PHONE_KEY_DIGITS = 10
MIN_PHONE_DIGITS = 7

# Heuristic: common two-label public suffixes. Extend when a market you work with is missing.
MULTI_PART_SUFFIXES = frozenset(
    {
        "co.uk",
        "org.uk",
        "me.uk",
        "ltd.uk",
        "plc.uk",
        "ac.uk",
        "gov.uk",
        "com.au",
        "net.au",
        "org.au",
        "co.nz",
        "net.nz",
        "org.nz",
        "co.in",
        "net.in",
        "org.in",
        "firm.in",
        "com.pk",
        "net.pk",
        "org.pk",
        "co.za",
        "org.za",
        "com.br",
        "net.br",
        "org.br",
        "com.mx",
        "com.ar",
        "com.co",
        "com.sg",
        "com.my",
        "com.hk",
        "com.tw",
        "com.cn",
        "com.tr",
        "com.sa",
        "com.eg",
        "com.ng",
        "co.ke",
        "com.ph",
        "co.id",
        "co.th",
        "com.vn",
        "co.jp",
        "ne.jp",
        "or.jp",
        "co.kr",
        "co.il",
        "ae.org",
    }
)

_EXTENSION = re.compile(r"(?:\bext\b\.?|\bextension\b|x|#).*$", re.IGNORECASE)
_NON_DIGIT = re.compile(r"\D")
_TOKEN = re.compile(r"[^\W_]+")
_STRIPPED_HOST_PREFIXES = ("www.", "m.")
_DOTTED_LLC = re.compile(r"\bl\.\s?l\.\s?c\b\.?", re.IGNORECASE)

# Legal-form words removed from the END of a business name only ("PC Repair Shop" keeps "pc").
LEGAL_SUFFIXES = frozenset(
    {
        "llc",
        "inc",
        "incorporated",
        "ltd",
        "limited",
        "co",
        "corp",
        "corporation",
        "company",
        "pllc",
        "pc",
        "plc",
        "lp",
        "llp",
        "gmbh",
        "ag",
        "sarl",
        "srl",
        "bv",
        "pty",
        "pvt",
    }
)
# Street-address spellings that mean the same thing.
ADDRESS_ABBREVIATIONS = {
    "avenue": "ave",
    "av": "ave",
    "street": "st",
    "road": "rd",
    "boulevard": "blvd",
    "drive": "dr",
    "lane": "ln",
    "court": "ct",
    "place": "pl",
    "square": "sq",
    "parkway": "pkwy",
    "highway": "hwy",
    "terrace": "ter",
    "suite": "ste",
    "floor": "fl",
    "apartment": "apt",
    "building": "bldg",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
}
UNIT_WORDS = frozenset({"ste", "unit", "apt", "fl", "bldg", "room", "rm"})


def normalize_host(website: str) -> str:
    """The website's host, normalised (see module docstring), or '' when there is none."""
    if not website:
        return ""
    try:
        host = urlsplit(website if "://" in website else "https://" + website).hostname or ""
    except ValueError:
        return ""
    host = host.strip().rstrip(".").lower()
    if "." not in host:  # 'localhost', or 'javascript' from 'javascript:alert(1)'
        return ""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        return ""
    for prefix in _STRIPPED_HOST_PREFIXES:
        if host.startswith(prefix) and host.count(".") >= 2:
            host = host[len(prefix) :]
    return host


def registrable_domain(host: str) -> str:
    """``shop.acme.example`` -> ``acme.example``; ``a.acme.co.uk`` -> ``acme.co.uk``; IPs unchanged."""
    if not host or "." not in host:
        return ""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        return host
    labels = host.split(".")
    keep = 3 if len(labels) >= 3 and ".".join(labels[-2:]) in MULTI_PART_SUFFIXES else 2
    return ".".join(labels[-keep:])


def phone_digits(phone: str) -> str:
    """All digits of a phone number, with any extension removed."""
    return _NON_DIGIT.sub("", _EXTENSION.sub("", phone or ""))


def phone_key(phone: str) -> str:
    digits = phone_digits(phone)
    if len(digits) >= PHONE_KEY_DIGITS:
        return digits[-PHONE_KEY_DIGITS:]
    return digits if len(digits) >= MIN_PHONE_DIGITS else ""


def text_tokens(text: str) -> list[str]:
    """NFKC + casefold, '&' read as 'and', Unicode letter/digit tokens."""
    normalized = unicodedata.normalize("NFKC", text or "").casefold().replace("&", " and ")
    return _TOKEN.findall(normalized)


def name_tokens(name: str) -> list[str]:
    """Business-name tokens without a leading 'the' or trailing legal forms ('LLC', 'Co.', 'GmbH')."""
    tokens = text_tokens(_DOTTED_LLC.sub("llc", name or ""))
    if len(tokens) > 1 and tokens[0] == "the":
        tokens = tokens[1:]
    while len(tokens) > 1 and tokens[-1] in LEGAL_SUFFIXES:
        tokens = tokens[:-1]
    return tokens


def address_tokens(address: str) -> list[str]:
    """Address tokens with common street abbreviations unified ('Avenue' == 'Ave')."""
    return [ADDRESS_ABBREVIATIONS.get(token, token) for token in text_tokens(address)]


def street_line(address: str) -> str:
    """The first comma-separated part of an address that is not just a unit ('Suite 4, 100 Main St')."""
    for part in (address or "").split(","):
        tokens = address_tokens(part)
        if not tokens:
            continue
        if tokens[0] in UNIT_WORDS or part.strip().startswith("#"):
            continue
        return " ".join(tokens)
    return ""


_REGION_OR_POSTCODE = re.compile(r"^(?:[A-Z]{2}|[A-Z]{2}\s+\d{5}(?:-\d{4})?|\d{4,6}|[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2})$")
_COUNTRIES = frozenset(
    {
        "usa",
        "us",
        "united states",
        "uk",
        "united kingdom",
        "canada",
        "australia",
        "new zealand",
        "ireland",
        "india",
        "pakistan",
        "france",
        "germany",
        "spain",
        "italy",
        "netherlands",
        "mexico",
        "brazil",
    }
)


def city_of(address: str) -> str:
    """The city from a comma-separated address, or '' ('Suite 4, 100 Main St, Austin, TX 78701' -> 'Austin').

    Heuristic: trailing country names and state/postcode parts are dropped; the last remaining part
    is the city when a street part comes before it (or, for a single part, when a state or postcode
    was dropped and the part has no digits). Postcode tokens inside it ('London SW1A 2AA') are removed.
    """
    parts = [part.strip() for part in (address or "").split(",") if part.strip()]
    while parts and parts[-1].casefold() in _COUNTRIES:
        parts.pop()
    dropped_region = False
    while len(parts) > 1 and _REGION_OR_POSTCODE.match(parts[-1]):
        parts.pop()
        dropped_region = True
    if not parts:
        return ""
    last = parts[-1]
    if len(parts) == 1 and (not dropped_region or any(ch.isdigit() for ch in last)):
        return ""
    if address_tokens(last)[:1] and address_tokens(last)[0] in UNIT_WORDS:
        return ""
    return " ".join(word for word in last.split() if not any(ch.isdigit() for ch in word))
