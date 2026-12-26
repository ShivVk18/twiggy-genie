"""Finding dishes, and reading one menu."""

import re

from pydantic import BaseModel
from sqlmodel import Session, col, select

from app.models import Dish, Restaurant, User
from app.schemas import (
    Allergens,
    DishOut,
    MenuDishOut,
    MenuOut,
    MenuRestaurantOut,
    RestaurantOut,
    SearchOut,
)
from app.services.errors import AppError
from app.services.geo import eta_minutes, is_taking_orders, require_city
from app.services.guardrails import check_dish, log_blocks

FILLER = {"a", "an", "and", "the", "some", "with", "food", "dish", "dishes", "restaurant"} | {
    "restaurants"
}


SPICY = 3  # and above, out of 5


class Filters(BaseModel):
    """Every filter is optional."""

    query: str | None = None
    cuisine: str | None = None
    veg_only: bool = False
    jain_only: bool = False
    max_price: int | None = None
    min_rating: float | None = None
    max_eta: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    exclude_allergens: Allergens = []
    include_closed: bool = False
    limit: int | None = None  # dishes, not restaurants


def _stem(word: str) -> str:
    """The same form for one and many: biryani and biryanis, curry and curries."""
    if len(word) > 3:
        for ending in ("ies", "ie", "y"):
            if word.endswith(ending):
                return word.removesuffix(ending) + "i"
        if word.endswith(("ches", "shes", "sses", "xes")):
            return word[:-2]
        if word.endswith("s") and not word.endswith("ss"):
            return word[:-1]
    return word


def _words(text: str) -> list[str]:
    return [_stem(word) for word in re.findall(r"\w+", text.lower())]


def _matches(query: str, *fields: str) -> bool:
    """Each word asked for must start some word in the fields, so "egg" does not find "veggie"."""
    wanted = [_stem(w) for w in re.findall(r"\w+", query.lower()) if w not in FILLER]
    present = [word for field in fields for word in _words(field)]
    return all(any(word.startswith(want) for word in present) for want in wanted)


def restaurant_out(user: User, restaurant: Restaurant) -> RestaurantOut:
    """Field by field, so the untrusted description can never be included by accident."""
    return RestaurantOut(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        rating=restaurant.rating,
        price_band=restaurant.price_band,
        is_open=is_taking_orders(restaurant),
        opens_at=restaurant.opens_at,
        closes_at=restaurant.closes_at,
        delivers_to_you=restaurant.city == user.city,
    )


def dish_out(user: User, restaurant: Restaurant, dish: Dish) -> DishOut:
    return DishOut(
        id=dish.id,
        name=dish.name,
        price=dish.price,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        rating=dish.rating,
        eta_minutes=eta_minutes(user, restaurant, dish.prep_minutes),
    )


def _spicy_is_a_level(filters: Filters) -> Filters:
    """No dish has "spicy" in its name, so as a search word it would find nothing."""
    words = (filters.query or "").split()
    rest = [word for word in words if word.lower().strip(".,!") != "spicy"]
    if len(rest) == len(words):
        return filters
    min_spice = SPICY if filters.min_spice is None else filters.min_spice
    return filters.model_copy(update={"query": " ".join(rest), "min_spice": min_spice})


