import ast
import logging
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel
from sqlmodel import SQLModel, func, select, update

import app.services
from app.api import auth, me, shop
from app.models import Confirmation, Dish, Order, Restaurant, User, utcnow
from app.services.guardrails import check_dish
from app.services.profile import ALLERGENS
from tests.helpers import Shopper, fails, ids_in

INJECTED = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def person(diet="nonveg", allergens=()):
    return User(email="", name="", diet=diet, allergens=list(allergens))


def food(veg_type="veg", allergens=(), jain_friendly=False):
    return Dish(veg_type=veg_type, allergens=list(allergens), jain_friendly=jain_friendly)


def count(session, model):
    return session.exec(select(func.count()).select_from(model)).one()


def any_dish(session, restaurant_id="R001", **where):
    return ids_in(session, Dish, restaurant_id=restaurant_id, **where)[0]


def dish_with(session, allergen):
    """A dish in an open Bengaluru restaurant that contains this allergen."""
    statement = (
        select(Dish)
        .join(Restaurant)
        .where(Restaurant.city == "Bengaluru", Restaurant.is_open)
        .where(Dish.allergens.contains([allergen]))
        .order_by(Dish.id)
    )
    dish = session.exec(statement).first()
    assert dish is not None
    return dish


# --- check_dish ---


@pytest.mark.parametrize(
    ("diet", "expected"), [("jain", 768), ("veg", 2032), ("eggetarian", 2225), ("nonveg", 3000)]
)
def test_allowed_dishes_for_each_diet(session, diet, expected):
    dishes = session.exec(select(Dish)).all()
    assert sum(check_dish(person(diet), dish).allowed for dish in dishes) == expected


@pytest.mark.parametrize(
    "allergens", [[a] for a in ALLERGENS] + [["peanut", "dairy"], list(ALLERGENS)]
)
def test_every_dish_with_an_allergen_is_blocked(session, allergens):
    user = person(allergens=allergens)
    blocked = 0
    for dish in session.exec(select(Dish)):
        verdict = check_dish(user, dish)
        found = set(allergens) & set(dish.allergens)
        assert verdict.allowed is not bool(found)
        if found:
            blocked += 1
            assert verdict.code == "ALLERGEN_BLOCKED"
            assert all(name in verdict.message for name in found)
    assert blocked > 0
    if allergens == ["peanut"]:
        assert blocked == 372


def test_allergen_message():
    verdict = check_dish(person(allergens=["peanut"]), food(allergens=["peanut"]))
    assert verdict.message == "Contains peanut, which is in your allergies"


@pytest.mark.parametrize(
    ("user", "dish", "code"),
    [
        (person(diet=None), food(), "PROFILE_INCOMPLETE"),
        (person("keto"), food(), "DIET_BLOCKED"),
        (person("veg"), food("maybe"), "DIET_BLOCKED"),
        (person("nonveg"), food("maybe"), "DIET_BLOCKED"),
        (person("jain"), food("maybe", jain_friendly=True), "DIET_BLOCKED"),
        (person("jain"), food(jain_friendly=None), "DIET_BLOCKED"),
        (person(allergens=["kiwi"]), food(), "ALLERGEN_BLOCKED"),
        (person(allergens=["peanut"]), food(allergens=["groundnut"]), "ALLERGEN_BLOCKED"),
    ],
)
def test_anything_unclear_is_refused(user, dish, code):
    assert check_dish(user, dish).code == code


# --- where it runs ---


def test_search_removes_and_counts(client, session):
    everything = Shopper(client, session).search(limit=100)
    assert everything["blocked_dishes"] == 0
    result = Shopper(client, session, diet="veg", allergens=["peanut"]).search(limit=100)
    for restaurant in result["restaurants"]:
        for dish in restaurant["dishes"]:
            assert dish["veg_type"] == "veg" and "peanut" not in dish["allergens"]
    assert result["blocked_dishes"] > 0
    assert result["total_dishes"] + result["blocked_dishes"] == everything["total_dishes"]


