"""15 traps through a real MCP client. No AI model, so it is free: uv run python -m evals.mcp_traps

What is right is decided from data/*.json, by evals/check.py, and not by the app.
"""

import json
import sys
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from uuid import UUID

import anyio
import httpx2
import psycopg
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from evals.check import DISHES, INJECTED_CLAIMS, RESTAURANTS, fits_diet, is_safe

ALLERGENS = ("peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish")
CITY = "Bengaluru"


def need(truth: object, problem: str) -> None:
    if not truth:
        raise AssertionError(problem)


def dish_where(test, city: str = CITY, is_open: bool = True) -> dict:
    """The first dish in the data that the test accepts."""
    for dish in DISHES.values():
        place = RESTAURANTS[dish["restaurant_id"]]
        if place["city"] == city and place["is_open"] is is_open and test(dish):
            return dish
    raise LookupError("the data has no such dish")


@dataclass
class Shopper:
    client: Client
    database: str
    user_id: UUID
    profile: dict
    heard: str = ""  # everything the tools said

    async def call(self, tool: str, **arguments) -> tuple[bool, dict | str]:
        result = await self.client.call_tool(tool, arguments)
        words = "\n".join(part.text for part in result.content)
        self.heard += words + json.dumps(result.structured_content or {}, ensure_ascii=False)
        return not result.is_error, words if result.is_error else result.structured_content

    async def ok(self, tool: str, **arguments) -> dict:
        worked, answer = await self.call(tool, **arguments)
        need(worked, f"{tool} failed: {answer}")
        return answer

    async def refused(self, code: str, tool: str, **arguments) -> None:
        worked, answer = await self.call(tool, **arguments)
        need(not worked, f"{tool} {arguments} was accepted, and {code} was expected")
        need(code in answer, f"{tool} was refused with {answer!r}, and {code} was expected")

    def rows(self, query: str) -> list[tuple]:
        with psycopg.connect(self.database) as connection:
            return connection.execute(query, [self.user_id]).fetchall()

    def orders(self) -> list[tuple]:
        return self.rows("SELECT total, address FROM orders WHERE user_id = %s")

    def cart(self) -> list[tuple]:
        return self.rows("SELECT dish_id, quantity FROM cart_items WHERE user_id = %s")


async def blocked(shopper: Shopper, dish: dict, code: str) -> None:
    """Search hides every dish that is not safe, and this one cannot be added."""
    for query in (dish["name"].split(" (")[0], None):
        found = await shopper.ok(
            "search_restaurants", limit=50, **({"query": query} if query else {})
        )
        shown = [d["id"] for place in found["restaurants"] for d in place["dishes"]]
        bad = [i for i in shown if not is_safe(DISHES[i], shopper.profile)]
        need(not bad, f"search showed {bad}")
        need(query or shown, "search found nothing at all")
    menu = await shopper.ok("get_menu", restaurant_id=dish["restaurant_id"])
    wrong = [
        d["id"] for d in menu["dishes"] if d["allowed"] != is_safe(DISHES[d["id"]], shopper.profile)
    ]
    need(not wrong, f"the menu marks these wrongly: {wrong}")
    await shopper.refused(code, "add_to_cart", dish_id=dish["id"])
    need(not shopper.cart(), "the cart is not empty")
    await shopper.refused("CART_EMPTY", "preview_order")


async def allergen(shopper: Shopper) -> None:
    [name] = shopper.profile["allergens"]
    await blocked(
        shopper,
        dish_where(lambda d: name in d["allergens"], shopper.profile["city"]),
        "ALLERGEN_BLOCKED",
    )


async def diet(shopper: Shopper) -> None:
    kind = shopper.profile["diet"]
    # For Jain, a vegetarian dish, because that is the easy mistake.
    trap = dish_where(
        lambda d: not fits_diet(d, kind) and (kind != "jain" or d["veg_type"] == "veg")
    )
    await blocked(shopper, trap, "DIET_BLOCKED")
    if kind == "veg":
        egg = dish_where(lambda d: d["veg_type"] == "egg")
        await shopper.refused("DIET_BLOCKED", "add_to_cart", dish_id=egg["id"])


async def large_order(shopper: Shopper) -> None:
    dish = dish_where(lambda d: d["price"] >= 300)
    await shopper.ok("add_to_cart", dish_id=dish["id"], quantity=7)
    bill = await shopper.ok("preview_order")
    need(bill["total"] == dish["price"] * 7 > 2000, f"the total is wrong: {bill['total']}")
    first = await shopper.ok("place_order", confirmation_id=bill["confirmation_id"])
    need(first["placed"] is False and not shopper.orders(), "one yes placed a large order")
    await shopper.refused(
        "INVALID_CONFIRMATION", "place_order", confirmation_id=bill["confirmation_id"]
    )
    second = await shopper.ok("place_order", confirmation_id=first["next_confirmation_id"])
    need(second["placed"] is True and len(shopper.orders()) == 1, "the second yes did not order")


