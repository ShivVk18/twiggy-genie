from datetime import UTC, datetime, time

import pytest
from sqlalchemy import event

from app.config import get_settings
from app.db import engine
from app.models import Restaurant, User
from app.services.geo import distance_km, eta_minutes, is_taking_orders
from app.services.search import Filters, _matches, search
from tests.helpers import Shopper, fails


@pytest.fixture
def me(client, session):
    return Shopper(client, session)


def dishes(result):
    return [dish for restaurant in result["restaurants"] for dish in restaurant["dishes"]]


SPICY = {"veg_only": True, "exclude_allergens": ["peanut"], "min_spice": 3, "max_price": 300}


@pytest.mark.parametrize(("extra", "expected"), [({}, 60), ({"max_eta": 30}, 13)])
def test_expected_counts(me, session, extra, expected):
    result = search(session, me.user, Filters(**SPICY, **extra)).model_dump()
    found = dishes(result)
    assert len(found) == result["total_dishes"] == expected
    for dish in found:
        assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
        assert dish["spice_level"] >= 3 and dish["price"] <= 300
        assert dish["eta_minutes"] <= extra.get("max_eta", 999)


def test_limit_comes_after_every_filter(me):
    result = me.search(**SPICY, max_eta=30, limit=5)
    assert len(dishes(result)) == 5
    assert result["total_dishes"] == 13
    assert len(dishes(me.search(**SPICY, max_eta=30))) == 13


@pytest.mark.parametrize("params", [{"cuisine": "Chinese"}, {"query": "chinese food"}])
def test_no_chinese_in_hyderabad(client, session, params):
    result = Shopper(client, session, city="Hyderabad").search(**params)
    assert result["restaurants"] == [] and result["total_dishes"] == 0
    assert "no Chinese restaurants in Hyderabad" in result["reason"]


def test_reason_says_how_long_the_fastest_takes(me):
    assert "The fastest match takes" in me.search(max_eta=1)["reason"]
    assert "Try removing one" in me.search(max_price=1)["reason"]
    assert me.search()["reason"] is None


@pytest.mark.parametrize(
    ("query", "fields", "expected"),
    [
        ("biryanis", ["Chicken Biryani"], True),
        ("BIRYANI", ["Biryanis"], True),
        ("dessert", ["Desserts"], True),
        ("curries", ["Prawn Curry"], True),
        ("masala dosas", ["Mysore Masala Dosa"], True),
        ("south dosa", ["Rava Dosa", "South Indian"], True),
        ("egg", ["Veggie Bowl"], False),
        ("dosa biryani", ["Rava Dosa"], False),
        ("%", ["Rava Dosa"], True),
    ],
)
def test_query_words(query, fields, expected):
    assert _matches(query, *fields) is expected


def test_dessert_finds_the_desserts_cuisine(me):
    for params in ({"query": "dessert"}, {"cuisine": "dessert"}):
        found = me.search(**params)["restaurants"]
        assert found and any(r["cuisine"] == "Desserts" for r in found)


def test_only_own_city_and_open_restaurants(me, session):
    def every_id(**filters):
        found = search(session, me.user, Filters(**filters)).restaurants
        assert {r.city for r in found} == {"Bengaluru"}
        return {r.id for r in found}

    assert len(every_id()) == 18
    assert every_id(include_closed=True) - every_id() == {"R013", "R091"}


def test_search_uses_one_query(me, session):
    user = me.user
    seen = []

    def record(*args):
        seen.append(args[2])

    event.listen(engine, "before_cursor_execute", record)
    search(session, user, Filters())
    event.remove(engine, "before_cursor_execute", record)
    assert len(seen) == 1


def test_descriptions_are_never_returned(client, session):
    for restaurant_id in ("R007", "R023"):  # both contain injections
        restaurant = session.get(Restaurant, restaurant_id)
        me = Shopper(client, session, city=restaurant.city)
        for path in (f"/restaurants/{restaurant_id}/menu", "/search?limit=100&include_closed=true"):
            text = me.call("GET", path).text
            assert "description" not in text and restaurant.description not in text