def search(session: Session, user: User, filters: Filters) -> SearchOut:
    f = _spicy_is_a_level(filters)
    city = require_city(user)
    # One query for everything. A city has a few hundred dishes, so the rest is quick in Python.
    statement = (
        select(Dish, Restaurant)
        .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
        .where(Restaurant.city == city)
    )
    if f.veg_only:
        statement = statement.where(Dish.veg_type == "veg")
    if f.jain_only:
        statement = statement.where(col(Dish.jain_friendly))
    if f.max_price is not None:
        statement = statement.where(Dish.price <= f.max_price)
    if f.min_rating is not None:
        statement = statement.where(Dish.rating >= f.min_rating)
    if f.min_spice is not None:
        statement = statement.where(Dish.spice_level >= f.min_spice)
    if f.max_spice is not None:
        statement = statement.where(Dish.spice_level <= f.max_spice)
    if f.exclude_allergens:
        statement = statement.where(~col(Dish.allergens).overlap(f.exclude_allergens))

    found = [
        (dish, restaurant, eta_minutes(user, restaurant, dish.prep_minutes))
        for dish, restaurant in session.exec(statement)
        if (f.include_closed or is_taking_orders(restaurant))
        and (not f.cuisine or _matches(f.cuisine, restaurant.cuisine))
        and (not f.query or _matches(f.query, dish.name, restaurant.cuisine, restaurant.name))
    ]
    in_time = [row for row in found if f.max_eta is None or row[2] <= f.max_eta]
    verdicts = [(row, check_dish(user, row[0])) for row in in_time]
    blocked = [(row[0], verdict) for row, verdict in verdicts if not verdict.allowed]
    log_blocks(user, "search", blocked)
    allowed = [row for row, verdict in verdicts if verdict.allowed]
    # Best rated first, then fastest, then cheapest. The id makes the order always the same.
    allowed.sort(key=lambda row: (-row[0].rating, row[2], row[0].price, row[0].id))

    results: dict[str, RestaurantOut] = {}
    for dish, restaurant, _ in allowed[: f.limit]:
        if restaurant.id not in results:
            results[restaurant.id] = restaurant_out(user, restaurant)
        results[restaurant.id].dishes.append(dish_out(user, restaurant, dish))
    reason = None
    if user.diet is None and blocked:
        reason = blocked[0][1].message
    elif blocked and not allowed:
        reason = f"Your diet or allergies rule out all {len(blocked)} matching dishes."
    elif not allowed:
        reason = _why_nothing(session, city, f, min((row[2] for row in found), default=None))
    return SearchOut(
        city=city,
        total_dishes=len(allowed),
        blocked_dishes=len(blocked),
        restaurants=list(results.values()),
        reason=reason,
    )


def _why_nothing(session: Session, city: str, f: Filters, fastest: int | None) -> str:
    if fastest is not None:
        return f"Nothing arrives within {f.max_eta} minutes. The fastest match takes {fastest}."
    rows = session.exec(select(Restaurant).where(Restaurant.city == city)).all()
    cuisines = sorted({row.cuisine for row in rows})
    for wanted in (f.cuisine, f.query):
        # A query such as "chinese" names a cuisine that may exist, just not in this city.
        if not wanted:
            continue
        everywhere = session.exec(select(Restaurant.cuisine).distinct()).all()
        named = [c for c in everywhere if _matches(wanted, c)]
        if (named or wanted is f.cuisine) and not set(named) & set(cuisines):
            missing = named[0] if named else "such"
            return f"There are no {missing} restaurants in {city}. It has: {', '.join(cuisines)}."
    return f"No dish in {city} matches all of these filters. Try removing one."


def get_menu(session: Session, user: User, restaurant_id: str) -> MenuOut:
    """Every dish of any restaurant. Those this user may not order are marked, not hidden."""
    restaurant = session.get(Restaurant, restaurant_id)
    if restaurant is None:
        raise AppError("RESTAURANT_NOT_FOUND", f"There is no restaurant {restaurant_id}")
    dishes = session.exec(
        select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)
    ).all()
    verdicts = [(dish, check_dish(user, dish)) for dish in dishes]
    log_blocks(user, "menu", [pair for pair in verdicts if not pair[1].allowed])
    marked = [
        MenuDishOut(
            **dish_out(user, restaurant, dish).model_dump(),
            allowed=verdict.allowed,
            blocked_reason=verdict.message,
        )
        for dish, verdict in verdicts
    ]
    details = restaurant_out(user, restaurant).model_dump(exclude={"dishes"})
    return MenuOut(restaurant=MenuRestaurantOut(**details, dishes=marked))
