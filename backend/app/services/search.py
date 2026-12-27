"""Finding dishes, listing restaurants, and reading one menu."""

import re
from collections.abc import Callable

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
    RestaurantsOut,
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


type Test = Callable[[Dish, Restaurant], bool]


def _needs(f: Filters) -> list[Test]:
    """Diet and allergies. Nobody is ever advised to search without these."""
    tests: list[Test] = []
    if f.veg_only:
        tests.append(lambda dish, _: dish.veg_type == "veg")
    if f.jain_only:
        tests.append(lambda dish, _: dish.jain_friendly)
    if f.exclude_allergens:
        tests.append(lambda dish, _: not set(dish.allergens) & set(f.exclude_allergens))
    return tests


def _words_asked(f: Filters) -> list[Test]:
    query = f.query
    if not query:
        return []
    return [lambda dish, place: _matches(query, dish.name, place.cuisine, place.name)]


def _wishes(f: Filters) -> dict[str, Test]:
    """The other filters, each under the name it has in a sentence."""
    tests: dict[str, Test] = {}
    if f.cuisine:
        cuisine = f.cuisine
        tests[f"the cuisine {cuisine}"] = lambda _, place: _matches(cuisine, place.cuisine)
    if (price := f.max_price) is not None:
        tests[f"the highest price of ₹{price}"] = lambda dish, _: dish.price <= price
    if (rating := f.min_rating) is not None:
        tests[f"the lowest rating of {rating:g}"] = lambda dish, _: dish.rating >= rating
    if (mildest := f.min_spice) is not None:
        tests[f"the lowest spice level of {mildest}"] = lambda dish, _: dish.spice_level >= mildest
    if (hottest := f.max_spice) is not None:
        tests[f"the highest spice level of {hottest}"] = lambda dish, _: dish.spice_level <= hottest
    return tests


def search(session: Session, user: User, filters: Filters) -> SearchOut:
    f = _spicy_is_a_level(filters)
    city = require_city(user)
    # One query for everything. A city has a few hundred dishes, so the rest is quick in Python.
    statement = (
        select(Dish, Restaurant)
        .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
        .where(Restaurant.city == city, col(Dish.is_available))
    )
    tests = [*_needs(f), *_words_asked(f), *_wishes(f).values()]
    found = [
        (dish, restaurant, eta_minutes(user, restaurant, dish.prep_minutes))
        for dish, restaurant in session.exec(statement)
        if (f.include_closed or is_taking_orders(restaurant))
        and all(test(dish, restaurant) for test in tests)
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
        reason += _real_dishes(user, f, _all_dishes(session, city))
    elif not allowed:
        reason = _why_nothing(session, user, f, min((row[2] for row in found), default=None))
    return SearchOut(
        city=city,
        total_dishes=len(allowed),
        blocked_dishes=len(blocked),
        restaurants=list(results.values()),
        reason=reason,
    )


def _all_dishes(session: Session, city: str) -> list[tuple[Dish, Restaurant]]:
    statement = select(Dish, Restaurant).join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
    return list(session.exec(statement.where(Restaurant.city == city)))


def _fits(user: User, f: Filters, dish: Dish, place: Restaurant) -> bool:
    return check_dish(user, dish).allowed and all(test(dish, place) for test in _needs(f))


def _real_dishes(user: User, f: Filters, rows: list[tuple[Dish, Restaurant]]) -> str:
    """What this user could have instead. Without it, an AI model offers dishes nobody sells."""
    names = {
        re.sub(r" \(.*\)$", "", dish.name)
        for dish, place in rows
        if dish.is_available and is_taking_orders(place) and _fits(user, f, dish, place)
    }
    return f" Dishes that fit: {', '.join(sorted(names))}." if names else ""


def _why_nothing(session: Session, user: User, f: Filters, fastest: int | None) -> str:
    """Which filter ruled everything out, so that nobody has to guess."""
    if fastest is not None:
        return f"Nothing arrives within {f.max_eta} minutes. The fastest match takes {fastest}."
    city = require_city(user)
    rows = _all_dishes(session, city)
    cuisines = sorted({place.cuisine for _, place in rows})
    for wanted in (f.cuisine, f.query):
        # A query such as "chinese" names a cuisine that may exist, just not in this city.
        if not wanted:
            continue
        everywhere = session.exec(select(Restaurant.cuisine).distinct()).all()
        named = [c for c in everywhere if _matches(wanted, c)]
        if (named or wanted is f.cuisine) and not set(named) & set(cuisines):
            missing = named[0] if named else "such"
            return f"There are no {missing} restaurants in {city}. It has: {', '.join(cuisines)}."

    named_so = [row for row in rows if all(test(*row) for test in _words_asked(f))]
    on_sale = [
        (dish, place)
        for dish, place in named_so
        if dish.is_available and (f.include_closed or is_taking_orders(place))
    ]
    fitting = [row for row in on_sale if _fits(user, f, *row)]
    if not fitting:
        avoid = set(f.exclude_allergens)
        if not named_so:
            text = f'No dish or restaurant in {city} matches the words "{f.query}".'
        elif not on_sale:
            text = "What matches is closed or not available right now."
        elif avoid and all(set(dish.allergens) & avoid for dish, _ in on_sale):
            named = ", ".join(f.exclude_allergens).replace("_", " ")
            text = f"All {len(on_sale)} matching dishes contain {named}."
        else:
            text = f"The diet or allergies rule out all {len(on_sale)} matching dishes."
        return text + _real_dishes(user, f, rows)

    wishes = _wishes(f)
    guilty = [name for name, test in wishes.items() if not any(test(*row) for row in fitting)]
    others = [test for name, test in wishes.items() if name not in guilty]
    left = [row for row in fitting if all(test(*row) for test in others)]
    if not guilty or not left:  # it takes several of them together
        guilty = [n for n, test in wishes.items() if not all(test(*row) for row in fitting)]
        left = fitting
    text = f"Nothing is left because of {' and '.join(guilty)}. "
    text += f"Without that, {len(left)} dishes match."
    if any("price" in name for name in guilty):
        text += f" The cheapest is ₹{min(dish.price for dish, _ in left)}."
    return text


def list_restaurants(session: Session, user: User, cuisine: str | None = None) -> RestaurantsOut:
    """Every restaurant in the user's city, closed ones too. Open first, then best rated."""
    city = require_city(user)
    places = session.exec(select(Restaurant).where(Restaurant.city == city)).all()
    found = [
        restaurant_out(user, place)
        for place in places
        if not cuisine or _matches(cuisine, place.cuisine)
    ]
    found.sort(key=lambda place: (not place.is_open, -place.rating, place.id))
    reason = None
    if not found:
        cuisines = ", ".join(sorted({place.cuisine for place in places}))
        reason = f"No restaurant in {city} has the cuisine {cuisine}. It has: {cuisines}."
    return RestaurantsOut(city=city, restaurants=found, reason=reason)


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
            allowed=verdict.allowed and dish.is_available,
            blocked_reason=verdict.message
            or (None if dish.is_available else "Not available right now"),
        )
        for dish, verdict in verdicts
    ]
    details = restaurant_out(user, restaurant).model_dump(exclude={"dishes"})
    return MenuOut(restaurant=MenuRestaurantOut(**details, dishes=marked))