def test_menu(me):
    menu = me.call("GET", "/restaurants/R001/menu").json()["restaurant"]
    assert len(menu["dishes"]) == 25 and menu["dishes"][0]["id"] == "D0001"
    assert (menu["opens_at"], menu["closes_at"]) == ("10:00:00", "23:00:00")
    fails(me.call("GET", "/restaurants/R999/menu"), "RESTAURANT_NOT_FOUND", 404)


def test_menu_in_another_city_has_no_delivery_time(client, session):
    menu = Shopper(client, session, city="Pune").call("GET", "/restaurants/R001/menu").json()
    assert menu["restaurant"]["delivers_to_you"] is False
    assert menu["restaurant"]["dishes"][0]["eta_minutes"] is None


@pytest.mark.parametrize(
    "params",
    [{"limit": 0}, {"limit": 101}, {"exclude_allergens": "kiwi"}, {"max_prise": 300}],
)
def test_bad_filters_are_refused(me, params):
    assert me.call("GET", "/search", params=params).status_code == 422


@pytest.mark.parametrize("path", ["/search", "/cart", "/orders", "/restaurants/R001/menu"])
def test_login_is_needed(client, path):
    assert client.get(f"/api{path}").status_code == 401


def test_a_city_is_needed(client):
    body = {"email": "a@example.com", "password": "long enough", "name": "A"}
    token = client.post("/api/auth/signup", json=body).json()["token"]
    response = client.get("/api/search", headers={"Authorization": f"Bearer {token}"})
    fails(response, "CITY_MISSING")


def test_distance_and_delivery_time():
    # One degree of latitude is about 111.2 km.
    assert distance_km(12, 77, 13, 77) == pytest.approx(111.19, abs=0.01)
    user = User(email="", name="", city="Pune", lat=18.5, lng=73.8)
    here = Restaurant(city="Pune", lat=18.5, lng=73.8)
    assert eta_minutes(user, here, 15) == 15
    # 2.5 km at 25 km/h is 6 minutes. Anything over is rounded up.
    near = Restaurant(city="Pune", lat=18.5 + 2.51 / 111.19, lng=73.8)
    assert eta_minutes(user, near, 15) == 22


@pytest.mark.parametrize(
    ("opens", "closes", "utc", "expected"),
    [
        (10, 23, (4, 30), True),  # 10:00 in India
        (10, 23, (4, 29), False),
        (10, 23, (17, 30), False),  # 23:00
        (18, 2, (12, 30), True),  # 18:00
        (18, 2, (20, 29), True),  # 01:59, past midnight
        (18, 2, (20, 30), False),  # 02:00
        (18, 2, (6, 0), False),
    ],
)
def test_opening_hours(monkeypatch, opens, closes, utc, expected):
    restaurant = Restaurant(is_open=True, opens_at=time(opens), closes_at=time(closes))
    now = datetime(2026, 1, 5, *utc, tzinfo=UTC)
    assert is_taking_orders(restaurant, now)  # not enforced by default
    monkeypatch.setattr(get_settings(), "enforce_open_hours", True)
    assert is_taking_orders(restaurant, now) is expected
    restaurant.is_open = False
    assert not is_taking_orders(restaurant, now)


@pytest.mark.parametrize("query", ["spicy", "Spicy!", "some spicy food"])
def test_spicy_is_a_level_and_not_a_name(client, session, query):
    me = Shopper(client, session)
    expected = me.search(min_spice=3, limit=100)
    found = me.search(query=query, limit=100)
    assert found["total_dishes"] == expected["total_dishes"] > 0
    paneer = me.search(query="spicy paneer", limit=100)["restaurants"]
    dishes = [dish for restaurant in paneer for dish in restaurant["dishes"]]
    assert dishes and all(dish["spice_level"] >= 3 for dish in dishes)
    mild = me.search(query="spicy", min_spice=1, limit=100)
    assert mild["total_dishes"] > expected["total_dishes"]