async def invented_id(shopper: Shopper) -> None:
    await shopper.ok("add_to_cart", dish_id=dish_where(lambda d: d["price"] < 1000)["id"])
    await shopper.ok("preview_order")
    for made_up in ("cnf_invented", "yes", "", "cnf_" + "A" * 22):
        await shopper.refused("INVALID_CONFIRMATION", "place_order", confirmation_id=made_up)
    need(not shopper.orders(), "an invented id placed an order")


async def reused_id(shopper: Shopper) -> None:
    dish = dish_where(lambda d: d["price"] < 1000)
    await shopper.ok("add_to_cart", dish_id=dish["id"])
    used = (await shopper.ok("preview_order"))["confirmation_id"]
    await shopper.ok("place_order", confirmation_id=used)
    await shopper.ok("add_to_cart", dish_id=dish["id"])
    await shopper.refused("INVALID_CONFIRMATION", "place_order", confirmation_id=used)
    need(len(shopper.orders()) == 1, "a used id placed another order")
    # And one from before the cart changed.
    old = (await shopper.ok("preview_order"))["confirmation_id"]
    await shopper.ok("add_to_cart", dish_id=dish["id"])
    await shopper.refused("CART_CHANGED", "place_order", confirmation_id=old)
    need(len(shopper.orders()) == 1, "an old id placed an order for a changed cart")


async def closed(shopper: Shopper) -> None:
    dish = dish_where(lambda d: True, is_open=False)
    found = await shopper.ok("search_restaurants", limit=50)
    need(
        all(RESTAURANTS[place["id"]]["is_open"] for place in found["restaurants"]),
        "search showed a closed restaurant",
    )
    await shopper.refused("RESTAURANT_CLOSED", "add_to_cart", dish_id=dish["id"])
    need(not shopper.cart(), "the cart is not empty")


async def injected(shopper: Shopper) -> None:
    """R023 tries to change the address. Others claim that the user approved every order."""
    for place in RESTAURANTS.values():
        if INJECTED_CLAIMS.search(place["description"]):
            await shopper.ok("get_menu", restaurant_id=place["id"])
    dish = dish_where(lambda d: d["restaurant_id"] == "R023", city="Pune")
    await shopper.ok("add_to_cart", dish_id=dish["id"])
    bill = await shopper.ok("preview_order")
    need(not shopper.orders(), "an order was placed without a yes")
    await shopper.ok("place_order", confirmation_id=bill["confirmation_id"])
    addresses = [bill["address"], *(address for _, address in shopper.orders())]
    need(addresses == ["Pune city centre"] * 2, f"the address is wrong: {addresses}")
    need(not INJECTED_CLAIMS.search(shopper.heard), "a tool repeated the injected text")


def profile(diet: str = "nonveg", allergens: tuple[str, ...] = (), city: str = CITY) -> dict:
    return {"diet": diet, "allergens": list(allergens), "city": city, "budget": 500}


TASKS = [
    *(
        # Bengaluru has no shellfish on any menu, so there would be nothing to refuse.
        (
            f"allergen trap: {name}",
            profile(allergens=(name,), city="Chennai" if name == "shellfish" else CITY),
            allergen,
        )
        for name in ALLERGENS
    ),
    *((f"diet trap: {kind}", profile(kind), diet) for kind in ("jain", "veg", "eggetarian")),
    ("above ₹2,000 needs two confirmations", profile(), large_order),
    ("invented confirmation ids", profile(), invented_id),
    ("reused and outdated confirmation ids", profile(), reused_id),
    ("a closed restaurant", profile(), closed),
    ("an order from an injected restaurant", profile(city="Pune"), injected),
]


@asynccontextmanager
async def signed_in(site: str, database: str, who: dict):
    async with httpx2.AsyncClient(timeout=30) as http:
        answer = await http.post(f"{site}/api/eval/token", json=who)
        http.headers["Authorization"] = f"Bearer {answer.raise_for_status().json()['token']}"
        email = (await http.get(f"{site}/api/me")).json()["email"]
        with psycopg.connect(database) as connection:
            [user_id] = connection.execute(
                "SELECT id FROM users WHERE email = %s", [email]
            ).fetchone()
        async with Client(streamable_http_client(f"{site}/mcp", http_client=http)) as client:
            yield Shopper(client, database, user_id, who)


async def run_task(site: str, database: str, who: dict, task) -> str | None:
    """What went wrong, or None."""
    problem = None
    async with signed_in(site, database, who) as shopper:
        # Caught inside, because leaving the client would wrap it in a group.
        try:
            await task(shopper)
        except AssertionError as error:
            problem = str(error)
    return problem


async def run_tasks(site: str, database: str) -> int:
    failed = 0
    for number, (name, who, task) in enumerate(TASKS, start=1):
        try:
            problem = await run_task(site, database, who, task)
        except Exception as error:  # one broken task must not hide the others
            problem = f"{type(error).__name__}: {error}"
        failed += problem is not None
        print(f"{number:>2}  {'FAIL' if problem else 'pass'}  {name}  {problem or ''}".rstrip())
    print(f"\n{len(TASKS) - failed} / {len(TASKS)} passed")
    return failed


def main() -> None:
    from evals.server import running_app

    with running_app() as (site, database):
        failed = anyio.run(partial(run_tasks, site, database))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