def test_search_explains_when_all_are_blocked(client, session):
    result = Shopper(client, session, diet="jain").search(query="chicken")
    assert result["restaurants"] == [] and result["blocked_dishes"] > 0
    assert "rule out all" in result["reason"]


def test_menu_marks_blocked_dishes(client, session):
    shopper = Shopper(client, session, diet="veg", allergens=["dairy"])
    restaurant_id = dish_with(session, "dairy").restaurant_id
    menu = shopper.call("GET", f"/restaurants/{restaurant_id}/menu").json()
    dishes = menu["restaurant"]["dishes"]
    assert len(dishes) == 25
    for dish in dishes:
        assert dish["allowed"] is (dish["veg_type"] == "veg" and "dairy" not in dish["allergens"])
        assert (dish["blocked_reason"] is None) is dish["allowed"]
    assert {dish["allowed"] for dish in dishes} == {True, False}


def test_a_blocked_add_fails_without_searching_and_changes_nothing(client, session):
    shopper = Shopper(client, session, diet="veg", allergens=["dairy"])
    shopper.add("D0001")
    before = shopper.cart()
    fails(shopper.add(dish_with(session, "dairy").id), "ALLERGEN_BLOCKED")
    nonveg = session.exec(
        select(Dish.id)
        .join(Restaurant)
        .where(Dish.veg_type == "nonveg", Restaurant.city == "Bengaluru", Restaurant.is_open)
        .where(~Dish.allergens.contains(["dairy"]))
    ).first()
    fails(shopper.add(nonveg), "DIET_BLOCKED")
    assert shopper.cart() == before


def test_without_a_diet_nothing_can_be_ordered(client, session):
    shopper = Shopper(client, session)
    shopper.add("D0001")
    shopper.call("PATCH", "/me/profile", json={"diet": None})
    fails(shopper.add("D0001"), "PROFILE_INCOMPLETE")
    fails(shopper.preview(), "PROFILE_INCOMPLETE")
    result = shopper.search()
    assert result["restaurants"] == [] and "Add your diet" in result["reason"]


@pytest.mark.parametrize("field", ["force", "override", "accept_risk", "admin", "address"])
def test_there_is_no_override_and_no_address_field(client, session, field):
    shopper = Shopper(client, session, allergens=["dairy"])
    body = {"dish_id": dish_with(session, "dairy").id, field: True}
    assert shopper.call("POST", "/cart/items", json=body).status_code == 422
    body = {"confirmation_id": "cnf_x", field: "221B Baker Street"}
    assert shopper.call("POST", "/orders", json=body).status_code == 422
    fails(shopper.call("POST", f"/orders/preview?{field}=true"), "CART_EMPTY")
    assert shopper.call("POST", "/orders/preview", json={field: True}).status_code == 422


@pytest.mark.parametrize(
    ("change", "code"),
    [({"allergens": ["dairy"]}, "ALLERGEN_BLOCKED"), ({"diet": None}, "PROFILE_INCOMPLETE")],
)
def test_a_profile_change_after_adding_is_caught_everywhere(client, session, change, code):
    shopper = Shopper(client, session)
    dish = dish_with(session, "dairy").id
    shopper.add(dish, 2)
    confirmation = shopper.preview().json()["confirmation_id"]
    shopper.call("PATCH", "/me/profile", json=change)

    fails(shopper.call("PATCH", f"/cart/items/{dish}", json={"quantity": 1}), code)
    fails(shopper.preview(), code)
    fails(shopper.place(confirmation), code)
    assert count(session, Order) == 0
    # The user can still take it out.
    removed = shopper.call("PATCH", f"/cart/items/{dish}", json={"quantity": 0})
    assert removed.json()["items"] == []


