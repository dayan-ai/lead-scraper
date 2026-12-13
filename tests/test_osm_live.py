import pytest

from lead_scraper import osm_live
from lead_scraper.osm_live import OsmHttpError, OsmLiveSource, overpass_filter
from lead_scraper.sources import SearchQuery, SourceError

AUSTIN = [{"boundingbox": ["30.09", "30.52", "-97.94", "-97.56"], "display_name": "Austin, Texas, United States"}]
ELEMENTS = {
    "elements": [
        {
            "type": "node",
            "id": 1,
            "tags": {
                "name": "Brodie Lane Dental",
                "amenity": "dentist",
                "website": "https://brodie-dental.example",
                "phone": "+1 512 555 0101",
                "addr:housenumber": "130",
                "addr:street": "Brodie Lane",
                "addr:city": "Austin",
            },
        },
        {"type": "way", "id": 2, "tags": {"name": "City Hall", "amenity": "townhall"}},  # not a business
        {"type": "node", "id": 3, "tags": {"name": "Bad Link Dental", "amenity": "dentist", "website": "javascript:alert(1)"}},
    ]
}


class FakeHttp:
    def __init__(self, overpass_responses):
        self.overpass_responses = list(overpass_responses)
        self.calls = []

    def __call__(self, url, data=None):
        self.calls.append((url, data))
        if "nominatim" in url:
            return AUSTIN
        response = self.overpass_responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_live_search_maps_real_business_tags_and_skips_non_businesses():
    http = FakeHttp([ELEMENTS])
    result = OsmLiveSource(http_get=http, sleep=lambda _s: None).fetch(
        SearchQuery(category="dentist", location="Austin, Texas", max_results=10)
    )
    assert [lead.business_name for lead in result.leads] == ["Brodie Lane Dental", "Bad Link Dental"]
    first = result.leads[0]
    assert first.website == "https://brodie-dental.example" and first.phone == "+1 512 555 0101"
    assert first.address == "130 Brodie Lane, Austin" and first.category == "amenity=dentist"
    assert result.leads[1].website == ""  # unsafe URL dropped by validation
    assert "ODbL" in result.notes[0] and "Austin, Texas" in result.notes[1]
    query = http.calls[-1][1].decode()
    assert "dentist" in query and "30.09" in query  # one bounded Overpass query


def test_live_search_needs_a_place_and_a_category_or_keyword():
    source = OsmLiveSource(http_get=FakeHttp([ELEMENTS]), sleep=lambda _s: None)
    with pytest.raises(SourceError, match="category"):
        source.fetch(SearchQuery(location="Austin"))
    with pytest.raises(SourceError, match="location"):
        source.fetch(SearchQuery(category="dentist"))


def test_country_sized_areas_are_refused():
    def http(url, data=None):
        return [{"boundingbox": ["23.6", "37.1", "60.8", "77.8"], "display_name": "Pakistan"}]

    with pytest.raises(SourceError, match="too large"):
        OsmLiveSource(http_get=http, sleep=lambda _s: None).fetch(SearchQuery(category="dentist", location="Pakistan"))


def test_busy_overpass_instance_falls_back_to_the_next(monkeypatch):
    monkeypatch.setattr(osm_live, "OVERPASS_URLS", ("https://a.example/api", "https://b.example/api"))
    busy = OsmHttpError(502, {}, "HTTP 502")
    http = FakeHttp([busy, busy, ELEMENTS])
    result = OsmLiveSource(http_get=http, sleep=lambda _s: None).fetch(SearchQuery(category="dentist", location="Austin X"))
    assert len(result.leads) == 2
    assert [url for url, _ in http.calls if "nominatim" not in url] == [
        "https://a.example/api",
        "https://a.example/api",
        "https://b.example/api",
    ]


def test_all_overpass_instances_busy_is_a_clear_error(monkeypatch):
    monkeypatch.setattr(osm_live, "OVERPASS_URLS", ("https://a.example/api",))
    busy = OsmHttpError(504, {}, "HTTP 504")
    with pytest.raises(SourceError, match="busy"):
        OsmLiveSource(http_get=FakeHttp([busy, busy]), sleep=lambda _s: None).fetch(
            SearchQuery(category="dentist", location="Austin Y")
        )


@pytest.mark.parametrize(
    ("category", "keyword", "expected"),
    [
        ("amenity=restaurant", "", '["amenity"="restaurant"]["name"]'),
        ("Dentist", "", '[~"^(amenity|shop|office|craft|healthcare|tourism|leisure)$"~"^dentist$"]["name"]'),
        (
            "",
            'Joe"s] Pizza',
            '[~"^(amenity|shop|office|craft|healthcare|tourism|leisure)$"~"."]["name"~"Joe\\ s\\ Pizza",i]["name"]',
        ),
    ],
)
def test_overpass_filters_are_built_from_validated_terms(category, keyword, expected):
    assert overpass_filter(category, keyword) == expected


@pytest.mark.parametrize("category", ["landuse=forest", 'amenity=x"];out;', "two words here!"])
def test_unsafe_or_non_business_categories_are_refused(category):
    with pytest.raises(SourceError):
        overpass_filter(category, "")
