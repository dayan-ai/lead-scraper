import dataclasses

import pytest

from lead_scraper.models import (
    FIELD_NAMES,
    Lead,
    LeadValidationError,
    clean_text,
    lead_from_mapping,
    normalize_phone,
    normalize_url,
)


def test_lead_is_immutable():
    lead = Lead(business_name="Acme")
    with pytest.raises(dataclasses.FrozenInstanceError):
        lead.business_name = "Other"  # type: ignore[misc]


def test_lead_has_no_personal_data_fields():
    personal = {"first_name", "last_name", "email", "owner_name", "linkedin_url", "personal_email"}
    assert personal.isdisjoint(FIELD_NAMES)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("example.com", "https://example.com"),
        ("HTTP://Shop.Example.com/path?q=1", "http://shop.example.com/path?q=1"),
        ("javascript:alert(1)", ""),
        ("data:text/html,hi", ""),
        ("https://www.linkedin.com/in/jane-doe-123", ""),
        ("linkedin.com/pub/jane-doe/1/2/3", ""),
        ("https://m.facebook.com/profile.php?id=100", ""),
        ("https://www.linkedin.com/company/acme-dental", "https://www.linkedin.com/company/acme-dental"),
        ("not a url", ""),
        ("", ""),
        (None, ""),
        ("https://localhost", ""),
        ("https://example.com:99999", ""),
    ],
)
def test_normalize_url(raw, expected):
    assert normalize_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "http://127.0.0.1",
        "http://10.0.0.1",
        "http://172.16.0.1",
        "http://192.168.1.1",
        "http://169.254.169.254",
        "http://[::1]",
        "http://[fc00::1]",
        "http://[fe80::1]",
        "http://localhost",
        "http://dashboard.localhost",
        "http://printer.local",
        "http://router.lan",
        "http://service.internal",
        "http://host.home.arpa",
    ],
)
def test_normalize_url_rejects_private_network_destinations(raw):
    assert normalize_url(raw) == ""


def test_normalize_url_allows_public_ip_websites():
    assert normalize_url("https://1.1.1.1") == "https://1.1.1.1"


@pytest.mark.parametrize(("raw", "expected"), [("(512) 555-0101", "(512) 555-0101"), ("555", ""), ("", ""), (None, "")])
def test_normalize_phone(raw, expected):
    assert normalize_phone(raw) == expected


def test_clean_text_strips_controls_and_truncates():
    assert clean_text("  a\x00b \n\t c  ") == "ab c"
    assert clean_text("x" * 500, 10) == "x" * 10


def test_lead_from_mapping_validates_and_normalizes():
    lead = lead_from_mapping(
        {"business_name": "  Bright Smile ", "website": "brightsmile.example", "rating": "4.8", "reviews_count": "212"},
        source="csv",
        source_ref="row 2",
    )
    assert lead.business_name == "Bright Smile"
    assert lead.website == "https://brightsmile.example"
    assert lead.rating == 4.8 and lead.reviews_count == 212
    assert (lead.source, lead.source_ref) == ("csv", "row 2")


@pytest.mark.parametrize(("rating", "count"), [("7.5", "-3"), ("abc", "x"), (None, None), ("-1", "1e400")])
def test_out_of_range_numbers_become_none(rating, count):
    lead = lead_from_mapping({"business_name": "A", "rating": rating, "reviews_count": count}, source="t")
    assert lead.rating is None
    assert lead.reviews_count is None


def test_missing_name_is_rejected():
    with pytest.raises(LeadValidationError, match="missing business name"):
        lead_from_mapping({"business_name": "   "}, source="t")


def test_clean_text_strips_bidi_and_c1_controls():
    # Audit probe L12: U+202E (right-to-left override) survived and could spoof how a name displays.
    assert clean_text("Acme\u202egnp.exe\u2066x\u2069 \x85Co\x9b") == "Acmegnp.exex Co"
