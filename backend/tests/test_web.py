"""Signing in with a cookie, and what the cookie may and may not do."""

import json

import httpx2
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlmodel import select, update

from app.api.deps import COOKIE
from app.config import Settings, get_settings
from app.main import app
from app.models import ApiToken, GuestStart, User, utcnow
from app.services.login_limit import GUEST_WINDOW
from tests.helpers import Shopper

SITE = "https://genie.example.com"
OURS = {"Origin": SITE}
GUEST = {"diet": "veg", "allergens": ["peanuts"], "city": "Pune"}
ACCOUNT = {"email": "a@example.com", "password": "long enough", "name": "Asha"}


@pytest.fixture
def web(client):
    """A browser on our website: it keeps cookies and sends our Origin."""
    return TestClient(app, base_url=SITE, headers=OURS)


def test_a_guest_can_start_and_order(web, session):
    started = web.post("/api/web/guest", json=GUEST)
    assert started.status_code == 201
    me = started.json()
    assert me["is_guest"] is True and me["profile"]["diet"] == "veg"
    assert me["profile"]["allergens"] == ["peanut"] and me["profile"]["city"] == "Pune"
    assert web.get("/api/me").json() == me


def test_the_cookie_is_locked_down_and_the_token_is_not_in_the_answer(web):
    for path, body in [
        ("guest", GUEST),
        ("signup", ACCOUNT),
        ("login", {k: ACCOUNT[k] for k in ("email", "password")}),
    ]:
        response = web.post(f"/api/web/{path}", json=body)
        assert response.status_code in {200, 201}, response.text
        cookie = response.headers["set-cookie"]
        assert cookie.startswith(f"{COOKIE}=twg_")
        for rule in ("HttpOnly", "Secure", "SameSite=lax", "Path=/"):
            assert rule in cookie
        assert "twg_" not in response.text


def test_logout_ends_the_session_itself(web, client):
    web.post("/api/web/guest", json=GUEST)
    token = web.cookies[COOKIE]
    assert web.post("/api/web/logout").status_code == 204
    assert COOKIE not in web.cookies
    assert web.get("/api/me").status_code == 401
    header = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/me", headers=header).status_code == 401
    assert web.post("/api/web/logout").status_code == 204  # again does no harm


@pytest.mark.parametrize(
    "origin",
    [
        None,
        "null",
        "https://evil.example",
        "http://genie.example.com",
        "https://genie.example.com.evil.example",
        "https://genie.example.com:8443",
        "http://localhost:5173",
    ],
)
def test_a_cookie_from_another_site_changes_nothing(web, session, origin):
    web.post("/api/web/guest", json=GUEST)
    if origin is None:
        del web.headers["Origin"]
    else:
        web.headers["Origin"] = origin
    for method, path, body in [
        ("POST", "/api/cart/items", {"dish_id": "D0001"}),
        ("PATCH", "/api/cart/items/D0001", {"quantity": 2}),
        ("DELETE", "/api/cart", None),
        ("POST", "/api/orders/preview", None),
        ("POST", "/api/chat", {"message": "yes", "confirm": True}),
        ("PATCH", "/api/me/profile", {"allergens": []}),
        ("POST", "/api/me/tokens", {"name": "x"}),
        ("POST", "/api/web/logout", None),
        ("POST", "/api/web/guest", GUEST),
        ("POST", "/api/web/login", {"email": "a@example.com", "password": "x"}),
    ]:
        response = web.request(method, path, json=body)
        assert response.status_code == 403, (method, path, response.text)
    assert web.get("/api/me").json()["profile"]["allergens"] == ["peanut"]


def test_a_bearer_header_needs_no_origin(client, session):
    assert Shopper(client, session).add("D0001").status_code == 200


def test_the_header_wins_over_the_cookie(web, session):
    web.post("/api/web/guest", json=GUEST)
    assert web.get("/api/me", headers={"Authorization": "Bearer wrong"}).status_code == 401


def test_mcp_takes_the_header_and_never_the_cookie(url, client, session):
    token = Shopper(client, session).token
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    headers = {"Accept": "application/json, text/event-stream"}
    good = httpx2.post(url, json=body, headers=headers | {"Authorization": f"Bearer {token}"})
    assert good.status_code == 200 and "place_order" in good.text
    cookie = {"Cookie": f"{COOKIE}={token}"}
    assert httpx2.post(url, json=body, headers=headers | cookie).status_code == 401


def test_guests_are_limited_per_ip(web, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "guests_per_hour", 2)
    codes = [web.post("/api/web/guest", json=GUEST).status_code for _ in range(3)]
    assert codes == [201, 201, 429]
    assert len(session.exec(select(User)).all()) == 2
    session.exec(update(GuestStart).values(created_at=utcnow() - GUEST_WINDOW))
    session.commit()
    assert web.post("/api/web/guest", json=GUEST).status_code == 201


@pytest.mark.parametrize(
    "change", [{"allergens": ["kryptonite"]}, {"diet": None}, {"city": "Paris"}, {"budget": 5}]
)
def test_a_guest_must_choose_real_values(web, session, change):
    assert web.post("/api/web/guest", json=GUEST | change).status_code == 422
    assert session.exec(select(ApiToken)).first() is None


def test_http_cookies_only_on_localhost():
    urls = {"database_url": "postgresql://x/y", "_env_file": None}
    assert Settings(cookie_secure=False, public_host="localhost", **urls).is_local
    with pytest.raises(ValidationError, match="only for localhost"):
        Settings(cookie_secure=False, public_host="api.example.com", **urls)


def test_the_session_is_not_in_the_api_docs_or_logs(web, caplog):
    web.post("/api/web/guest", json=GUEST)
    assert web.cookies[COOKIE] not in caplog.text + json.dumps(web.get("/api/me").json())


# --- pages ---


def test_pages_and_mcp_live_on_one_site(url, built):
    site = url.removesuffix("/mcp")
    for path in ("/", "/home", "/connect", "/chat", "/login", "/orders", "/profile"):
        page = httpx2.get(site + path)
        assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
        assert "script-src" not in page.headers["content-security-policy"]  # default-src: self
        assert page.headers["cache-control"] == "no-cache"
    script = page.text.split('src="')[1].split('"')[0]
    assert script.startswith("/assets/")
    asset = httpx2.get(site + script)
    assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
    assert httpx2.get(f"{site}/assets/nothing.js").status_code == 404
    assert httpx2.get(f"{site}/assets/..%2f..%2fpackage.json").status_code == 404
    assert httpx2.get(f"{site}/mascot.png").headers["content-type"] == "image/png"
    assert httpx2.get(f"{site}/health").json() == {"status": "ok"}
    assert httpx2.post(url, json={}).status_code == 401  # /mcp still answers for itself
