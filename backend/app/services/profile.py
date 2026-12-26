"""Profile rules: diets, allergens, cities and the user's position."""

import re

from sqlalchemy import func
from sqlmodel import Session, select

from app.models import Restaurant, User

DIETS = ("jain", "veg", "eggetarian", "nonveg")
ALLERGENS = ("peanut", "tree_nut", "dairy", "gluten", "soy", "egg", "shellfish")
CITIES = ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune")

CITY_SPELLINGS = {city.lower(): city for city in CITIES} | {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
}
_ALLERGEN_SPELLINGS = {
    "peanut": "peanut peanuts groundnut groundnuts",
    "tree_nut": "tree_nut tree_nuts treenut treenuts almond almonds cashew cashews walnut walnuts "
    "pistachio pistachios hazelnut hazelnuts",
    "dairy": "dairy milk lactose cheese butter ghee paneer curd",
    "gluten": "gluten wheat",
    "soy": "soy soya soybean soybeans",
    "egg": "egg eggs",
    "shellfish": "shellfish shell_fish prawn prawns shrimp shrimps crab crabs lobster lobsters",
}
ALLERGEN_SPELLINGS = {
    spelling: (allergen,)
    for allergen, spellings in _ALLERGEN_SPELLINGS.items()
    for spelling in spellings.split()
} | {
    # Just "nuts" could mean either kind, so block both.
    "nut": ("peanut", "tree_nut"),
    "nuts": ("peanut", "tree_nut"),
}


def clean_diet(value: str) -> str:
    diet = value.strip().lower()
    if diet not in DIETS:
        raise ValueError(f"Unknown diet {value!r}. Valid diets: {', '.join(DIETS)}")
    return diet


def clean_allergens(values: list[str]) -> list[str]:
    """Convert spellings to our names. An unknown one is an error: dropping it is unsafe."""
    found: set[str] = set()
    for value in values:
        key = re.sub(r"[\s_-]+", "_", value.strip().lower())
        if key not in ALLERGEN_SPELLINGS:
            raise ValueError(f"Unknown allergen {value!r}. Valid allergens: {', '.join(ALLERGENS)}")
        found.update(ALLERGEN_SPELLINGS[key])
    return [allergen for allergen in ALLERGENS if allergen in found]


def clean_city(value: str) -> str:
    city = CITY_SPELLINGS.get(value.strip().lower())
    if city is None:
        raise ValueError(f"Unknown city {value!r}. Valid cities: {', '.join(CITIES)}")
    return city


def city_centre(session: Session, city: str) -> tuple[float, float]:
    """The average position of the city's restaurants."""
    lat, lng = session.exec(
        select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(Restaurant.city == city)
    ).one()
    if lat is None:
        raise RuntimeError(f"No restaurants in {city}. Run: uv run python -m app.seed")
    return lat, lng


def apply_profile(session: Session, user: User, changes: dict) -> None:
    """Set only the given fields. The caller commits."""
    city_changed = "city" in changes and changes["city"] != user.city
    for field, value in changes.items():
        setattr(user, field, value)
    if changes.get("lat") is not None:
        return  # the user sent their own position
    if city_changed or user.lat is None or user.lng is None:
        user.lat, user.lng = city_centre(session, user.city) if user.city else (None, None)


def add_allergies(session: Session, user: User, allergens: list[str]) -> list[str]:
    """Only ever adds. Returns the full list."""
    session.refresh(user, with_for_update=True)
    user.allergens = clean_allergens([*user.allergens, *allergens])
    session.commit()
    session.refresh(user)
    return user.allergens


def update_profile(session: Session, user: User, changes: dict) -> User:
    # Lock the row, so two updates at once cannot mix one's city with the other's position.
    session.refresh(user, with_for_update=True)
    apply_profile(session, user, changes)
    session.commit()
    session.refresh(user)
    return user
