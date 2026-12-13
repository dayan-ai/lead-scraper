"""OpenStreetMap tag rules shared by the snapshot builder and the live OSM source."""

from __future__ import annotations

BUSINESS_TAGS = ("amenity", "shop", "office", "craft", "healthcare", "tourism", "leisure")
AMENITY_BUSINESSES = frozenset(
    {
        "restaurant",
        "cafe",
        "fast_food",
        "food_court",
        "bar",
        "pub",
        "ice_cream",
        "dentist",
        "doctors",
        "clinic",
        "pharmacy",
        "hospital",
        "veterinary",
        "bank",
        "bureau_de_change",
        "fuel",
        "car_wash",
        "car_repair",
        "car_rental",
        "post_office",
    }
)
NON_BUSINESS_VALUES = frozenset({"", "no", "none", "vacant", "disused", "yes"})
NON_BUSINESS_OFFICES = frozenset(
    {
        "administrative",
        "association",
        "charity",
        "diplomatic",
        "educational_institution",
        "foundation",
        "government",
        "ngo",
        "political_party",
        "public",
        "religion",
    }
)
BUSINESS_TOURISM = frozenset(
    {"apartment", "camp_site", "caravan_site", "guest_house", "hostel", "hotel", "motel", "resort", "chalet"}
)
BUSINESS_LEISURE = frozenset(
    {"amusement_arcade", "bowling_alley", "dance", "escape_game", "fitness_centre", "golf_course", "sauna", "sports_centre"}
)
ADDRESS_TAGS = (
    "addr:unit",
    "addr:housenumber",
    "addr:street",
    "addr:place",
    "addr:suburb",
    "addr:district",
    "addr:city",
    "addr:postcode",
    "addr:state",
    "addr:country",
)


def business_category(tags: dict[str, str]) -> str:
    """The first business-like ``key=value`` tag, or '' when the object is not a business."""
    for key in BUSINESS_TAGS:
        value = tags.get(key, "").strip()
        if value.casefold() in NON_BUSINESS_VALUES:
            continue
        if key == "amenity" and value.casefold() not in AMENITY_BUSINESSES:
            continue
        if key == "office" and value.casefold() in NON_BUSINESS_OFFICES:
            continue
        if key == "tourism" and value.casefold() not in BUSINESS_TOURISM:
            continue
        if key == "leisure" and value.casefold() not in BUSINESS_LEISURE:
            continue
        return f"{key}={value}"
    return ""


def address_from_tags(tags: dict[str, str]) -> str:
    """A one-line postal address from ``addr:*`` tags (only what is tagged)."""
    parts: list[str] = []
    house = " ".join(part for part in (tags.get("addr:housenumber", ""), tags.get("addr:street", "")) if part)
    if house:
        parts.append(house)
    parts.extend(tags[key] for key in ADDRESS_TAGS if key not in {"addr:housenumber", "addr:street"} and tags.get(key))
    return ", ".join(dict.fromkeys(parts))