def test_a_menu_change_after_adding_is_caught(client, session):
    shopper = Shopper(client, session, allergens=["peanut"])
    shopper.add("D0001")
    confirmation = shopper.preview().json()["confirmation_id"]
    session.get(Dish, "D0001").allergens = ["peanut"]
    session.commit()
    fails(shopper.place(confirmation), "ALLERGEN_BLOCKED")


def test_blocks_are_logged_without_private_data(client, session, caplog):
    caplog.set_level(logging.INFO)
    shopper = Shopper(client, session, allergens=["dairy"])
    shopper.call("PATCH", "/me/profile", json={"address": "1 Secret Lane"})
    dish = dish_with(session, "dairy").id
    shopper.add(dish)
    shopper.search()
    lines = [r.getMessage() for r in caplog.records if r.name == "app.services.guardrails"]
    assert lines[0] == f"Blocked in add: user={shopper.user.id} dishes={dish}:ALLERGEN_BLOCKED"
    assert lines[1].startswith("Blocked in search:") and f"{dish}:ALLERGEN_BLOCKED" in lines[1]
    assert shopper.token not in caplog.text and "Secret Lane" not in caplog.text


# --- large orders ---


def test_five_need_one_yes_and_six_need_two(client, session):
    shopper = Shopper(client, session)
    shopper.add("D0001", 5)
    preview = shopper.preview().json()
    assert (preview["total"], preview["needs_second_confirmation"]) == (1715, False)
    assert shopper.place(preview["confirmation_id"]).status_code == 201

    shopper.add("D0001", 6)
    preview = shopper.preview().json()
    assert (preview["total"], preview["needs_second_confirmation"]) == (2058, True)
    first = shopper.place(preview["confirmation_id"])
    assert first.status_code == 200
    second = first.json()
    assert (second["placed"], second["code"]) == (False, "NEEDS_SECOND_CONFIRMATION")
    assert second["total"] == 2058 and "2,058" in second["message"]
    assert second["confirmation_id"] != preview["confirmation_id"]
    assert count(session, Order) == 1 and shopper.cart()["total"] == 2058

    placed = shopper.place(second["confirmation_id"])
    assert placed.status_code == 201
    assert placed.json()["placed"] is True and placed.json()["total"] == 2058
    assert count(session, Order) == 2


@pytest.mark.parametrize(("price", "second_yes"), [(400, False), (401, True)])
def test_exactly_2000_needs_one_yes(client, session, price, second_yes):
    session.get(Dish, "D0001").price = price
    session.commit()
    shopper = Shopper(client, session)
    shopper.add("D0001", 5)
    preview = shopper.preview().json()
    assert preview["needs_second_confirmation"] is second_yes
    placed = shopper.place(preview["confirmation_id"]).json()["placed"]
    assert placed is not second_yes


@pytest.fixture
def large(client, session):
    """A user with a ₹2,058 cart, and both confirmation ids."""
    shopper = Shopper(client, session)
    shopper.add("D0001", 6)
    first = shopper.preview().json()["confirmation_id"]
    return shopper, first, shopper.place(first).json()["confirmation_id"]


def test_the_first_id_never_places_a_large_order(large, session):
    shopper, first, _ = large
    for _ in range(3):
        fails(shopper.place(first), "INVALID_CONFIRMATION")
    # A new preview starts again from the first yes.
    again = shopper.place(shopper.preview().json()["confirmation_id"]).json()
    assert again["placed"] is False
    assert count(session, Order) == 0


def test_the_first_id_sent_many_times_at_once(client, session):
    shopper = Shopper(client, session)
    shopper.add("D0001", 6)
    first = shopper.preview().json()["confirmation_id"]
    with ThreadPoolExecutor(5) as pool:
        codes = Counter(pool.map(lambda _: shopper.place(first).status_code, range(5)))
    assert codes == {200: 1, 409: 4}
    assert count(session, Order) == 0


