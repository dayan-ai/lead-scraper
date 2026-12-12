import pytest

from lead_scraper.grounding import check_draft
from lead_scraper.models import Lead

LEAD = Lead(
    business_name="Acme Dental",
    category="Dentist",
    website="https://www.acme-dental.example",
    phone="(512) 555-0101",
    address="1 Main St, Austin, TX 78701",
    rating=4.8,
    reviews_count=1500,
)


@pytest.mark.parametrize(
    "draft",
    [
        "Hi Acme Dental team, congratulations on the 4.8 rating from 1,500 reviews.",
        "What's the best way to reach the front desk?",
        "Your site acme-dental.example mentions online booking; could a reminder flow help?",
        "Two-way texting could confirm appointments, writing on behalf of our team.",
        "I can call the office at 512-555-0101 if that is easier.",
    ],
)
def test_grounded_drafts_are_not_flagged(draft):
    assert check_draft(draft, LEAD) == ()


@pytest.mark.parametrize(
    ("draft", "flags"),
    [
        ("Clinics like yours cut no-shows by 40%.", ("figure",)),  # audit probe A1 phrasings
        ("That saves about forty percent of admin time.", ("figure",)),
        ("We doubled bookings for three practices.", ("figure",)),
        ("Over 200 clinics already use it.", ("figure",)),
        ("It costs just $49 a month.", ("figure",)),
        ("You are the #1 dentist in Austin.", ("claim",)),  # "1" also appears in the address
        ("An award-winning, top-rated practice!", ("claim",)),
        ("Book a demo at https://calendly.example/me", ("url",)),
        ("Reply to jo@agency.example.", ("email",)),
        ("Call me on (737) 555-0199.", ("phone",)),
    ],
)
def test_ungrounded_content_is_flagged(draft, flags):
    assert check_draft(draft, LEAD) == flags
