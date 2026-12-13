import pytest

from lead_scraper.normalize import name_tokens, normalize_host, phone_key, registrable_domain, street_line


@pytest.mark.parametrize(
    ("website", "host"),
    [
        ("https://www.Acme.example/contact", "acme.example"),
        ("https://acme.example.", "acme.example"),  # audit probe D8: trailing dot
        ("https://m.acme.example", "acme.example"),
        ("https://bücher.example", "xn--bcher-kva.example"),  # audit probe D10: IDN
        ("https://www.example", "www.example"),  # "www" is the name here, not a prefix
        ("javascript:alert(1)", ""),
        ("", ""),
    ],
)
def test_normalize_host(website, host):
    assert normalize_host(website) == host


@pytest.mark.parametrize(
    ("host", "domain"),
    [
        ("shop.acme.example", "acme.example"),  # audit probe D7: subdomain
        ("acme.co.uk", "acme.co.uk"),
        ("a.b.acme.co.uk", "acme.co.uk"),
        ("acme.com.au", "acme.com.au"),
        ("192.168.1.10", "192.168.1.10"),
        ("localhost", ""),
    ],
)
def test_registrable_domain_uses_the_multi_part_suffix_list(host, domain):
    assert registrable_domain(host) == domain


@pytest.mark.parametrize(
    ("phone", "key"),
    [
        ("(512) 555-0101 ext. 22", "5125550101"),  # audit probe D9: extension
        ("512-555-0101 x22", "5125550101"),
        ("512.555.0101 #4", "5125550101"),
        ("+1 (512) 555-0101", "5125550101"),
        ("+44 20 7946 0958", "2079460958"),
        ("020 7946 0958", "2079460958"),
        ("6123 4567", "61234567"),  # 8-digit national number: all digits
        ("555-012", ""),  # too short to identify a business
        ("", ""),
    ],
)
def test_phone_key(phone, key):
    assert phone_key(phone) == key


def test_name_tokens_are_unicode_aware_and_only_strip_trailing_legal_forms():
    assert name_tokens("東京歯科") == ["東京歯科"]  # audit probe D13: no key at all before
    assert name_tokens("Bäckerei Müller") != name_tokens("Bäckerei Möller")  # audit probe D5
    assert name_tokens("PC Repair Shop") == ["pc", "repair", "shop"]  # audit probe D6
    assert name_tokens("The Acme Co., L.L.C.") == ["acme"]
    assert name_tokens("Oak & Anvil") == name_tokens("oak and anvil")
    assert name_tokens("ＡＣＭＥ Dental") == ["acme", "dental"]  # NFKC: full-width letters


def test_street_line_skips_units_and_unifies_abbreviations():
    assert street_line("Suite 4, 100 Main Street, Austin, TX") == "100 main st"
    assert street_line("#12, 9 North Avenue") == "9 n ave"
    assert street_line("") == ""
