from fastapi.testclient import TestClient
from sqlmodel import Session

from app.api import health
from app.db import get_session, make_engine
from app.main import app


def test_health_is_ok_when_the_database_answers(migrated):
    response = TestClient(app).get("/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


def test_health_fails_when_the_database_is_down():
    def broken_session():
        # Nothing listens on port 1.
        with Session(make_engine("postgresql+psycopg://x:x@127.0.0.1:1/x")) as session:
            yield session

    app.state.database_answered = False
    app.dependency_overrides[get_session] = broken_session
    try:
        assert TestClient(app).get("/health").status_code == 503
    finally:
        app.dependency_overrides.clear()


def test_health_asks_the_database_only_until_it_has_answered(migrated, monkeypatch):
    """A host calls this all day, and that must not keep a serverless database awake."""
    asked = []
    monkeypatch.setattr(health, "database_answers", lambda _: asked.append(1) or len(asked) > 1)
    app.state.database_answered = False
    answers = [TestClient(app).get("/health").status_code for _ in range(5)]
    assert answers == [503, 200, 200, 200, 200] and len(asked) == 2


def test_an_error_shows_no_details(client, monkeypatch):
    def broken(_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(health, "database_answers", broken)
    app.state.database_answered = False
    response = TestClient(app, raise_server_exceptions=False).get("/health")
    assert (response.status_code, response.json()["code"]) == (500, "SERVER_ERROR")
    assert "secret" not in response.text
    assert app.debug is False
