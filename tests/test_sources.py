import pytest

from lead_scraper.sources import (
    MAX_CSV_BYTES,
    CsvSource,
    SampleSource,
    SearchQuery,
    SourceError,
)

CSV = (
    "Company Name,Industry,URL,Phone,Address,Rating,Reviews,Email,First_Name\n"
    'Acme Dental,Dentist,acme.example,(512) 555-0101,"1 Main St, Austin, TX",4.5,10,owner@acme.example,Pat\n'
    ",Dentist,x.example,,,,,,\n"
    'Beta Bistro,Restaurant,beta.example,(206) 555-0102,"2 Pike St, Seattle, WA",4.1,20,,\n'
)


def test_search_query_validates_max_results():
    with pytest.raises(ValueError):
        SearchQuery(max_results=0)
    with pytest.raises(ValueError):
        SearchQuery(max_results=10_001)


def test_csv_source_maps_aliases_rejects_bad_rows_and_ignores_personal_columns():
    result = CsvSource(text=CSV, label="list.csv").fetch(SearchQuery(max_results=50))
    assert [lead.business_name for lead in result.leads] == ["Acme Dental", "Beta Bistro"]
    assert result.leads[0].website == "https://acme.example"
    assert result.rejected[0].ref == "list.csv:row 3" and "missing business name" in result.rejected[0].reason
    assert result.notes == ("ignored columns that may hold personal data: Email, First_Name",)
    assert all("owner@" not in str(lead.to_row()) and "Pat" not in str(lead.to_row()) for lead in result.leads)


def test_csv_source_filters_by_keyword_and_location_and_caps_results():
    assert [x.business_name for x in CsvSource(text=CSV).fetch(SearchQuery(keyword="dent")).leads] == ["Acme Dental"]
    assert [x.business_name for x in CsvSource(text=CSV).fetch(SearchQuery(location="seattle")).leads] == ["Beta Bistro"]
    assert len(CsvSource(text=CSV).fetch(SearchQuery(max_results=1)).leads) == 1


def test_csv_source_errors_are_readable(tmp_path):
    with pytest.raises(SourceError, match="business name column"):
        CsvSource(text="foo,bar\n1,2\n").fetch(SearchQuery())
    with pytest.raises(SourceError, match="not found"):
        CsvSource(tmp_path / "missing.csv").fetch(SearchQuery())
    with pytest.raises(SourceError, match="UTF-8"):
        CsvSource(text=b"name\n\xff\xfe\n").fetch(SearchQuery())
    big = tmp_path / "big.csv"
    big.write_bytes(b"name\n" + b"x" * (MAX_CSV_BYTES + 1))
    with pytest.raises(SourceError, match="larger than"):
        CsvSource(big).fetch(SearchQuery())
    with pytest.raises(ValueError):
        CsvSource()


def test_sample_source_is_synthetic_and_bundled():
    result = SampleSource().fetch(SearchQuery(max_results=100))
    assert len(result.leads) >= 20
    assert all(lead.source == "sample (synthetic)" for lead in result.leads)
    hosts = {lead.website.split("/")[2] for lead in result.leads if lead.website and "facebook" not in lead.website}
    assert all(h.endswith(".example") for h in hosts)  # RFC 2606 reserved names only
    assert all("555-01" in lead.phone for lead in result.leads if lead.phone)
