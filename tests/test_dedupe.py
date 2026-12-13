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


def test_shared_hosts_never_merge_unrelated_businesses():
    # Audit probes D1/D2: two shops linking g.page / bit.ly / wa.me / directories were merged.
    shared = [
        ("https://g.page/shop-one", "https://g.page/shop-two"),
        ("https://bit.ly/aaa", "https://bit.ly/bbb"),
        ("https://maps.app.goo.gl/x1", "https://maps.app.goo.gl/x2"),
        ("https://wa.me/15125550101", "https://wa.me/15125550102"),
        ("https://linktr.ee/one", "https://linktr.ee/two"),
        ("https://www.tripadvisor.co.uk/a", "https://www.tripadvisor.com/b"),
        ("https://www.yellowpages.com/a", "https://www.yellowpages.com/b"),
        ("https://www.etsy.com/shop/a", "https://www.etsy.com/shop/b"),
        ("https://www.amazon.de/a", "https://www.amazon.de/b"),
        ("https://shop.wixsite.com/a", "https://shop.wixsite.com/b"),
    ]
    for one, two in shared:
        assert domain_key(one) == domain_key(two) == "", one
        assert len(dedupe([L("Shop One", one), L("Shop Two", two)]).unique) == 2


def test_chain_branches_sharing_a_domain_stay_separate():
    # Audit probe D3: same domain, different cities.
    austin = L("Acme Coffee", "https://acme-coffee.example", "(512) 555-0101", "1 Main St, Austin, TX")
    dallas = L("Acme Coffee", "https://acme-coffee.example/dallas", "(214) 555-0101", "1 Main St, Dallas, TX")
    same_city = L("Acme Coffee", "https://acme-coffee.example", "(512) 555-0109", "9 Oak Rd, Austin, TX")
    assert len(dedupe([austin, dallas, same_city]).unique) == 3


def test_franchise_hotline_merges_only_at_the_same_place():
    # Audit probe D4: franchise branches sharing a toll-free number were merged.
    north = L("Acme Plumbing North", phone="800-555-0100", address="1 North Rd, Austin")
    south = L("Acme Plumbing South", phone="(800) 555-0100", address="9 South Rd, Austin")
    relisted = L("Acme Plumbing (N. branch)", phone="1 800 555 0100", address="1 North Road, Austin, TX")
    result = dedupe([north, south, relisted])
    assert [x.business_name for x in result.unique] == ["Acme Plumbing North", "Acme Plumbing South"]
    assert result.duplicates[0].matched_on == "phone:8005550100" and result.duplicates[0].match is north


def test_a_local_phone_number_merges_even_when_addresses_differ():
    first = L("Golden Crust Bakery", phone="(206) 555-0105", address="88 Test Blvd, Seattle")
    second = L("Golden Crust Cafe", phone="206-555-0105", address="90 Test Blvd, Seattle")
    assert dedupe([first, second]).duplicates[0].match is first


def test_existing_leads_keep_their_location_for_the_branch_rule():
    existing = keys_for_existing([L("Acme Coffee", "https://acme-coffee.example", address="1 Main St, Austin")])
    result = dedupe(
        [
            L("Acme Coffee", "https://acme-coffee.example", address="5 Elm St, Dallas"),  # another branch
            L("Acme Coffee Co", "acme-coffee.example", address="1 Main Street"),  # the known one
        ],
        existing,
    )
    assert [x.address for x in result.unique] == ["5 Elm St, Dallas"]
    assert result.duplicates[0].against == "existing leads" and result.duplicates[0].match is None
