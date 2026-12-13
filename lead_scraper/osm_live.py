"""Live business discovery from OpenStreetMap: Nominatim geocoding + one Overpass API query.

Free and permitted under the OSM usage policies when used gently: requests identify the app
(User-Agent), Nominatim is called at most once per second and geocodes are cached, each search
covers one bounded area (a city or district, not a country) and sends a single Overpass query.
Data © OpenStreetMap contributors, ODbL (https://www.openstreetmap.org/copyright).
Set OSM_NOMINATIM_URL / OSM_OVERPASS_URL to use your own instances, and OSM_CONTACT to the
contact URL or e-mail that should appear in the User-Agent.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from functools import lru_cache
from types import SimpleNamespace
from typing import Any

from . import __version__
from .http_policy import RateLimiter, with_retries
from .models import LeadValidationError, lead_from_mapping
from .osm_tags import BUSINESS_TAGS, address_from_tags, business_category
from .sources import Rejected, SearchQuery, SourceError, SourceResult

NOMINATIM_URL = os.environ.get("OSM_NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
# Public instances, tried in order when one is overloaded (they often return 504/502 under load).
OVERPASS_URLS = tuple(
    url.strip()
    for url in os.environ.get(
        "OSM_OVERPASS_URL",
        "https://overpass-api.de/api/interpreter,https://overpass.kumi.systems/api/interpreter,"
        "https://overpass.private.coffee/api/interpreter",
    ).split(",")
    if url.strip()
)
DEFAULT_CONTACT = "https://github.com/dayan-ai/lead-scraper"
MAX_AREA_DEGREES = 1.0  # ~110 km: one city or district per search, never a whole country
OVERPASS_TIMEOUT_S = 25
HTTP_TIMEOUT_S = 40
MAX_LIVE_RESULTS = 300
MAX_TERM_LENGTH = 100
OSM_ATTRIBUTION = "OpenStreetMap data © OpenStreetMap contributors, ODbL: https://www.openstreetmap.org/copyright"
_SAFE_TERM = re.compile(r"[^\w\s&'.-]", re.UNICODE)
_TAG_VALUE = re.compile(r"^[a-z0-9_:;-]{1,60}$")

HttpGet = Callable[[str, bytes | None], Any]
_nominatim_limit = RateLimiter(1.1)
_overpass_limit = RateLimiter(2.0)


class OsmHttpError(Exception):
    """An HTTP failure shaped like SDK errors so the shared retry policy (status, Retry-After) applies."""

    def __init__(self, status: int, headers: dict[str, str], message: str) -> None:
        super().__init__(message)
        self.status_code = status
        self.response = SimpleNamespace(status_code=status, headers=headers)


def _user_agent() -> str:
    return f"lead-scraper/{__version__} (+{os.environ.get('OSM_CONTACT', DEFAULT_CONTACT)})"


def _http_json(url: str, data: bytes | None = None) -> Any:
    request = urllib.request.Request(url, data=data, headers={"User-Agent": _user_agent(), "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT_S) as response:  # noqa: S310 - fixed https endpoints
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise OsmHttpError(
            exc.code, dict(exc.headers or {}), f"HTTP {exc.code} from {urllib.parse.urlsplit(url).netloc}"
        ) from exc
    except json.JSONDecodeError as exc:  # an overloaded server may answer with an HTML error page
        raise ConnectionError(f"unexpected non-JSON reply from {urllib.parse.urlsplit(url).netloc}") from exc
    except urllib.error.URLError as exc:
        raise ConnectionError(f"could not reach {urllib.parse.urlsplit(url).netloc}: {exc.reason}") from exc


def clean_term(value: str) -> str:
    """Letters, digits, spaces and a little punctuation; safe inside an Overpass string."""
    return " ".join(_SAFE_TERM.sub(" ", value or "").split())[:MAX_TERM_LENGTH]


def overpass_filter(category: str, keyword: str) -> str:
    """Overpass tag filters for a category (``key=value`` or a bare value such as ``dentist``) and/or a name keyword."""
    keys = "|".join(BUSINESS_TAGS)
    parts: list[str] = []
    category = category.strip().casefold()
    if category:
        if "=" in category:
            key, _, value = (part.strip() for part in category.partition("="))
            if key not in BUSINESS_TAGS or not _TAG_VALUE.match(value):
                raise SourceError(f"Category must look like 'amenity=restaurant' with a key from: {', '.join(BUSINESS_TAGS)}.")
            parts.append(f'["{key}"="{value}"]')
        else:
            value = category.replace(" ", "_")
            if not _TAG_VALUE.match(value):
                raise SourceError("Category must be a single OSM value such as 'dentist' or 'amenity=dentist'.")
            parts.append(f'[~"^({keys})$"~"^{value}$"]')
    else:
        parts.append(f'[~"^({keys})$"~"."]')
    term = clean_term(keyword)
    if term:
        parts.append(f'["name"~"{re.escape(term)}",i]')
    return "".join(parts) + '["name"]'


class OsmLiveSource:
    """Search OpenStreetMap live for businesses in one place (city/district)."""

    name = "OpenStreetMap live (ODbL)"

    def __init__(self, http_get: HttpGet | None = None, sleep: Callable[[float], None] | None = None) -> None:
        self._http = http_get or _http_json
        self._retry_kwargs: dict[str, Any] = {"sleep": sleep} if sleep else {}

    def _call(self, limiter: RateLimiter, url: str, data: bytes | None = None, attempts: int = 3) -> Any:
        def once() -> Any:
            limiter.acquire()
            return self._http(url, data)

        return with_retries(once, attempts=attempts, **self._retry_kwargs)

    def _overpass(self, data: bytes) -> Any:
        last: BaseException | None = None
        for url in OVERPASS_URLS:
            try:
                return self._call(_overpass_limit, url, data, attempts=2)
            except (OsmHttpError, ConnectionError, TimeoutError) as exc:
                last = exc
        raise SourceError(f"OpenStreetMap search servers are busy; try again shortly ({last}).")

    def geocode(self, place: str) -> tuple[float, float, float, float, str]:
        return _geocode_cached(self, clean_term(place))

    def _geocode(self, place: str) -> tuple[float, float, float, float, str]:
        if not place:
            raise SourceError("Enter a target location (city, and country if ambiguous) for live OpenStreetMap search.")
        url = NOMINATIM_URL + "?" + urllib.parse.urlencode({"q": place, "format": "jsonv2", "limit": 1})
        found = self._call(_nominatim_limit, url)
        if not found:
            raise SourceError(f"OpenStreetMap could not find the location '{place}'.")
        south, north, west, east = (float(v) for v in found[0]["boundingbox"])
        if north - south > MAX_AREA_DEGREES or east - west > MAX_AREA_DEGREES:
            raise SourceError(f"'{place}' covers too large an area for one search; enter a city or district instead.")
        return south, west, north, east, str(found[0].get("display_name", place))

    def fetch(self, query: SearchQuery) -> SourceResult:
        place = query.location.strip() or ", ".join(p for p in (query.city.strip(), query.country.strip()) if p)
        if not (query.category.strip() or query.keyword.strip()):
            raise SourceError("Enter a business category (e.g. dentist) or a name keyword for live search.")
        filters = overpass_filter(query.category, query.keyword)
        south, west, north, east, display = self.geocode(place)
        limit = min(MAX_LIVE_RESULTS, max(query.max_results * 3, 30))
        ql = f"[out:json][timeout:{OVERPASS_TIMEOUT_S}];nwr{filters}({south},{west},{north},{east});out tags {limit};"
        payload = self._overpass(urllib.parse.urlencode({"data": ql}).encode())
        elements = payload.get("elements", []) if isinstance(payload, dict) else []
        leads, rejected = [], []
        for element in elements:
            tags = element.get("tags") or {}
            ref = f"https://www.openstreetmap.org/{element.get('type', 'node')}/{element.get('id', '')}"
            category = business_category(tags)
            if not category:
                continue
            try:
                leads.append(
                    lead_from_mapping(
                        {
                            "business_name": tags.get("name", ""),
                            "category": category,
                            "website": tags.get("website") or tags.get("contact:website") or tags.get("url") or "",
                            "phone": tags.get("phone") or tags.get("contact:phone") or "",
                            "address": address_from_tags(tags),
                        },
                        source=self.name,
                        source_ref=ref,
                    )
                )
            except LeadValidationError as exc:
                rejected.append(Rejected(ref=ref, reason=str(exc)))
        notes = (OSM_ATTRIBUTION, f"Searched live within: {display}.")
        return SourceResult(tuple(leads), tuple(rejected), notes, input_truncated=len(elements) >= limit)


@lru_cache(maxsize=256)
def _geocode_cached(source: OsmLiveSource, place: str) -> tuple[float, float, float, float, str]:
    return source._geocode(place)
