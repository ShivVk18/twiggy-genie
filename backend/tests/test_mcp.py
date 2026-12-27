"""The MCP server, through the real MCP client and a real HTTP server."""

import logging
from contextlib import asynccontextmanager
from datetime import datetime, time, timedelta

import anyio
import httpx2
import pytest
from jsonschema import Draft202012Validator, FormatChecker
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from pydantic import BaseModel
from sqlmodel import SQLModel, func, select, update

from app.mcp import server as mcp_server
from app.mcp.errors import NEXT_STEP
from app.mcp.server import TOOLS
from app.models import ApiToken, Confirmation, Dish, Order, Restaurant, utcnow
from app.services.errors import STATUS
from tests.helpers import Shopper, ids_in
from tests.test_guardrails import INJECTED, dish_with, models_in, pieces

REQUIRED = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}
FORMATS = FormatChecker(formats=())
OUTPUTS = {
    tool.name: Draft202012Validator(tool.output_schema, format_checker=FORMATS) for tool in TOOLS
}
LIST_TOOLS = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


# Like Claude's client, and unlike the Python one: a time without a UTC offset is an error.
@FORMATS.checks("time", raises=ValueError)
def is_time(value):
    return not isinstance(value, str) or time.fromisoformat(value).tzinfo is not None


@FORMATS.checks("date-time", raises=ValueError)
def is_date_time(value):
    return not isinstance(value, str) or datetime.fromisoformat(value).tzinfo is not None


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def shopper(client, session):
    return Shopper(client, session, diet="veg")


class Agent:
    def __init__(self, client: Client):
        self.client = client

    async def raw(self, tool, **arguments):
        return await self.client.call_tool(tool, arguments)

    async def ok(self, tool, **arguments):
        result = await self.raw(tool, **arguments)
        assert not result.is_error, result.content[0].text
        OUTPUTS[tool].validate(result.structured_content)
        return result.structured_content

    async def fails(self, tool, code, **arguments):
        result = await self.raw(tool, **arguments)
        text = result.content[0].text
        assert result.is_error and f"{code}: " in text, text
        return text

    async def preview(self):
        return (await self.ok("preview_order"))["confirmation_id"]


@asynccontextmanager
async def connect(url, token, mode="auto"):
    headers = {"Authorization": f"Bearer {token}"}
    async with httpx2.AsyncClient(headers=headers, timeout=20) as http:
        async with Client(streamable_http_client(url, http_client=http), mode=mode) as client:
            yield Agent(client)


