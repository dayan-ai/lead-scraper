"""Read-only search over a locally preprocessed OpenStreetMap business database."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from contextlib import closing
from pathlib import Path

from .models import lead_from_mapping
from .sources import SearchQuery, SourceError, SourceResult

DEFAULT_DATABASE = Path(__file__).parent / "data" / "osm_pakistan.sqlite"
OSM_ATTRIBUTION_URL = "https://www.openstreetmap.org/copyright"
OSM_SOURCE_NAME = "OpenStreetMap (Pakistan, ODbL)"
QUESTIONABLE_NAME_FLAG = "questionable name (coordinates only)"
MAX_DATABASE_RESULTS = 10_000
MAX_SEARCH_TERM_LENGTH = 200
_WORD = re.compile(r"[^\w]+", re.UNICODE)
_COORDINATE_NAME = re.compile(r"^\s*\(?\s*([+-]?\d{1,2}\.\d+)\s*[,;\s]\s*([+-]?\d{1,3}\.\d+)\s*\)?\s*$")
DATABASE_SCHEMA = """
CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE businesses (
    id INTEGER PRIMARY KEY,
    osm_type TEXT NOT NULL,
    osm_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    category_key TEXT NOT NULL,
    website TEXT NOT NULL,
    phone TEXT NOT NULL,
    address TEXT NOT NULL,
    city TEXT NOT NULL,
    city_key TEXT NOT NULL,
    country TEXT NOT NULL,
    country_key TEXT NOT NULL,
    latitude REAL,
    longitude REAL,
    updated_at TEXT NOT NULL,
    UNIQUE(osm_type, osm_id)
);
CREATE INDEX businesses_location_category ON businesses(country_key, city_key, category_key);
CREATE INDEX businesses_osm_id ON businesses(osm_type, osm_id);
CREATE VIRTUAL TABLE business_fts USING fts5(name, category, address, content='businesses', content_rowid='id');
"""


def normalize_search_term(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def is_coordinate_only_name(value: str) -> bool:
    """Identify names that contain only a plausible latitude/longitude pair."""
    match = _COORDINATE_NAME.fullmatch(value)
    if match is None:
        return False
    latitude, longitude = (float(part) for part in match.groups())
    return abs(latitude) <= 90 and abs(longitude) <= 180


def _fts_query(value: str) -> str:
    terms = [term for term in _WORD.split(normalize_search_term(value)) if term]
    return " AND ".join(f'(name : "{term}"* OR category : "{term}"*)' for term in terms)


def _database_uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


class OsmDatabaseSource:
    """Search the packaged SQLite snapshot; no network access occurs during a search."""

    name = OSM_SOURCE_NAME

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else DEFAULT_DATABASE

    def metadata(self) -> dict[str, str]:
        if not self.path.is_file():
            raise SourceError("The OpenStreetMap database is missing; rebuild the packaged Pakistan dataset.")
        try:
            with closing(sqlite3.connect(_database_uri(self.path), uri=True)) as db:
                db.execute("PRAGMA query_only = ON")
                return dict(db.execute("SELECT key, value FROM metadata"))
        except sqlite3.Error as exc:
            raise SourceError(f"The OpenStreetMap database could not be read ({type(exc).__name__}).") from exc

    def fetch(self, query: SearchQuery) -> SourceResult:
        if not self.path.is_file():
            raise SourceError("The OpenStreetMap database is missing; rebuild the packaged Pakistan dataset.")
        for field, term in (
            ("keyword", query.keyword),
            ("category", query.category),
            ("city", query.city),
            ("country", query.country),
            ("location", query.location),
        ):
            if len(term) > MAX_SEARCH_TERM_LENGTH:
                raise SourceError(f"{field.capitalize()} must be {MAX_SEARCH_TERM_LENGTH} characters or fewer.")
        if not any((query.keyword.strip(), query.category.strip(), query.city.strip(), query.location.strip())):
            raise SourceError("Enter a city, category, or keyword to search the OpenStreetMap dataset.")

        city_filter = normalize_search_term(query.city) or None
        country_filter = normalize_search_term(query.country) or None
        location_city: str | None = None
        location_country: str | None = None
        location_single: str | None = None
        if query.location.strip():
            parts = [normalize_search_term(part) for part in query.location.split(",") if part.strip()]
            if len(parts) >= 2:
                location_city, location_country = parts[0], parts[-1]
            elif parts:
                location_single = parts[0]
        category_filter = normalize_search_term(query.category) or None
        keyword_query = _fts_query(query.keyword)
        if not any(
            (city_filter, country_filter, location_city, location_country, location_single, category_filter, keyword_query)
        ):
            raise SourceError("Enter a city, category, or keyword to search the OpenStreetMap dataset.")

        try:
            with closing(sqlite3.connect(_database_uri(self.path), uri=True)) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA query_only = ON")
                rows = db.execute(
                    "SELECT b.osm_type, b.osm_id, b.name, b.category, b.website, b.phone, b.address, "
                    "b.city, b.country FROM businesses b WHERE "
                    "(? IS NULL OR b.city_key = ?) AND "
                    "(? IS NULL OR b.country_key = ?) AND "
                    "(? IS NULL OR b.city_key = ?) AND "
                    "(? IS NULL OR b.country_key = ?) AND "
                    "(? IS NULL OR b.city_key = ? OR b.country_key = ?) AND "
                    "(? IS NULL OR instr(b.category_key, ?) > 0) AND "
                    "(? IS NULL OR b.id IN (SELECT rowid FROM business_fts WHERE business_fts MATCH ?)) AND "
                    "(? = 0 OR b.phone != '' OR b.website != '') "
                    "ORDER BY b.name COLLATE NOCASE, b.osm_type, b.osm_id LIMIT ?",
                    (
                        city_filter,
                        city_filter,
                        country_filter,
                        country_filter,
                        location_city,
                        location_city,
                        location_country,
                        location_country,
                        location_single,
                        location_single,
                        location_single,
                        category_filter,
                        category_filter,
                        keyword_query or None,
                        keyword_query or None,
                        int(query.require_business_contact),
                        MAX_DATABASE_RESULTS + 1,
                    ),
                ).fetchall()
                metadata = dict(db.execute("SELECT key, value FROM metadata"))
        except sqlite3.Error as exc:
            raise SourceError(f"The OpenStreetMap database search failed ({type(exc).__name__}).") from exc

        truncated = len(rows) > MAX_DATABASE_RESULTS
        rows = rows[:MAX_DATABASE_RESULTS]
        leads = tuple(
            lead_from_mapping(
                {
                    "business_name": row["name"],
                    "category": row["category"],
                    "website": row["website"],
                    "phone": row["phone"],
                    "address": row["address"],
                },
                source=self.name,
                source_ref=f"https://www.openstreetmap.org/{row['osm_type']}/{row['osm_id']}",
            )
            for row in rows
        )
        notes = [
            f"OpenStreetMap data © OpenStreetMap contributors, available under ODbL: {OSM_ATTRIBUTION_URL}.",
            f"Coverage: {metadata.get('coverage', 'unknown')}. Dataset built: {metadata.get('built_at', 'unknown')}.",
            f"Latest included OSM object timestamp: {metadata.get('latest_object_timestamp', 'unknown')}.",
            "City is assigned from OSM address tags or matching offline administrative boundaries; "
            "address is shown only when tagged.",
        ]
        if truncated:
            notes.append(f"Search results were capped at {MAX_DATABASE_RESULTS:,}; narrow the city or category.")
        return SourceResult(
            leads=leads,
            notes=tuple(notes),
            input_truncated=truncated,
        )


def available_categories(path: str | Path | None = None) -> tuple[str, ...]:
    """Return real category values from the local database, or an empty tuple if not installed."""
    database = Path(path) if path is not None else DEFAULT_DATABASE
    if not database.is_file():
        return ()
    try:
        with closing(sqlite3.connect(_database_uri(database), uri=True)) as db:
            db.execute("PRAGMA query_only = ON")
            return tuple(
                row[0]
                for row in db.execute(
                    "SELECT DISTINCT category FROM businesses WHERE category != '' ORDER BY category COLLATE NOCASE"
                )
            )
    except sqlite3.Error as exc:
        raise SourceError(f"The OpenStreetMap database could not be read ({type(exc).__name__}).") from exc


def database_summary(path: str | Path | None = None) -> dict[str, str]:
    """Metadata for the UI; errors are explicit instead of looking like an empty dataset."""
    database = Path(path) if path is not None else DEFAULT_DATABASE
    metadata = OsmDatabaseSource(database).metadata()
    metadata["database_size_bytes"] = str(database.stat().st_size)
    return metadata
