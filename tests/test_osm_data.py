import sqlite3

import pytest

from lead_scraper.osm_data import DATABASE_SCHEMA, OsmDatabaseSource, available_categories
from lead_scraper.sources import SearchQuery, SourceError


@pytest.fixture
def osm_db(tmp_path):
    path = tmp_path / "osm.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript(DATABASE_SCHEMA)
        db.executemany(
            "INSERT INTO metadata(key, value) VALUES (?, ?)",
            [
                ("coverage", "Pakistan"),
                ("built_at", "2026-12-13T00:00:00+00:00"),
                ("latest_object_timestamp", "2026-12-12T23:00:00+00:00"),
                ("business_records", "3"),
                ("records_with_city", "3"),
                ("records_with_website", "2"),
                ("records_with_phone", "2"),
            ],
        )
        records = [
            (
                "node",
                101,
                "Lahore Garden Restaurant",
                "amenity=restaurant",
                "amenity=restaurant",
                "https://restaurant.example",
                "+92 42 1234567",
                "12 Main Road",
                "Lahore",
                "lahore",
                "Pakistan",
                "pakistan",
                31.52,
                74.36,
                "2026-12-12T10:00:00+00:00",
            ),
            (
                "way",
                202,
                "Lahore Dental Clinic",
                "amenity=dentist",
                "amenity=dentist",
                "",
                "+92 42 7654321",
                "3 Model Town",
                "Lahore",
                "lahore",
                "Pakistan",
                "pakistan",
                31.49,
                74.32,
                "2026-12-11T09:00:00+00:00",
            ),
            (
                "node",
                303,
                "Rawalpindi Software Systems",
                "office=it",
                "office=it",
                "https://software.example",
                "",
                "",
                "Rawalpindi",
                "rawalpindi",
                "Pakistan",
                "pakistan",
                33.6,
                73.05,
                "2026-12-10T08:00:00+00:00",
            ),
        ]
        db.executemany(
            "INSERT INTO businesses (osm_type, osm_id, name, category, category_key, website, phone, address, "
            "city, city_key, country, country_key, latitude, longitude, updated_at) VALUES "
            "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            records,
        )
        db.execute("INSERT INTO business_fts(rowid, name, category, address) SELECT id, name, category, address FROM businesses")
    return path


def test_search_filters_real_fields_and_returns_osm_source_links(osm_db):
    result = OsmDatabaseSource(osm_db).fetch(SearchQuery(city="Lahore", country="Pakistan", category="restaurant"))

    assert [lead.business_name for lead in result.leads] == ["Lahore Garden Restaurant"]
    lead = result.leads[0]
    assert lead.category == "amenity=restaurant"
    assert lead.address == "12 Main Road"
    assert lead.website == "https://restaurant.example"
    assert lead.phone == "+92 42 1234567"
    assert lead.source_ref == "https://www.openstreetmap.org/node/101"
    assert any("ODbL" in note for note in result.notes)
    assert any("latest included osm object timestamp" in note.casefold() for note in result.notes)


def test_keyword_search_uses_names_and_source_categories(osm_db):
    result = OsmDatabaseSource(osm_db).fetch(SearchQuery(city="Rawalpindi", country="Pakistan", keyword="software"))

    assert [lead.business_name for lead in result.leads] == ["Rawalpindi Software Systems"]
    assert result.leads[0].category == "office=it"


def test_keyword_search_does_not_match_words_found_only_in_an_address(osm_db):
    with sqlite3.connect(osm_db) as db:
        db.execute(
            "INSERT INTO businesses (osm_type, osm_id, name, category, category_key, website, phone, address, "
            "city, city_key, country, country_key, latitude, longitude, updated_at) "
            "VALUES ('node', 404, 'Bank of Punjab', 'amenity=bank', 'amenity=bank', '', '', "
            "'Arfa Software Technology Park', 'Lahore', 'lahore', 'Pakistan', 'pakistan', 31.52, 74.36, '')"
        )
        db.execute(
            "INSERT INTO business_fts(rowid, name, category, address) "
            "SELECT id, name, category, address FROM businesses WHERE osm_id=404"
        )

    result = OsmDatabaseSource(osm_db).fetch(SearchQuery(city="Lahore", keyword="software"))

    assert result.leads == ()


def test_empty_search_is_honest_and_never_uses_synthetic_fallback(osm_db):
    result = OsmDatabaseSource(osm_db).fetch(SearchQuery(city="Lahore", country="Pakistan", category="software"))

    assert result.leads == ()


def test_search_requires_a_narrowing_term(osm_db):
    with pytest.raises(SourceError, match="Enter a city, category, or keyword"):
        OsmDatabaseSource(osm_db).fetch(SearchQuery(country="Pakistan"))


@pytest.mark.parametrize("field", ["keyword", "category", "city", "country", "location"])
def test_search_rejects_overlong_terms(osm_db, field):
    query = SearchQuery(**{field: "x" * 201})

    with pytest.raises(SourceError, match="200 characters or fewer"):
        OsmDatabaseSource(osm_db).fetch(query)


@pytest.mark.parametrize("query", [SearchQuery(location=",,,"), SearchQuery(keyword="!!!")])
def test_search_rejects_queries_that_normalize_to_no_filter(osm_db, query):
    with pytest.raises(SourceError, match="Enter a city, category, or keyword"):
        OsmDatabaseSource(osm_db).fetch(query)


def test_category_list_contains_only_database_values(osm_db):
    assert available_categories(osm_db) == ("amenity=dentist", "amenity=restaurant", "office=it")


def test_missing_database_is_reported_instead_of_falling_back(tmp_path):
    with pytest.raises(SourceError, match="database is missing"):
        OsmDatabaseSource(tmp_path / "missing.sqlite").fetch(SearchQuery())