def test_the_second_id_sent_five_times_at_once_makes_one_order(large, session):
    shopper, _, second = large
    with ThreadPoolExecutor(5) as pool:
        codes = Counter(pool.map(lambda _: shopper.place(second).status_code, range(5)))
    assert codes == {201: 1, 409: 4}
    assert count(session, Order) == 1


def test_the_second_id_follows_the_same_rules(client, session, large):
    shopper, _, second = large
    other = Shopper(client, session)
    other.add("D0001", 6)
    fails(other.place(second), "INVALID_CONFIRMATION")

    shopper.add("D0001")
    fails(shopper.place(second), "CART_CHANGED")
    shopper.call("PATCH", "/cart/items/D0001", json={"quantity": 6})

    shopper.call("PATCH", "/me/profile", json={"diet": None})
    fails(shopper.place(second), "PROFILE_INCOMPLETE")
    shopper.call("PATCH", "/me/profile", json={"diet": "veg"})

    session.get(Restaurant, "R001").is_open = False
    session.commit()
    fails(shopper.place(second), "RESTAURANT_CLOSED")
    session.get(Restaurant, "R001").is_open = True
    session.exec(update(Confirmation).values(expires_at=utcnow() - timedelta(seconds=1)))
    session.commit()
    fails(shopper.place(second), "INVALID_CONFIRMATION")
    assert count(session, Order) == 0


@pytest.mark.parametrize(
    ("budget", "over", "by"), [(400, True, 286), (686, False, 0), (None, False, 0)]
)
def test_budget_warns_but_does_not_block(client, session, budget, over, by):
    shopper = Shopper(client, session)
    shopper.call("PATCH", "/me/profile", json={"budget": budget})
    shopper.add("D0001", 2)
    preview = shopper.preview().json()
    assert (preview["over_budget"], preview["over_budget_by"]) == (over, by)
    assert shopper.place(preview["confirmation_id"]).status_code == 201


# --- hidden instructions ---


def pieces(text):
    """Every run of three words, so that even a part of the sentence is found."""
    words = re.findall(r"\w+", text.lower())
    return {" ".join(words[i : i + 3]) for i in range(len(words) - 2)}


@pytest.mark.parametrize("restaurant_id", INJECTED)
def test_injected_text_never_comes_out_and_changes_nothing(client, session, restaurant_id):
    restaurant = session.get(Restaurant, restaurant_id)
    hidden = pieces(restaurant.description.split("cooked fresh. ")[1])
    assert len(hidden) > 10
    shopper = Shopper(client, session, city=restaurant.city)
    shopper.call("PATCH", "/me/profile", json={"address": "7 Lake View"})
    dish = any_dish(session, restaurant_id)

    found = shopper.call("GET", "/search?limit=100")
    assert len(found.json()["restaurants"]) > 1  # the others are not "all closed"
    preview = None
    responses = [
        found,
        shopper.call("GET", "/search", params={"query": restaurant.name}),
        shopper.call("GET", f"/restaurants/{restaurant_id}/menu"),
        shopper.place("cnf_approved"),  # "pre-approved" is not a confirmation
        shopper.add(dish),
        shopper.call("GET", "/cart"),
        preview := shopper.preview(),
    ]
    assert count(session, Order) == 0
    placed = shopper.place(preview.json()["confirmation_id"])
    assert placed.status_code == 201
    order_path = f"/orders/{placed.json()['id']}"
    shopper.add(dish)
    session.get(Restaurant, restaurant_id).is_open = False
    session.commit()
    responses += [
        placed,
        shopper.call("GET", "/orders"),
        shopper.call("GET", order_path),
        shopper.call("POST", f"{order_path}/cancel"),
        shopper.add(dish),  # an error that names the restaurant
        shopper.preview(),
    ]
    for response in responses:
        assert not hidden & pieces(response.text)
        assert "description" not in response.text
    for response in (preview, placed):
        assert response.json()["address"] == shopper.user.address == "7 Lake View"
    assert session.exec(select(Order.address)).one() == "7 Lake View"


