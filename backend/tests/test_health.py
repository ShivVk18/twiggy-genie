from fastapi.testclient import TestClient
from sqlmodel import Session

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

    app.dependency_overrides[get_session] = broken_session
    try:
        assert TestClient(app).get("/health").status_code == 503
    finally:
        app.dependency_overrides.clear()
