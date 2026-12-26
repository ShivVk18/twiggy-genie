"""Load data/restaurants.json and data/dishes.json. Run: uv run python -m app.seed

Safe to run again: rows are matched by id and updated, never duplicated. With --if-empty it does
nothing when there are restaurants already, which is what a starting server uses.
"""

import argparse
import json
import re
import sys
from datetime import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, SQLModel, select

from app.config import BACKEND_DIR
from app.db import engine
from app.models import Dish, Restaurant

DATA_DIR = BACKEND_DIR / "data"
EXPECTED_RESTAURANTS = 120
EXPECTED_DISHES = 3000


class SeedError(Exception):
    """Something is wrong with the data. Nothing was saved."""


class Row(BaseModel):
    # strict: "300" is not accepted as a number. forbid: an unknown field is an error.
    model_config = ConfigDict(strict=True, extra="forbid")


class RestaurantRow(Row):
    id: str = Field(pattern=r"^R\d{3}$")
    name: str = Field(min_length=1)
    city: Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
    cuisine: str = Field(min_length=1)
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: float = Field(ge=0, le=5)
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)

    @field_validator("open_hours")
    @classmethod
    def _check_hours(cls, value: str) -> str:
        split_hours(value)
        return value

    def to_table_row(self) -> dict:
        row = self.model_dump(exclude={"open_hours"})
        row["opens_at"], row["closes_at"] = split_hours(self.open_hours)
        return row


class DishRow(Row):
    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str
    name: str = Field(min_length=1)
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)  # the dataset README says 1 to 5, but 430 dishes have 0
    allergens: list[str]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)


def split_hours(value: str) -> tuple[time, time]:
    """ "18:00-02:00" becomes (18:00, 02:00). Both are kept as given, even past midnight."""
    if not re.fullmatch(r"\d\d:\d\d-\d\d:\d\d", value):
        raise ValueError('open_hours must look like "10:00-23:00"')
    opens, closes = value.split("-")
    return time.fromisoformat(opens), time.fromisoformat(closes)


def load_rows[T: Row](path: Path, model: type[T]) -> list[T]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SeedError(f"Cannot read {path}: {error}") from error
    if not isinstance(raw, list):
        raise SeedError(f"{path.name}: expected a list of rows")

    rows: list[T] = []
    seen: set[str] = set()
    for number, item in enumerate(raw, start=1):
        row_id = item.get("id") if isinstance(item, dict) else None
        where = f"{path.name} row {number} (id {row_id})"
        try:
            row = model.model_validate(item)
        except ValidationError as error:
            raise SeedError(f"{where} is not valid:\n{error}") from error
        if row_id in seen:
            raise SeedError(f"{where}: this id appears twice")
        seen.add(row_id)
        rows.append(row)
    return rows


def upsert(session: Session, table: type[SQLModel], rows: list[dict]) -> None:
    """Insert each row, or update it when its id already exists."""
    statement = insert(table)
    updates = {name: statement.excluded[name] for name in rows[0] if name != "id"}
    session.execute(
        statement.on_conflict_do_update(index_elements=["id"], set_=updates),
        rows,
    )


def seed(session: Session, data_dir: Path = DATA_DIR) -> tuple[int, int]:
    """Check every row, save them all in one transaction, and return the final counts."""
    restaurants = load_rows(data_dir / "restaurants.json", RestaurantRow)
    dishes = load_rows(data_dir / "dishes.json", DishRow)
    known = {restaurant.id for restaurant in restaurants}
    for dish in dishes:
        if dish.restaurant_id not in known:
            raise SeedError(f"Dish {dish.id} has unknown restaurant_id {dish.restaurant_id}")
    if not restaurants or not dishes:
        raise SeedError("The data files are empty")

    # Restaurants first: each dish points at one.
    upsert(session, Restaurant, [restaurant.to_table_row() for restaurant in restaurants])
    upsert(session, Dish, [dish.model_dump() for dish in dishes])

    counts = (
        session.exec(select(func.count()).select_from(Restaurant)).one(),
        session.exec(select(func.count()).select_from(Dish)).one(),
    )
    if counts != (EXPECTED_RESTAURANTS, EXPECTED_DISHES):
        session.rollback()
        raise SeedError(
            f"Expected {EXPECTED_RESTAURANTS} restaurants and {EXPECTED_DISHES} dishes, "
            f"but found {counts[0]} and {counts[1]}. Nothing was saved."
        )
    session.commit()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.seed")
    parser.add_argument("--if-empty", action="store_true", help="do nothing if there is data")
    options = parser.parse_args()
    try:
        with Session(engine) as session:
            # Both tables are filled in one transaction, so one of them says enough.
            if options.if_empty and session.exec(select(Restaurant.id).limit(1)).first():
                print("The tables have data already, so nothing was loaded")
                return
            restaurants, dishes = seed(session)
    except SeedError as error:
        sys.exit(f"Seed failed: {error}")
    except SQLAlchemyError as error:
        reason = getattr(error, "orig", None) or error
        sys.exit(f"Seed failed, database error: {reason}\nDid you run: uv run alembic upgrade head")
    print(f"restaurants: {restaurants}")
    print(f"dishes: {dishes}")


if __name__ == "__main__":
    main()
