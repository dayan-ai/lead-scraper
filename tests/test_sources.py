import pytest

from lead_scraper.sources import (
    MAX_CSV_BYTES,
    MAX_CSV_ROWS,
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
    # The file has person-level columns (Email, First_Name), so its generic URL/Phone are not read (NF-1).
    assert result.leads[0].website == "" and result.leads[0].phone == ""
    assert result.rejected[0].ref == "list.csv:row 3" and "missing business name" in result.rejected[0].reason
    assert result.notes == ("ignored columns that may hold personal data: Email, First_Name, Phone, URL",)
    assert all("owner@" not in str(lead.to_row()) and "Pat" not in str(lead.to_row()) for lead in result.leads)


def test_csv_source_filters_by_keyword_and_location():
    assert [x.business_name for x in CsvSource(text=CSV).fetch(SearchQuery(keyword="dent")).leads] == ["Acme Dental"]
    assert [x.business_name for x in CsvSource(text=CSV).fetch(SearchQuery(location="seattle")).leads] == ["Beta Bistro"]
    assert [x.business_name for x in CsvSource(text=CSV).fetch(SearchQuery(category="dentist")).leads] == ["Acme Dental"]
    assert [x.business_name for x in CsvSource(text=CSV).fetch(SearchQuery(city="Austin")).leads] == ["Acme Dental"]


def test_contact_filter_applies_to_csv_and_sample_sources(tmp_path, monkeypatch):
    text = "business_name,website,phone\nNo Contact,,\nPhone Only,,+92 300 1234567\nWebsite Only,https://website.example,\n"
    query = SearchQuery(require_business_contact=True)
    sample_path = tmp_path / "sample.csv"
    sample_path.write_text(text, encoding="utf-8")
    monkeypatch.setattr("lead_scraper.sources.SAMPLE_PATH", sample_path)

    csv_names = [lead.business_name for lead in CsvSource(text=text).fetch(query).leads]
    sample_names = [lead.business_name for lead in SampleSource().fetch(query).leads]

    assert csv_names == sample_names == ["Phone Only", "Website Only"]


def test_search_query_keeps_legacy_third_positional_max_results():
    query = SearchQuery("dentist", "Lahore", 5)
    assert query.max_results == 5 and query.keyword == "dentist" and query.location == "Lahore"


def test_csv_source_errors_are_readable(tmp_path):
    with pytest.raises(SourceError, match="business-name column"):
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


def test_contact_export_reads_the_company_not_the_persons_name():
    # Audit probe C1: "Name" used to be read as the business name.
    text = "Name,Company,Email,Phone\nJane Doe,Acme Dental,jane@acme.example,(512) 555-0101\n"
    result = CsvSource(text=text).fetch(SearchQuery())
    assert [lead.business_name for lead in result.leads] == ["Acme Dental"]
    assert "Jane" not in str(result.leads[0].to_row())
    assert result.notes == ("ignored columns that may hold personal data: Email, Name, Phone",)


def test_people_only_export_is_refused_with_the_accepted_headers():
    # Audit probe C2: "Title" used to become the business name ("Chief Executive Officer").
    with pytest.raises(SourceError) as exc:
        CsvSource(text="First Name,Last Name,Title\nJane,Doe,Chief Executive Officer\n").fetch(SearchQuery())
    message = str(exc.value)
    assert "Accepted headers: business_name, business, company, company_name" in message
    assert "First Name, Last Name, Title" in message and "rename it to business_name" in message


@pytest.mark.parametrize("header", ["E-mail", "Job Title", "Mobile Phone", "Contact Person", "Full Name"])
def test_personal_headers_are_reported_in_any_spelling(header):
    # Audit probe C7: "E-mail" was never reported because the hyphen became "_".
    result = CsvSource(text=f"Business Name,{header}\nAcme,secret value\n").fetch(SearchQuery())
    assert result.notes == (f"ignored columns that may hold personal data: {header}",)
    assert "secret value" not in str(result.leads[0].to_row())


def test_unparseable_csv_is_a_source_error_naming_the_row():
    # Audit probe C3: a field over the csv module's limit raised an uncaught _csv.Error.
    text = "business_name,category\nAcme,Dentist\nBeta," + "x" * 200_000 + "\n"
    with pytest.raises(SourceError, match=r"row 3 could not be parsed \(field larger than field limit"):
        CsvSource(text=text, label="big.csv").fetch(SearchQuery())


def test_row_cap_is_reported_not_silent():
    # Audit probe C4: matches after row 10,000 were dropped with no note.
    rows = [f"Filler {i},Bakery" for i in range(MAX_CSV_ROWS)] + ["Late Dental,Dentist"] * 5
    result = CsvSource(text="business_name,category\n" + "\n".join(rows)).fetch(SearchQuery(keyword="dent"))
    assert result.leads == () and result.input_truncated
    assert "only the first 10,000 data rows were read" in result.notes[-1]
    exact = CsvSource(text="business_name\n" + "\n".join(f"B{i}" for i in range(MAX_CSV_ROWS))).fetch(SearchQuery())
    assert not exact.input_truncated and len(exact.leads) == MAX_CSV_ROWS


def test_contact_export_generic_url_and_phone_are_not_read():
    # A LinkedIn-style connections export: URL is the member's profile, and a contact list's
    # Phone is the person's own number. Neither may become a business field (NF-1).
    text = (
        "First Name,Last Name,URL,Email Address,Company,Position,Phone\n"
        "Jane,Doe,https://www.linkedin.com/in/jane-doe-123,jane@example.com,Acme Dental,Owner,+1 512 555 0101\n"
    )
    result = CsvSource(text=text).fetch(SearchQuery())
    (lead,) = result.leads
    assert lead.business_name == "Acme Dental"
    assert lead.website == "" and lead.phone == ""
    assert "URL" in result.notes[0] and "Phone" in result.notes[0]


def test_contact_export_still_reads_explicit_business_columns():
    text = "Name,Company,Website,Business Phone\nJane Doe,Acme Dental,acme-dental.example,(512) 555-0101\n"
    (lead,) = CsvSource(text=text).fetch(SearchQuery()).leads
    assert lead.website == "https://acme-dental.example"
    assert lead.phone == "(512) 555-0101"


def test_business_list_without_person_columns_reads_generic_url_and_phone():
    text = "Company,URL,Phone\nAcme Dental,acme-dental.example,(512) 555-0101\n"
    (lead,) = CsvSource(text=text).fetch(SearchQuery()).leads
    assert lead.website == "https://acme-dental.example"
    assert lead.phone == "(512) 555-0101"
