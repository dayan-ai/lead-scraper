"""Offline guardrail for drafts: flag content that is not grounded in the lead's own record.

Flags (``check_draft`` returns them sorted):

  figure     a number, percentage, amount of money, multiplier or number word ("40%",
             "$5,000", "3x", "forty", "doubled", "dozens") that does not appear in the
             lead's record (its rating "4.8" or "212 reviews" is fine)
  url        a link or domain other than the lead's own website
  email      any e-mail address (the tool never collects them, so any address is invented)
  phone      a phone number other than the lead's listed one
  claim      superlatives, rankings, awards and guarantees ("best", "#1", "award-winning",
             "guaranteed", "leading") -- the prompt forbids them and a listing cannot support them
  truncated  added by the AI enricher when the model hit its token limit or the reply was cut

This is a heuristic biased towards flagging: a flag means "a person must check this line",
not "this line is wrong". It cannot recognise an invented qualitative claim that uses none of
its trigger words ("your patients love the new waiting room"). ``evals/`` measures its
precision and recall on a labelled set of synthetic drafts.
"""

from __future__ import annotations

import re

from .models import Lead
from .normalize import normalize_host, phone_key, registrable_domain

FLAG_FIGURE = "figure"
FLAG_URL = "url"
FLAG_EMAIL = "email"
FLAG_PHONE = "phone"
FLAG_CLAIM = "claim"
FLAG_TRUNCATED = "truncated"
ALL_FLAGS = (FLAG_CLAIM, FLAG_EMAIL, FLAG_FIGURE, FLAG_PHONE, FLAG_TRUNCATED, FLAG_URL)

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", re.UNICODE)
_URL = re.compile(
    r"\bhttps?://[^\s<>\"')]+"
    r"|\bwww\.[^\s<>\"')]+"
    r"|\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:com|net|org|io|co|ai|app|dev|biz|info|us|uk|ca|au|de|fr|in|pk|nz|za|example|shop|store|site|online|page|link|me|ly|gl|ee)\b",
    re.IGNORECASE,
)
# Seven or more digits with phone punctuation, e.g. "(512) 555-0101" or "+44 20 7946 0958".
_PHONE = re.compile(r"\+?\(?\d[\d\s().\-]{5,}\d")
_MONEY_OR_PERCENT = re.compile(r"[$€£¥₹]\s?\d|\d\s?%", re.IGNORECASE)
_NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
_NUMBER_WORDS = re.compile(
    r"\b(?:two(?!-way)|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty"
    r"|sixty|seventy|eighty|ninety|hundreds?|thousands?|millions?|billions?|dozens?|double[ds]?|doubling"
    r"|triple[ds]?|tripling|twice|thrice|half|halved?|percent|per\s+cent)\b",
    re.IGNORECASE,
)
_CLAIMS = re.compile(
    r"\bbest\b(?!\s+(?:way|time|times|regards|wishes|person|people|contact|day|days))"
    r"|#\s?1\b|\bnumber\s+one\b|\bno\.\s?1\b"
    r"|\btop[-\s](?:rated|ranked|notch|\d+|ten|five)\b|\bhighest[-\s]rated\b"
    r"|\baward[-\s]winning\b|\bawards?\b|\bguarantee[ds]?\b|\bproven\b"
    r"|\bleading\b|\bworld[-\s]class\b|\bbest[-\s]in[-\s]class\b|\brenowned\b|\bfamous\b|\bvoted\b"
    r"|\bmost\s+(?:popular|trusted|loved|reviewed|recommended)\b|\bthe\s+only\b"
    r"|\bunbeatable\b|\bunmatched\b|\bunrivall?ed\b|\bfastest\b|\bcheapest\b|\blargest\b|\bbiggest\b",
    re.IGNORECASE,
)


def _canonical_number(text: str) -> str:
    """'1,500' -> '1500'; '4.80' -> '4.8'; '5.0' -> '5'."""
    number = text.replace(",", "")
    if "." in number:
        number = number.rstrip("0").rstrip(".")
    return number


def _record_text(lead: Lead) -> str:
    fields = (lead.business_name, lead.category, lead.website, lead.phone, lead.address)
    figures = (lead.rating, lead.reviews_count)
    return " ".join([*fields, *(str(value) for value in figures if value is not None)])


def _record_numbers(lead: Lead) -> set[str]:
    return {_canonical_number(match) for match in _NUMBER.findall(_record_text(lead))}


def _ungrounded_urls(text: str, lead: Lead) -> bool:
    own = registrable_domain(normalize_host(lead.website))
    record = _record_text(lead).casefold()
    for match in _URL.findall(text):
        link = match.rstrip(".,;:!?")
        if (own and registrable_domain(normalize_host(link)) == own) or link.casefold() in record:
            continue
        return True
    return False


def _ungrounded_phones(text: str, lead: Lead) -> bool:
    own = phone_key(lead.phone)
    candidates = (match for match in _PHONE.findall(text) if len(re.sub(r"\D", "", match)) >= 7)
    return any(not own or phone_key(match) != own for match in candidates)


def _ungrounded_figures(text: str, lead: Lead) -> bool:
    if _NUMBER_WORDS.search(text) or _MONEY_OR_PERCENT.search(text):
        return True  # number words, money and percentages never come from a listing
    known = _record_numbers(lead)
    return any(_canonical_number(number) not in known for number in _NUMBER.findall(text))


def check_draft(text: str, lead: Lead) -> tuple[str, ...]:
    """The grounding flags for one draft text written about ``lead`` (empty when nothing is flagged)."""
    flags: set[str] = set()
    if _EMAIL.search(text):
        flags.add(FLAG_EMAIL)
    without_emails = _EMAIL.sub(" ", text)
    if _ungrounded_urls(without_emails, lead):
        flags.add(FLAG_URL)
    without_links = _URL.sub(" ", without_emails)
    if _ungrounded_phones(without_links, lead):
        flags.add(FLAG_PHONE)
    if _ungrounded_figures(_PHONE.sub(" ", without_links), lead):
        flags.add(FLAG_FIGURE)
    if _CLAIMS.search(text):
        flags.add(FLAG_CLAIM)
    return tuple(sorted(flags))
