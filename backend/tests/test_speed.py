"""What keeps the website quick must not make it wrong."""

import pytest
from sqlalchemy import text
from sqlalchemy.pool import QueuePool

from app import db
from app.config import get_settings


@pytest.fixture
def small_engine(migrated):
    engine = db.make_engine(get_settings().database_url)
    assert isinstance(engine.pool, QueuePool)
    yield engine
    engine.dispose()


def ask(engine) -> int:
    with engine.connect() as connection:
        return connection.execute(text("SELECT pg_backend_pid()")).scalar_one()


def kill(engine, pid: int) -> None:
    other = db.make_engine(get_settings().database_url)
    with other.connect() as connection:
        connection.execute(text("SELECT pg_terminate_backend(:pid)"), {"pid": pid})
    other.dispose()


def test_an_idle_connection_that_was_closed_is_replaced(small_engine, monkeypatch):
    first = ask(small_engine)
    assert ask(small_engine) == first
    monkeypatch.setattr(db, "IDLE_SECONDS", 0)
    kill(small_engine, first)
    assert ask(small_engine) != first


def test_only_an_idle_connection_is_checked(small_engine, monkeypatch):
    pings = []
    ping = small_engine.dialect.do_ping
    monkeypatch.setattr(small_engine.dialect, "do_ping", lambda c: pings.append(1) or ping(c))
    ask(small_engine)
    ask(small_engine)
    assert not pings
    monkeypatch.setattr(db, "IDLE_SECONDS", 0)
    ask(small_engine)
    assert pings


def test_long_answers_are_compressed_for_those_who_can_read_it(client):
    packed = client.get("/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert packed.headers["Content-Encoding"] == "gzip" and packed.json()["paths"]
    plain = client.get("/openapi.json", headers={"Accept-Encoding": "identity"})
    assert "Content-Encoding" not in plain.headers