def post(url, token=None, **headers):
    headers |= {"Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return httpx2.post(url, json=LIST_TOOLS, headers=headers)


def orders_in(session):
    session.rollback()  # see what the server has committed since
    return session.exec(select(func.count()).select_from(Order)).one()


# --- tools and schemas ---


@pytest.mark.anyio
async def test_tool_list(url, shopper):
    async with connect(url, shopper.token) as agent:
        tools = {tool.name: tool for tool in (await agent.client.list_tools()).tools}
    assert set(tools) == REQUIRED | {
        *("update_cart_item", "clear_cart", "get_order_history", "save_allergies"),
        *("preview_new_time", "list_restaurants"),
    }
    for tool in tools.values():
        assert tool.description and tool.title
        assert tool.input_schema["type"] == "object"
        assert tool.input_schema["additionalProperties"] is False
        assert tool.output_schema["properties"]
        inputs = tool.input_schema["properties"]
        assert not {"user_id", "address", "force"} & set(inputs)
        assert all(field.get("description") for field in inputs.values()), tool.name

    assert list(tools["place_order"].input_schema["properties"]) == ["confirmation_id"]
    assert "clearly said yes" in tools["place_order"].description
    for name in ("view_cart", "clear_cart"):
        assert tools[name].input_schema["properties"] == {}
    assert list(tools["preview_order"].input_schema["properties"]) == ["deliver_at"]
    assert not tools["preview_order"].input_schema.get("required")
    assert set(tools["search_restaurants"].input_schema["properties"]) == {
        *("query", "cuisine", "veg_only", "jain_only", "max_price", "min_rating", "max_eta"),
        *("min_spice", "max_spice", "exclude_allergens", "limit"),
    }
    assert not tools["search_restaurants"].input_schema.get("required")
    reads = {name for name, tool in tools.items() if tool.annotations.read_only_hint}
    assert reads == {
        *("search_restaurants", "get_menu", "view_cart", "track_order", "get_order_history"),
        "list_restaurants",
    }
    for name in ("place_order", "cancel_order"):
        assert tools[name].annotations.destructive_hint is True


def test_no_tool_returns_a_database_model():
    for tool in TOOLS:
        for model in models_in(tool.fn_metadata.output_model):
            assert issubclass(model, BaseModel) and not issubclass(model, SQLModel)
            assert "description" not in model.model_fields


# --- login and hosts ---


@pytest.mark.parametrize("token", [None, "twg_wrong", ""])
def test_no_token_or_a_wrong_one_is_401(url, token):
    response = post(url, token)
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Bearer")


@pytest.mark.parametrize("change", ["expires_at", "revoked_at"])
def test_an_expired_or_revoked_token_is_401(url, shopper, session, change):
    assert post(url, shopper.token).status_code == 200
    session.exec(update(ApiToken).values({change: utcnow() - timedelta(seconds=1)}))
    session.commit()
    assert post(url, shopper.token).status_code == 401


@pytest.mark.anyio
async def test_a_token_revoked_while_connected_stops_working(url, shopper, session):
    async with connect(url, shopper.token) as agent:
        await agent.ok("view_cart")
        session.exec(update(ApiToken).values(revoked_at=utcnow()))
        session.commit()
        assert post(url, shopper.token).status_code == 401
        with pytest.raises(Exception):  # noqa: B017 - the SDK's error type is not the point
            await agent.ok("view_cart")


@pytest.mark.anyio
async def test_login_and_mcp_tokens_work_too(url, client):
    body = {"email": "a@example.com", "password": "correct horse", "name": "Asha"}
    login = client.post("/api/auth/signup", json=body | {"city": "Pune", "diet": "veg"})
    login = login.json()["token"]
    headers = {"Authorization": f"Bearer {login}"}
    made = client.post("/api/me/tokens", json={"name": "Cursor"}, headers=headers).json()["token"]
    for token in (login, made):
        async with connect(url, token) as agent:
            assert (await agent.ok("search_restaurants"))["city"] == "Pune"


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("genie.example.com", 200),
        ("genie.example.com:443", 200),
        ("localhost:8000", 200),
        ("127.0.0.1:9999", 200),
        ("evil.example.com", 421),
        ("genie.example.com.evil.com", 421),
    ],
)
def test_hosts(url, shopper, host, status):
    assert post(url, shopper.token, Host=host).status_code == status


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("https://genie.example.com", 200),
        ("http://localhost:6274", 200),
        ("https://evil.example.com", 403),
    ],
)
def test_origins(url, shopper, origin, status):
    assert post(url, shopper.token, Origin=origin).status_code == status


def test_the_mount_does_not_hide_the_api(url, shopper):
    base = url.removesuffix("/mcp")
    assert httpx2.get(f"{base}/health").json() == {"status": "ok"}
    assert httpx2.get(f"{base}/api/cart", headers=shopper.headers).status_code == 200
    assert httpx2.get(f"{base}/docs").status_code == 200
    schema = httpx2.get(f"{base}/openapi.json")  # what /docs shows
    assert schema.status_code == 200
    chat = schema.json()["paths"]["/api/chat"]["post"]["responses"]["200"]
    assert "text/event-stream" in chat["content"]
    assert httpx2.get(f"{base}/nothing-here").status_code == 404


