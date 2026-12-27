import json
import sys
from datetime import time

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, func, select

from app.models import Dish, Restaurant
from app.seed import DATA_DIR, SeedError, main, seed


def count(session: Session, table) -> int:
    return session.exec(select(func.count()).select_from(table)).one()


def snapshot(session: Session) -> list:
    return [
        session.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
        for table in ("restaurants", "dishes")
    ]


def test_counts(session):
    assert count(session, Restaurant) == 120
    assert count(session, Dish) == 3000


def test_known_ids_exist(session):
    assert session.get(Restaurant, "R001").name == "Chaat Hub 1"
    dish = session.get(Dish, "D0001")
    assert (dish.name, dish.restaurant_id) == ("Mysore Masala Dosa", "R001")


def test_nine_restaurants_are_closed(session):
    closed = select(Restaurant).where(col(Restaurant.is_open).is_(False))
    assert len(session.exec(closed).all()) == 9


def test_seeding_twice_changes_nothing(session):
    before = snapshot(session)
    seed(session)
    assert snapshot(session) == before


def test_seed_repairs_a_changed_row(session):
    session.get(Dish, "D0001").price = 1
    session.commit()
    seed(session)
    session.expire_all()
    assert session.get(Dish, "D0001").price == 343


def test_every_value_matches_the_files(session):
    for file, table in (("restaurants.json", Restaurant), ("dishes.json", Dish)):
        for row in json.loads((DATA_DIR / file).read_text()):
            saved = session.get(table, row["id"]).model_dump()
            if "open_hours" in row:
                opens, closes = saved.pop("opens_at"), saved.pop("closes_at")
                saved["open_hours"] = f"{opens:%H:%M}-{closes:%H:%M}"
            if table is Dish:
                assert saved.pop("is_available") is True  # not in the files, and true by default
            assert saved == row


def test_hours_past_midnight_are_kept(session):
    late = select(Restaurant).where(Restaurant.closes_at < Restaurant.opens_at)
    rows = session.exec(late).all()
    assert len(rows) == 12
    assert {(r.opens_at, r.closes_at) for r in rows} == {(time(18), time(2))}


def test_spice_level_zero_is_allowed(session):
    assert len(session.exec(select(Dish).where(Dish.spice_level == 0)).all()) == 430


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"price": 0}, "price"),
        ({"price": "343"}, "price"),
        ({"spice_level": 6}, "spice_level"),
        ({"restaurant_id": "R999"}, "unknown restaurant_id R999"),
        ({"id": "D0002"}, "appears twice"),
    ],
)
def test_one_bad_row_stops_the_seed(session, tmp_path, change, message):
    before = snapshot(session)
    dishes = json.loads((DATA_DIR / "dishes.json").read_text())
    dishes[0] |= change
    (tmp_path / "dishes.json").write_text(json.dumps(dishes))
    (tmp_path / "restaurants.json").write_text((DATA_DIR / "restaurants.json").read_text())
    with pytest.raises(SeedError, match=message):
        seed(session, tmp_path)
    assert snapshot(session) == before


def test_wrong_final_count_saves_nothing(session, tmp_path):
    before = snapshot(session)
    dishes = json.loads((DATA_DIR / "dishes.json").read_text())
    dishes.append(dishes[0] | {"id": "D3001"})
    (tmp_path / "dishes.json").write_text(json.dumps(dishes))
    (tmp_path / "restaurants.json").write_text((DATA_DIR / "restaurants.json").read_text())
    with pytest.raises(SeedError, match="found 120 and 3001"):
        seed(session, tmp_path)
    assert snapshot(session) == before


@pytest.mark.parametrize("change", ["price = 0", "spice_level = 6", "veg_type = 'vegan'"])
def test_database_rejects_bad_values(session, change):
    with pytest.raises(IntegrityError):
        session.execute(text(f"UPDATE dishes SET {change} WHERE id = 'D0001'"))


def test_if_empty_leaves_existing_data_alone(session, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["seed", "--if-empty"])
    monkeypatch.setattr("app.seed.seed", lambda _: pytest.fail("it loaded the data again"))
    main()
    assert "nothing was loaded" in capsys.readouterr().out
