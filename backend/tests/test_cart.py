from concurrent.futures import ThreadPoolExecutor

import pytest

from app.models import Dish, Restaurant
from tests.helpers import Shopper, fails, ids_in


@pytest.fixture
def me(client, session):
    return Shopper(client, session)


def quantities(cart):
    return {item["dish_id"]: item["quantity"] for item in cart["items"]}


def test_add_change_and_clear(me, session):
    me.add("D0001", 2)
    cart = me.add("D0001").json()
    assert quantities(cart) == {"D0001": 3}
    assert cart["total"] == 343 * 3

    cart = me.add("D0002").json()
    second = session.get(Dish, "D0002")
    assert cart["total"] == 343 * 3 + second.price
    assert cart == me.cart()

    cart = me.call("PATCH", "/cart/items/D0001", json={"quantity": 1}).json()
    assert quantities(cart) == {"D0001": 1, "D0002": 1}
    cart = me.call("PATCH", "/cart/items/D0001", json={"quantity": 0}).json()
    assert quantities(cart) == {"D0002": 1}
    assert me.call("DELETE", "/cart").json() == {
        "restaurant": None, "items": [], "total": 0, "eta_minutes": None,
    }  # fmt: skip


def test_delivery_time_uses_the_slowest_dish_once(me, session):
    menu = me.call("GET", "/restaurants/R001/menu").json()["restaurant"]["dishes"]
    fast, slow = (f(menu, key=lambda d: d["eta_minutes"]) for f in (min, max))
    assert fast["eta_minutes"] < slow["eta_minutes"]
    me.add(fast["id"], 5)
    assert me.add(slow["id"]).json()["eta_minutes"] == slow["eta_minutes"]


def test_a_second_restaurant_is_refused(me, session):
    me.add("D0001")
    before = me.cart()
    bengaluru = ids_in(session, Restaurant, city="Bengaluru", is_open=True)
    other = ids_in(session, Dish, restaurant_id=bengaluru[1])[0]
    fails(me.add(other), "DIFFERENT_RESTAURANT")
    assert me.cart() == before
    me.call("DELETE", "/cart")
    assert me.add(other).status_code == 200


def test_closed_and_far_restaurants_are_refused(client, session, me):
    fails(me.add(ids_in(session, Dish, restaurant_id="R013")[0]), "RESTAURANT_CLOSED")
    fails(Shopper(client, session, city="Pune").add("D0001"), "OUT_OF_AREA")
    fails(me.add("D9999"), "DISH_NOT_FOUND", 404)
    assert me.cart()["items"] == []


@pytest.mark.parametrize("quantity", [0, -1, 51, 10**30])
def test_quantity_limits(me, quantity):
    fails(me.add("D0001", quantity), "INVALID_QUANTITY", 422)


def test_quantity_limit_counts_what_is_already_there(me):
    me.add("D0001", 50)
    fails(me.add("D0001"), "INVALID_QUANTITY", 422)
    body = {"quantity": 51}
    fails(me.call("PATCH", "/cart/items/D0001", json=body), "INVALID_QUANTITY", 422)
    assert quantities(me.cart()) == {"D0001": 50}


def test_changing_a_dish_that_is_not_there(me):
    response = me.call("PATCH", "/cart/items/D0001", json={"quantity": 2})
    fails(response, "DISH_NOT_IN_CART", 404)


def test_a_closed_restaurants_dish_can_be_reduced_but_not_increased(me, session):
    me.add("D0001", 2)
    session.get(Restaurant, "R001").is_open = False
    session.commit()
    fails(me.call("PATCH", "/cart/items/D0001", json={"quantity": 3}), "RESTAURANT_CLOSED")
    assert me.call("PATCH", "/cart/items/D0001", json={"quantity": 1}).status_code == 200


@pytest.mark.parametrize("extra", [{"price": 1}, {"total": 1}, {"user_id": "x"}])
def test_the_request_cannot_set_a_price_or_user(me, extra):
    body = {"dish_id": "D0001"} | extra
    assert me.call("POST", "/cart/items", json=body).status_code == 422


def test_a_zero_byte_in_an_id_is_refused(me):
    assert me.add("D\x00").status_code == 422
    assert me.call("GET", "/restaurants/R%00/menu").status_code == 422


def test_carts_are_separate(client, session, me):
    me.add("D0001")
    assert Shopper(client, session).cart()["items"] == []


def test_adding_at_the_same_moment_loses_nothing(me):
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda _: me.add("D0001").status_code, range(8)))
    assert codes == [200] * 8
    assert quantities(me.cart()) == {"D0001": 8}