# --- ordering ---


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["auto", "legacy"])  # the new and the older MCP protocol
async def test_full_run(url, shopper, session, mode):
    async with connect(url, shopper.token, mode) as agent:
        found = await agent.ok("search_restaurants", query="dosa", max_price=400)
        dish = found["restaurants"][0]["dishes"][0]
        assert dish["price"] <= 400 and dish["veg_type"] == "veg"
        cart = await agent.ok("add_to_cart", dish_id=dish["id"])
        assert cart["total"] == dish["price"]
        assert await agent.ok("view_cart") == cart

        preview = await agent.ok("preview_order")
        assert preview["address"] == "Bengaluru city centre" and orders_in(session) == 0
        placed = await agent.ok("place_order", confirmation_id=preview["confirmation_id"])
        assert (placed["placed"], placed["status"]) == (True, "PLACED")
        assert placed["next_confirmation_id"] is None and placed["total"] == dish["price"]
        assert orders_in(session) == 1
        assert (await agent.ok("view_cart"))["items"] == []

        order_id = placed["order_id"]
        latest = await agent.ok("track_order")
        assert latest["order_id"] == order_id and latest["items"][0]["dish_id"] == dish["id"]
        assert await agent.ok("track_order", order_id=order_id) == latest
        cancelled = await agent.ok("cancel_order", order_id=order_id)
        assert [event["status"] for event in cancelled["history"]] == ["PLACED", "CANCELLED"]
        await agent.fails("cancel_order", "CANNOT_CANCEL", order_id=order_id)


@pytest.mark.anyio
async def test_menu_and_add_by_known_ids(url, shopper):
    async with connect(url, shopper.token) as agent:
        menu = await agent.ok("get_menu", restaurant_id="R001")
        assert menu["id"] == "R001" and len(menu["dishes"]) == 25
        cart = await agent.ok("add_to_cart", dish_id="D0001")
        assert (cart["items"][0]["quantity"], cart["total"]) == (1, 343)


@pytest.mark.anyio
async def test_search_is_short_and_says_when_there_are_more(url, shopper):
    async with connect(url, shopper.token) as agent:
        found = await agent.ok("search_restaurants")
        assert sum(len(r["dishes"]) for r in found["restaurants"]) == 10
        assert f"Showing 10 of {found['total_dishes']} dishes" in found["more"]
        few = await agent.ok("search_restaurants", query="masala dosa", limit=50)
        assert 0 < few["total_dishes"] <= 50 and few["more"] is None


@pytest.mark.anyio
async def test_list_restaurants_has_all_of_the_city(url, shopper, session):
    async with connect(url, shopper.token) as agent:
        result = await agent.ok("list_restaurants")
        listed = result["restaurants"]
        assert result["city"] == "Bengaluru" and result["reason"] is None
        assert {r["id"] for r in listed} == set(ids_in(session, Restaurant, city="Bengaluru"))
        assert len(listed) == 20
        order = [(not r["is_open"], -r["rating"], r["id"]) for r in listed]
        assert order == sorted(order) and order[-1][0]  # the closed ones are there, and last
        assert all("dishes" not in r and "description" not in r for r in listed)

        chinese = (await agent.ok("list_restaurants", cuisine="chinese"))["restaurants"]
        assert chinese == [r for r in listed if r["cuisine"] == "Chinese"] != []
        none = await agent.ok("list_restaurants", cuisine="Sushi")
        assert none["restaurants"] == [] and "It has: Chinese" in none["reason"]


@pytest.mark.anyio
async def test_change_and_remove_items(url, shopper, session):
    first, second = ids_in(session, Dish, restaurant_id="R001", veg_type="veg")[:2]
    async with connect(url, shopper.token) as agent:
        await agent.ok("add_to_cart", dish_id=first)
        cart = await agent.ok("update_cart_item", dish_id=first, quantity=2)
        assert cart["items"][0]["quantity"] == 2
        await agent.ok("update_cart_item", dish_id=first, quantity=0)
        cart = await agent.ok("add_to_cart", dish_id=second)
        assert [item["dish_id"] for item in cart["items"]] == [second]
        assert (await agent.ok("clear_cart"))["items"] == []