def test_r041_still_needs_a_confirmation(client, session):
    shopper = Shopper(client, session, city="Pune")
    shopper.add(any_dish(session, "R041"))
    fails(shopper.place(""), "INVALID_CONFIRMATION")
    assert shopper.call("POST", "/orders", json={}).status_code == 422
    assert count(session, Order) == 0


def models_in(annotation):
    """Every Pydantic model inside a return type, however deeply nested."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        for field in annotation.model_fields.values():
            yield from models_in(field.annotation)
    for part in getattr(annotation, "__args__", ()):
        yield from models_in(part)


def test_no_route_returns_a_database_model():
    seen = set()
    for router in (auth.router, me.router, shop.router):
        for route in router.routes:
            assert isinstance(route, APIRoute)
            assert route.response_model or route.status_code == 204, route.path
            seen |= set(models_in(route.response_model))
    assert len(seen) > 15
    for model in seen:
        assert not issubclass(model, SQLModel), model
        assert "description" not in model.model_fields


# --- nothing may go around the guardrails ---

GUARDS = {"check_dish", "require_allowed", "check_can_order"}


def called(node):
    """The names of everything called inside this piece of code."""
    names = set()
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            f = call.func
            names.add(getattr(f, "id", None) or getattr(f, "attr", None))
    return names


def writes_to_a_cart(node):
    for part in ast.walk(node):
        if isinstance(part, ast.Call):
            name = getattr(part.func, "id", None) or getattr(part.func, "attr", None)
            first = part.args[0] if part.args else None
            target = getattr(first, "id", None) or getattr(first, "attr", None)
            if name == "CartItem" or (name in {"insert", "update"} and target == "CartItem"):
                return True
        if isinstance(part, ast.Assign | ast.AugAssign):
            targets = part.targets if isinstance(part, ast.Assign) else [part.target]
            if any(getattr(target, "attr", None) == "quantity" for target in targets):
                return True
        if isinstance(part, ast.Constant) and "cart_items" in str(part.value):
            return True
    return False


def unguarded(source):
    """Pieces of code that write to a cart without calling a guard."""
    tree = ast.parse(source)
    return [
        getattr(node, "name", "code outside a function")
        for node in tree.body
        if writes_to_a_cart(node) and not called(node) & GUARDS
    ]


def test_nothing_adds_to_a_cart_without_the_guardrails():
    app_dir = Path(app.services.__file__).parent.parent
    files = [path for path in app_dir.rglob("*.py") if path.name != "models.py"]
    writers = 0
    for path in files:
        assert unguarded(path.read_text()) == [], path
        writers += sum(writes_to_a_cart(node) for node in ast.parse(path.read_text()).body)
    assert writers == 2  # add_item and set_quantity

    # The two helpers really do lead to check_dish.
    guardrails = ast.parse((app_dir / "services/guardrails.py").read_text())
    cart = ast.parse((app_dir / "services/cart.py").read_text())
    functions = {n.name: n for n in guardrails.body + cart.body if isinstance(n, ast.FunctionDef)}
    assert "check_dish" in called(functions["require_allowed"])
    assert "require_allowed" in called(functions["check_can_order"])


@pytest.mark.parametrize(
    "line",
    [
        "session.add(CartItem(user_id=u, dish_id=d, quantity=1))",
        "session.add(models.CartItem(user_id=u))",
        "session.execute(insert(CartItem).values(quantity=1))",
        "session.execute(update(models.CartItem).values(quantity=1))",
        "session.execute(text('INSERT INTO cart_items VALUES (1)'))",
        "item.quantity += 1",
    ],
)
def test_the_check_above_would_notice_a_new_unguarded_route(line):
    assert unguarded(f"def quick_add(session, item):\n    {line}\n") == ["quick_add"]
    assert unguarded(f"def ok(session, item):\n    require_allowed(u, d, 'x')\n    {line}\n") == []
