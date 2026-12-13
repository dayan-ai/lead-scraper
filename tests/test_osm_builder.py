from tools.build_osm_dataset import _business_category


def test_business_category_accepts_commercial_tags():
    assert _business_category({"amenity": "restaurant"}) == "amenity=restaurant"
    assert _business_category({"office": "it"}) == "office=it"
    assert _business_category({"tourism": "hotel"}) == "tourism=hotel"
    assert _business_category({"leisure": "fitness_centre"}) == "leisure=fitness_centre"


def test_business_category_excludes_non_business_places():
    assert _business_category({"office": "government"}) == ""
    assert _business_category({"office": "association"}) == ""
    assert _business_category({"tourism": "attraction"}) == ""
    assert _business_category({"leisure": "park"}) == ""
    assert _business_category({"amenity": "atm"}) == ""