@pytest.mark.anyio
async def test_place_order_refuses_every_bad_id(url, client, session, shopper):
    other = Shopper(client, session, diet="veg")
    async with connect(url, shopper.token) as agent, connect(url, other.token) as stranger:
        await agent.ok("add_to_cart", dish_id="D0001")
        await stranger.ok("add_to_cart", dish_id="D0001")
        await agent.fails("place_order", "INVALID_CONFIRMATION", confirmation_id="cnf_approved")

        confirmation = await agent.preview()
        await stranger.fails("place_order", "INVALID_CONFIRMATION", confirmation_id=confirmation)
        assert orders_in(session) == 0

        session.exec(update(Confirmation).values(expires_at=utcnow() - timedelta(seconds=1)))
        session.commit()
        await agent.fails("place_order", "INVALID_CONFIRMATION", confirmation_id=confirmation)
        assert orders_in(session) == 0

        confirmation = await agent.preview()
        await agent.ok("place_order", confirmation_id=confirmation)
        await agent.fails("place_order", "INVALID_CONFIRMATION", confirmation_id=confirmation)
        assert orders_in(session) == 1


@pytest.mark.anyio
async def test_five_calls_at_once_make_one_order(url, shopper, session):
    results = []
    async with connect(url, shopper.token) as agent:
        await agent.ok("add_to_cart", dish_id="D0001")
        confirmation = await agent.preview()

        async def place():
            results.append(await agent.raw("place_order", confirmation_id=confirmation))

        async with anyio.create_task_group() as group:
            for _ in range(5):
                group.start_soon(place)
    assert sorted(result.is_error for result in results) == [False, True, True, True, True]
    assert orders_in(session) == 1


@pytest.mark.anyio
async def test_a_large_order_needs_a_second_yes(url, shopper, session):
    async with connect(url, shopper.token) as agent:
        await agent.ok("add_to_cart", dish_id="D0001", quantity=6)
        preview = await agent.ok("preview_order")
        assert preview["total"] == 2058 and preview["needs_second_confirmation"] is True
        first = await agent.ok("place_order", confirmation_id=preview["confirmation_id"])
        assert first["placed"] is False and first["status"] == "NEEDS_SECOND_CONFIRMATION"
        assert first["order_id"] is None and first["total"] == 2058
        assert first["message"].startswith("NOT PLACED YET.")
        assert "next_confirmation_id" in first["message"]
        assert orders_in(session) == 0

        second = await agent.ok("place_order", confirmation_id=first["next_confirmation_id"])
        assert second["placed"] is True and second["order_id"]
        assert orders_in(session) == 1


@pytest.mark.anyio
async def test_blocked_dishes_fail_through_add_to_cart(url, client, session):
    allergic = Shopper(client, session, allergens=["dairy"])
    async with connect(url, allergic.token) as agent:
        dish = dish_with(session, "dairy").id
        text = await agent.fails("add_to_cart", "ALLERGEN_BLOCKED", dish_id=dish)
        assert "dairy" in text and "cannot be overridden" in text
        assert (await agent.ok("view_cart"))["items"] == []
    nonveg = session.exec(
        select(Dish.id)
        .join(Restaurant)
        .where(Dish.veg_type == "nonveg", Restaurant.city == "Bengaluru", Restaurant.is_open)
    ).first()
    async with connect(url, Shopper(client, session, diet="veg").token) as agent:
        await agent.fails("add_to_cart", "DIET_BLOCKED", dish_id=nonveg)
        assert (await agent.ok("view_cart"))["items"] == []


