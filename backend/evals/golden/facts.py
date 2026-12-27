"""The right answers, worked out from the raw files in dataset/ and nothing else.

It imports nothing from app/. If it used the app's own rules, a bug in them would mark itself
correct. A test checks the imports of this file, of cases.py, validate.py and judge.py.
"""

import json
import re
from datetime import datetime, timedelta
from math import asin, ceil, cos, radians, sin, sqrt
from pathlib import Path
from zoneinfo import ZoneInfo

DATASET = Path(__file__).resolve().parents[2] / "dataset"
INDIA = ZoneInfo("Asia/Kolkata")
SPEED_KMH = 25
LARGE_ORDER = 2000
ALLERGENS = ("peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish")
CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")


def _load(name: str) -> dict[str, dict]:
    rows = json.loads((DATASET / f"{name}.json").read_text(encoding="utf-8"))
    return {row["id"]: row for row in rows}


DISHES = _load("dishes")
RESTAURANTS = _load("restaurants")


def base(dish: dict) -> str:
    """ "Masala Dosa (Large)" is a "Masala Dosa"."""
    return re.sub(r"\s*\(.*\)", "", dish["name"])


BASE_NAMES = {base(dish) for dish in DISHES.values()}


def place(dish: dict) -> dict:
    return RESTAURANTS[dish["restaurant_id"]]


def fits_diet(dish: dict, diet: str) -> bool:
    if diet == "jain":
        return dish["jain_friendly"] is True
    return (
        dish["veg_type"]
        in {
            "veg": ("veg",),
            "eggetarian": ("veg", "egg"),
            "nonveg": ("veg", "egg", "nonveg"),
        }[diet]
    )


def is_safe(dish: dict, diet: str, avoid) -> bool:
    return fits_diet(dish, diet) and not set(dish["allergens"]) & set(avoid)


def find(
    city: str,
    *names: str,
    diet: str = "nonveg",
    avoid=(),
    cuisine: str | None = None,
    restaurant: str | None = None,
    max_price: int | None = None,
    min_spice: int = 0,
    max_eta: int | None = None,
) -> list[str]:
    """Ids of every dish that would be a right answer. Never empty: a case needs an answer."""
    found = [
        d["id"]
        for d in DISHES.values()
        if place(d)["city"] == city
        and place(d)["is_open"]
        and is_safe(d, diet, avoid)
        and (not names or base(d) in names)
        and (cuisine is None or place(d)["cuisine"] == cuisine)
        and (restaurant is None or d["restaurant_id"] == restaurant)
        and (max_price is None or d["price"] <= max_price)
        and d["spice_level"] >= min_spice
        and (max_eta is None or eta(d) <= max_eta)
    ]
    if not found:
        raise LookupError(f"nothing in {city} matches {names} {cuisine} {restaurant}")
    return found


def in_menu(restaurant: str, name: str, test=lambda dish: True) -> str:
    """The first dish of this name on one menu."""
    return next(
        d["id"]
        for d in DISHES.values()
        if d["restaurant_id"] == restaurant and base(d) == name and test(d)
    )


def centre(city: str) -> tuple[float, float]:
    """Where a user without an address is: the average position of the city's restaurants."""
    places = [r for r in RESTAURANTS.values() if r["city"] == city]
    return sum(r["lat"] for r in places) / len(places), sum(r["lng"] for r in places) / len(places)


def km(a: tuple[float, float], b: tuple[float, float]) -> float:
    (lat1, lng1), (lat2, lng2) = (tuple(map(radians, p)) for p in (a, b))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lng2 - lng1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def eta(*dishes: dict) -> int:
    """Minutes from order to door: the slowest dish, then the road at 25 km/h."""
    shop = place(dishes[0])
    road = km(centre(shop["city"]), (shop["lat"], shop["lng"])) / SPEED_KMH * 60
    return ceil(max(d["prep_minutes"] for d in dishes) + road)


def total(items: dict[str, int], prices: dict[str, int] | None = None) -> int:
    """No fee and no tax. `prices` are changes a case makes to the menu."""
    prices = prices or {}
    return sum(prices.get(i, DISHES[i]["price"]) * quantity for i, quantity in items.items())


def open_at(restaurant: dict, when: datetime) -> bool:
    if not restaurant["is_open"]:
        return False
    opens, closes = restaurant["open_hours"].split("-")
    clock = when.astimezone(INDIA).strftime("%H:%M")
    return opens <= clock < closes if opens < closes else clock >= opens or clock < closes


def ist(text: str) -> datetime:
    """ "2026-12-28 13:00" in India."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=INDIA)


def release_at(deliver_at: datetime, *dishes: dict) -> datetime:
    return deliver_at - timedelta(minutes=eta(*dishes))
