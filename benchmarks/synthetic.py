"""Deterministic synthetic lead data with KNOWN duplicate groups, for benchmarking de-duplication.

Every record carries the id of the real-world business (``entity``) it describes and the
scenario that produced it. Records with the same entity are duplicates; everything else is
a distinct business that must stay separate. All names, ``.example`` domains and 555-01xx
phone numbers are fictional.

Scenarios
  unique        one listing of a business
  exact         the same listing twice
  format        listings of one business with formatting differences (legal suffix, case,
                '&'/'and', phone punctuation, 'www.'/path, 'Avenue'/'Ave', postcode present or not)
  subdomain     a second listing on a subdomain / 'm.' / trailing-dot host of the same site
  phone_format  a second listing found only through the phone ('+1', extension), name reworded
  chain         branches of one brand: same name and website, different addresses -> SEPARATE
  franchise     franchisees sharing a toll-free number, different addresses -> SEPARATE
  shared_host   different businesses whose website is a social/short-link/directory page -> SEPARATE
  near_miss     different businesses with near-identical names on the same street -> SEPARATE
  hard          a true duplicate the rules cannot see (typo in the name, or a country code on a
                short national number, with no other shared key) -> expected to be MISSED
"""

from __future__ import annotations

import random
from dataclasses import dataclass, replace

from lead_scraper.models import Lead

_ADJECTIVES = (
    "Bright Cedar Golden Harbor Iron Lakeview Maple Northwind Oak Pine Quartz Riverbend Silver Summit Sunrise "
    "Willow Amber Birch Copper Elm Falcon Granite Hazel Juniper Laurel Meadow Orchard Redwood Sage Spruce"
).split()
_NOUNS = (
    "Smile Crust Ledger Anvil Fern Grove Harbor Lantern Bridge Compass Beacon Hollow Ridge Stone Field "
    "Brook Crown Gate Path Peak Point Square Trail Vale Wharf Yard Bay Creek Dale Glen"
).split()
_CATEGORIES = (
    ("Dental", "Dentist"),
    ("Bakery", "Bakery"),
    ("Legal Group", "Law firm"),
    ("HVAC", "HVAC contractor"),
    ("Hair Studio", "Hair salon"),
    ("Fitness", "Gym"),
    ("Accounting", "Accounting firm"),
    ("Veterinary", "Veterinarian"),
    ("Plumbing", "Plumber"),
    ("Coffee House", "Cafe"),
)
_STREETS = ("Example", "Sample", "Demo", "Test", "Placeholder", "Mock", "Fixture", "Stub")
_SUFFIXES = (("Ave", "Avenue"), ("St", "Street"), ("Rd", "Road"), ("Blvd", "Boulevard"), ("Dr", "Drive"))
_CITIES = (
    ("Austin", "TX", "787"),
    ("Seattle", "WA", "981"),
    ("Denver", "CO", "802"),
    ("Boston", "MA", "021"),
    ("Chicago", "IL", "606"),
    ("Portland", "OR", "972"),
    ("Phoenix", "AZ", "850"),
    ("Atlanta", "GA", "303"),
)
_SHARED_HOSTS = (
    "https://www.facebook.com/{slug}",
    "https://bit.ly/{slug}",
    "https://g.page/{slug}",
    "https://www.yelp.com/biz/{slug}",
    "https://linktr.ee/{slug}",
    "https://maps.app.goo.gl/{slug}",
)
SCENARIO_WEIGHTS = (
    ("unique", 40),
    ("exact", 5),
    ("format", 15),
    ("subdomain", 7),
    ("phone_format", 7),
    ("chain", 7),
    ("franchise", 5),
    ("shared_host", 7),
    ("near_miss", 5),
    ("hard", 2),
)


@dataclass(frozen=True)
class LabelledLead:
    lead: Lead
    entity: str  # ground truth: records with the same entity are the same business
    scenario: str