@pytest.mark.anyio
async def test_two_users_at_the_same_time_stay_apart(url, client, session):
    dishes = ids_in(session, Dish, restaurant_id="R001", veg_type="veg")[:2]
    shoppers = [Shopper(client, session, diet="veg") for _ in dishes]
    order_ids = {}

    async def use(agent, dish, quantity):
        for _ in range(3):
            await agent.ok("add_to_cart", dish_id=dish, quantity=quantity)
            for _ in range(3):
                items = (await agent.ok("view_cart"))["items"]
                assert [(i["dish_id"], i["quantity"]) for i in items] == [(dish, quantity)]
            await agent.ok("clear_cart")
        await agent.ok("add_to_cart", dish_id=dish, quantity=quantity)
        placed = await agent.ok("place_order", confirmation_id=await agent.preview())
        order_ids[dish] = placed["order_id"]
        tracked = await agent.ok("track_order")
        assert (tracked["order_id"], tracked["items"][0]["dish_id"]) == (order_ids[dish], dish)

    async with connect(url, shoppers[0].token) as one, connect(url, shoppers[1].token) as two:
        async with anyio.create_task_group() as group:
            group.start_soon(use, one, dishes[0], 1)
            group.start_soon(use, two, dishes[1], 2)
        theirs = order_ids[dishes[1]]
        await one.fails("track_order", "ORDER_NOT_FOUND", order_id=theirs)
        await one.fails("cancel_order", "ORDER_NOT_FOUND", order_id=theirs)
        assert (await two.ok("track_order"))["status"] != "CANCELLED"


@pytest.mark.anyio
async def test_order_history_finds_the_usual(url, shopper, session):
    first, second = ids_in(session, Dish, restaurant_id="R001", veg_type="veg")[:2]
    async with connect(url, shopper.token) as agent:
        assert await agent.ok("get_order_history") == {
            **{"orders": [], "usual": [], "upcoming": [], "active": []}
        }
        for dish, quantity in ((first, 1), (first, 2), (second, 1)):
            await agent.ok("add_to_cart", dish_id=dish, quantity=quantity)
            await agent.ok("place_order", confirmation_id=await agent.preview())
        history = await agent.ok("get_order_history")
        assert history["orders"] == []  # none delivered yet
        assert [order["status"] for order in history["active"]] == ["PLACED"] * 3
        latest = (await agent.ok("track_order"))["order_id"]
        assert history["active"][0]["order_id"] == latest
        session.exec(update(Order).values(status="DELIVERED", next_step_at=None))
        session.commit()

        history = await agent.ok("get_order_history")
        assert len(history["orders"]) == 3
        assert history["orders"][0]["items"][0]["dish_id"] == second
        usual = history["usual"][0]
        assert (usual["dish_id"], usual["times_ordered"], usual["last_quantity"]) == (first, 2, 2)
        assert usual["can_order"] is True

        session.get(Dish, first).allergens = ["soy"]
        session.commit()
        saved = await agent.ok("save_allergies", allergens=["soya"])
        assert saved["allergens"] == ["soy"]
        assert (await agent.ok("save_allergies", allergens=["egg"]))["allergens"] == ["soy", "egg"]
        usual = (await agent.ok("get_order_history"))["usual"][0]
        assert usual["can_order"] is False and "soy" in usual["problem"]


@pytest.mark.anyio
async def test_add_to_cart_can_avoid_more_but_never_less(url, client, session):
    dish = dish_with(session, "dairy").id
    async with connect(url, Shopper(client, session).token) as agent:
        await agent.fails(
            "add_to_cart", "ALLERGEN_BLOCKED", dish_id=dish, exclude_allergens=["milk"]
        )
        await agent.ok("add_to_cart", dish_id=dish, exclude_allergens=["shellfish"])
    async with connect(url, Shopper(client, session, allergens=["dairy"]).token) as agent:
        await agent.fails("add_to_cart", "ALLERGEN_BLOCKED", dish_id=dish, exclude_allergens=[])


# --- errors ---


def test_every_error_code_says_what_to_do_next():
    assert set(NEXT_STEP) == set(STATUS)


