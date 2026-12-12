from lead_scraper.dedupe import dedupe, domain_key, keys_for_existing, lead_keys, name_key, phone_key
from lead_scraper.models import Lead


def L(name, website="", phone="", address=""):  # noqa: N802 -- short test factory
    return Lead(business_name=name, website=website, phone=phone, address=address)


def test_domain_key_ignores_www_scheme_path_and_shared_hosts():
    assert domain_key("https://www.Acme.example/contact") == "acme.example"
    assert domain_key("acme.example") == "acme.example"
    assert domain_key("https://www.facebook.com/acme") == ""
    assert domain_key("https://shop.wixsite.com/acme") == ""
    assert domain_key("") == ""


def test_phone_key_uses_last_ten_digits():
    assert phone_key("+1 (512) 555-0101") == phone_key("512.555.0101") == "5125550101"
    assert phone_key("555") == ""


def test_name_key_drops_legal_suffixes_and_keeps_location():
    assert name_key("Bright Smile Dental, LLC", "100 Example Ave, Austin") == name_key("bright smile dental", "100 Example Ave")
    assert name_key("Acme", "1 Main St") != name_key("Acme", "9 Other Rd")  # two branches are different businesses
    assert name_key("", "x") == ""


def test_lead_keys_only_includes_available_identities():
    assert lead_keys(L("Acme")) == {"name:acme|"}
    assert {k.split(":")[0] for k in lead_keys(L("Acme", "acme.example", "512-555-0101", "1 Main St"))} == {
        "domain",
        "phone",
        "name",
    }


def test_dedupe_keeps_first_and_reports_reason():
    a = L("Bright Smile Dental", "https://brightsmile.example", "(512) 555-0101")
    b = L("Bright Smile Dental, LLC", "www.brightsmile.example")  # same domain
    c = L("Golden Crust", "https://facebook.com/gc", "(206) 555-0105")
    d = L("Golden Crust Cafe", "https://facebook.com/gc-cafe", "206-555-0105")  # same phone, shared host ignored
    e = L("Unrelated", "https://other.example")
    result = dedupe([a, b, c, d, e])
    assert [x.business_name for x in result.unique] == ["Bright Smile Dental", "Golden Crust", "Unrelated"]
    assert [(x.lead.business_name, x.matched_on.split(":")[0], x.against) for x in result.duplicates] == [
        ("Bright Smile Dental, LLC", "domain", "earlier in this batch"),
        ("Golden Crust Cafe", "phone", "earlier in this batch"),
    ]


def test_dedupe_against_existing_leads():
    existing = keys_for_existing([L("Old Co", "https://oldco.example")])
    result = dedupe([L("Old Company", "oldco.example"), L("New Co", "newco.example")], existing)
    assert [x.business_name for x in result.unique] == ["New Co"]
    assert result.duplicates[0].against == "existing leads"


def test_dedupe_does_not_mutate_inputs():
    leads = (L("A", "a.example"), L("A", "a.example"))
    before = tuple(leads)
    dedupe(leads)
    assert leads == before


def test_dedupe_merges_formatting_variants_of_one_business():
    a = L("Acme Hardware", "https://acme-hw.example", "(512) 555-0101", "1 Main St, Austin")
    variants = [
        L("Acme Hardware Shop", "https://shop.acme-hw.example."),  # subdomain + trailing dot
        L("Acme Tools", phone="512-555-0101 ext. 7"),  # phone with extension
        L("ACME HARDWARE, INC.", address="1 Main Street, Austin, TX"),  # name + street spelling
    ]
    result = dedupe([a, *variants])
    assert [x.business_name for x in result.unique] == ["Acme Hardware"]
    assert [d.matched_on.split(":")[0] for d in result.duplicates] == ["domain", "phone", "name"]


def test_dedupe_merges_non_latin_names_at_the_same_address():
    result = dedupe([L("東京歯科", address="渋谷区1-2-3"), L("東京歯科", address="渋谷区1-2-3")])
    assert len(result.unique) == 1 and result.duplicates[0].matched_on.startswith("name:")