class _Factory:
    """Hands out unique, fictional names, phones and addresses."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.counter = 0
        self.used_names: set[str] = set()

    def next_id(self) -> int:
        self.counter += 1
        return self.counter

    def name(self) -> tuple[str, str]:
        while True:
            adjective, noun = self.rng.choice(_ADJECTIVES), self.rng.choice(_NOUNS)
            label, category = self.rng.choice(_CATEGORIES)
            name = f"{adjective} {noun} {label}"
            if name in self.used_names:
                name = f"{name} {len(self.used_names)}"
            self.used_names.add(name)
            return name, category

    def phone(self) -> tuple[str, str, str]:
        index = self.next_id()
        area, line = 201 + (index // 100) % 700, index % 100
        return f"({area}) 555-01{line:02d}", f"{area}.555.01{line:02d}", f"+1 {area} 555 01{line:02d} ext. 2"

    def address(self, city_index: int | None = None) -> tuple[str, str]:
        number = self.next_id()
        street, (short, long) = self.rng.choice(_STREETS), self.rng.choice(_SUFFIXES)
        city, state, zip3 = _CITIES[self.rng.randrange(len(_CITIES)) if city_index is None else city_index]
        postcode = f"{zip3}{number % 100:02d}"
        return f"{number} {street} {short}, {city}, {state} {postcode}", f"{number} {street} {long}, {city}, {state}"


def _slug(name: str) -> str:
    return "-".join(name.casefold().split())


def _group(scenario: str, f: _Factory) -> list[tuple[Lead, int]]:
    """Leads for one scenario, each with a local entity number (same number = same business)."""
    name, category = f.name()
    phone, phone_dots, phone_intl = f.phone()
    address, address_long = f.address()
    site = f"https://{_slug(name)}.example"
    base = Lead(business_name=name, category=category, website=site, phone=phone, address=address)
    if scenario == "unique":
        return [(base, 0)]
    if scenario == "exact":
        return [(base, 0), (replace(base), 0)]
    if scenario == "format":
        variants = [
            replace(base, business_name=f"{name}, LLC", website=f"www.{_slug(name)}.example/contact", phone=phone_dots),
            replace(base, business_name=name.upper().replace(" & ", " AND "), website="", address=address_long),
            replace(base, business_name=f"The {name} Inc.", website=f"http://{_slug(name)}.example", phone=""),
        ]
        return [(base, 0)] + [(v, 0) for v in f.rng.sample(variants, f.rng.randint(1, 3))]
    if scenario == "subdomain":
        host = f.rng.choice((f"shop.{_slug(name)}.example", f"m.{_slug(name)}.example", f"{_slug(name)}.example."))
        return [(base, 0), (replace(base, business_name=f"{name} Online", website=f"https://{host}/", phone="", address=""), 0)]
    if scenario == "phone_format":
        return [(base, 0), (replace(base, business_name=f"{name} Clinic Desk", website="", phone=phone_intl, address=""), 0)]
    if scenario == "chain":
        branches = []
        for index in range(f.rng.randint(2, 4)):
            branch_address, _ = f.address(city_index=index % len(_CITIES))
            branch_phone, _, _ = f.phone()
            branches.append((replace(base, phone=branch_phone, address=branch_address), index))
        return branches
    if scenario == "franchise":
        hotline = f"800-555-01{f.next_id() % 100:02d}"
        return [
            (replace(base, business_name=f"{name} {area}", website="", phone=hotline, address=f.address()[0]), index)
            for index, area in enumerate(("North", "South", "East")[: f.rng.randint(2, 3)])
        ]
    if scenario == "shared_host":
        shops = []
        for index, pattern in enumerate(f.rng.sample(_SHARED_HOSTS, 3)):
            shop_name, shop_category = (name, category) if index == 0 else f.name()
            shop_phone, _, _ = f.phone()
            shared = pattern.format(slug=f"page{f.next_id()}")
            shops.append((Lead(business_name=shop_name, category=shop_category, website=shared, phone=shop_phone,
                               address=f.address()[0]), index))  # fmt: skip
        return shops
    if scenario == "near_miss":
        street_line = address.split(",")[0]
        number = int(street_line.split()[0])
        twin_address = address.replace(f"{number} ", f"{number + 2} ", 1)
        twin_phone, _, _ = f.phone()
        twin_name = name.replace(name.split()[1], name.split()[1] + "s", 1)
        twin = Lead(business_name=twin_name, category=category, website=f"https://{_slug(twin_name)}.example",
                    phone=twin_phone, address=twin_address)  # fmt: skip
        return [(base, 0), (twin, 1)]
    if scenario == "hard":
        typo = name[:2] + name[3] + name[2] + name[4:]  # swapped letters
        if f.rng.random() < 0.5:
            return [(base, 0), (replace(base, business_name=typo, website="", phone="", address=address), 0)]
        local = f"6{f.next_id() % 1000:03d} 01{f.next_id() % 100:02d}"
        first = replace(base, website="", phone=local, address="")
        return [(first, 0), (replace(first, business_name=f"{name} Studio", phone=f"+65 {local}"), 0)]
    raise ValueError(f"unknown scenario {scenario!r}")


def generate(n_records: int, *, seed: int = 7) -> list[LabelledLead]:
    """``n_records`` labelled leads (deterministic for a given seed), shuffled."""
    rng = random.Random(seed)
    factory = _Factory(rng)
    names, weights = zip(*SCENARIO_WEIGHTS, strict=True)
    records: list[LabelledLead] = []
    group = 0
    while len(records) < n_records:
        scenario = rng.choices(names, weights)[0]
        group += 1
        records.extend(LabelledLead(lead, f"g{group}-{local}", scenario) for lead, local in _group(scenario, factory))
    records = records[:n_records]
    rng.shuffle(records)
    return records