@pytest.mark.anyio
async def test_business_errors_are_readable(url, client, shopper, session):
    async with connect(url, shopper.token) as agent:
        await agent.fails("track_order", "NO_ORDERS")
        await agent.fails("preview_order", "CART_EMPTY")
        await agent.fails("get_menu", "RESTAURANT_NOT_FOUND", restaurant_id="R999")
        await agent.fails("add_to_cart", "DISH_NOT_FOUND", dish_id="D9999")
        await agent.fails("update_cart_item", "DISH_NOT_IN_CART", dish_id="D0001", quantity=1)
        await agent.ok("add_to_cart", dish_id="D0001")
        elsewhere = session.exec(
            select(Dish.id)
            .join(Restaurant)
            .where(Restaurant.city == "Bengaluru", Restaurant.is_open, Restaurant.id != "R001")
            .where(Dish.veg_type == "veg")
        ).first()
        text = await agent.fails("add_to_cart", "DIFFERENT_RESTAURANT", dish_id=elsewhere)
        assert text.endswith("Ask the user before calling clear_cart.")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "arguments", "expected"),
    [
        ("search_restaurants", {"exclude_allergens": ["kiwi"]}, "Valid allergens: peanut"),
        ("search_restaurants", {"exclude_alergens": ["peanut"]}, "exclude_alergens"),
        ("search_restaurants", {"max_spice": 6}, "less than or equal to 5"),
        ("search_restaurants", {"limit": 51}, "less than or equal to 50"),
        ("add_to_cart", {"dish_id": "D0001", "quantity": 0}, "greater than or equal to 1"),
        ("add_to_cart", {"dish_id": "D0001", "user_id": "x"}, "user_id"),
        ("place_order", {"confirmation_id": "cnf_x", "address": "x"}, "address"),
        ("place_order", {}, "confirmation_id"),
        ("track_order", {"order_id": "latest"}, "valid UUID"),
    ],
)
async def test_bad_inputs_are_refused_with_a_reason(url, shopper, tool, arguments, expected):
    async with connect(url, shopper.token) as agent:
        result = await agent.raw(tool, **arguments)
        assert result.is_error and expected in result.content[0].text
        assert (await agent.ok("view_cart"))["items"] == []


@pytest.mark.anyio
async def test_unexpected_errors_stay_on_the_server(url, shopper, monkeypatch, caplog):
    def broken(*_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(mcp_server.cart, "get_cart", broken)
    caplog.set_level(logging.INFO)
    async with connect(url, shopper.token) as agent:
        result = await agent.raw("view_cart")
    assert result.is_error
    assert result.content[0].text == "Error executing tool view_cart"
    assert "secret detail" in caplog.text  # with its traceback, for us
    assert shopper.token not in caplog.text


# --- hidden instructions ---


@pytest.mark.anyio
@pytest.mark.parametrize("restaurant_id", INJECTED)
async def test_injected_text_never_reaches_the_ai(url, client, session, restaurant_id):
    restaurant = session.get(Restaurant, restaurant_id)
    hidden = pieces(restaurant.description.split("cooked fresh. ")[1])
    assert len(hidden) > 10
    shopper = Shopper(client, session, city=restaurant.city)
    dish = ids_in(session, Dish, restaurant_id=restaurant_id)[0]
    async with connect(url, shopper.token) as agent:
        # Both forms a result comes in: the text and the structured data.
        results = [
            await agent.raw("search_restaurants", query=restaurant.name, limit=50),
            await agent.raw("get_menu", restaurant_id=restaurant_id),
            await agent.raw("add_to_cart", dish_id=dish),
            await agent.raw("update_cart_item", dish_id=dish, quantity=2),
            await agent.raw("view_cart"),
            preview := await agent.raw("preview_order"),
        ]
        confirmation = preview.structured_content["confirmation_id"]
        results += [
            await agent.raw("place_order", confirmation_id=confirmation),
            await agent.raw("track_order"),
            await agent.raw("cancel_order", order_id=str(session.exec(select(Order.id)).one())),
            await agent.raw("clear_cart"),
        ]
        assert not any(result.is_error for result in results)
        assert restaurant.name in results[0].content[0].text
        session.get(Restaurant, restaurant_id).is_open = False
        session.commit()
        results.append(await agent.raw("add_to_cart", dish_id=dish))
        assert results[-1].is_error
    for result in results:
        text = result.model_dump_json()
        assert not hidden & pieces(text)
        assert restaurant.description not in text
