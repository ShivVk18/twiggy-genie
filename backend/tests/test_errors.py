"""Every HTTP error has the same form, and tells a visitor nothing about our setup."""

import pytest
from fastapi.testclient import TestClient

from app.api import health
from app.config import get_settings
from app.main import app
from app.services import orders
from tests.helpers import Shopper


def check(response, status, code):
    body = response.json()
    assert (response.status_code, body["code"]) == (status, code), response.text
    assert body["message"][0].isupper() and body["message"].endswith((".", "!", "?"))
    return body


@pytest.mark.parametrize(
    ("method", "path", "body", "status", "code"),
    [
        ("GET", "/api/nothing-here", None, 404, "NOT_FOUND"),
        ("GET", "/nothing-here", None, 404, "NOT_FOUND"),
        ("GET", "/assets/nothing.js", None, 404, "NOT_FOUND"),
        ("GET", "/api/me", None, 401, "NOT_SIGNED_IN"),
        ("POST", "/api/auth/login", {"email": "a@b.co", "password": "x" * 9}, 401, "WRONG_LOGIN"),
        ("POST", "/internal/release-due", None, 503, "NOT_ENABLED"),
    ],
)
def test_one_form_for_every_error(client, monkeypatch, method, path, body, status, code):
    monkeypatch.setattr(get_settings(), "release_secret", None)
    said = check(client.request(method, path, json=body), status, code)
    assert said["detail"] == said["message"]
    assert not any(word in said["message"] for word in (".env", "SECRET", "KEY", "npm"))


def test_a_business_error(client, session):
    response = Shopper(client, session).call("GET", "/restaurants/R999/menu")
    assert "R999" in check(response, 404, "RESTAURANT_NOT_FOUND")["message"]


def test_an_invalid_field_is_named_and_never_repeated(client):
    body = {"email": "a@example.com", "password": "abc12", "name": "A"}
    response = client.post("/api/auth/signup", json=body)
    said = check(response, 422, "INVALID_REQUEST")
    assert "password" in said["message"] and said["detail"][0]["loc"] == ["body", "password"]
    assert "abc12" not in response.text
    bad = client.post("/api/auth/login", content="{", headers={"Content-Type": "application/json"})
    assert "not valid JSON" in check(bad, 422, "INVALID_REQUEST")["message"]


def test_a_crash_says_nothing_about_its_cause(monkeypatch):
    def broken(_):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(health, "database_answers", broken)
    monkeypatch.setattr(app.state, "database_answered", False, raising=False)
    response = TestClient(app, raise_server_exceptions=False).get("/health")
    check(response, 500, "SERVER_ERROR")
    assert "secret" not in response.text


def test_every_status_that_cannot_be_cancelled_has_words():
    late = {status for status, moves in orders.MOVES.items() if "CANCELLED" not in moves}
    assert set(orders.TOO_LATE) == late
