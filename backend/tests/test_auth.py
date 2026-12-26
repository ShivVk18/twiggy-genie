import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlmodel import col, select, update

from app.config import get_settings
from app.main import app
from app.models import ApiToken, LoginFailure, User, utcnow
from app.services import auth
from app.services.login_limit import MAX_PER_EMAIL, MAX_PER_IP, HourlyCount

PASSWORD = "correct horse battery"


def signup(client, email="asha@example.com", **extra):
    body = {"email": email, "password": PASSWORD, "name": "Asha"} | extra
    return client.post("/api/auth/signup", json=body)


def login(client, email="asha@example.com", password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def me(client, token):
    return client.get("/api/me", headers=bearer(token))


def test_signup_login_me_logout(client):
    created = signup(client, city="Pune", diet="veg", allergens=["milk"])
    assert created.status_code == 201
    assert created.json()["user"]["profile"]["allergens"] == ["dairy"]

    token = login(client).json()["token"]
    assert token.startswith("twg_")
    response = me(client, token)
    assert response.status_code == 200
    assert response.json()["email"] == "asha@example.com"

    assert client.post("/api/auth/logout", headers=bearer(token)).status_code == 204
    assert me(client, token).status_code == 401
    # Only the current token was revoked.
    assert me(client, created.json()["token"]).status_code == 200


def test_wrong_email_and_wrong_password_look_the_same(client, monkeypatch):
    signup(client)
    checked = []
    real = auth._hasher.verify

    class Spy:
        def verify(self, password_hash, password):
            checked.append(password_hash)
            return real(password_hash, password)

    monkeypatch.setattr(auth, "_hasher", Spy())
    wrong_password = login(client, password="not the password")
    wrong_email = login(client, email="nobody@example.com")
    assert wrong_password.status_code == wrong_email.status_code == 401
    assert wrong_password.json() == wrong_email.json()
    # Both did one full Argon2 check, so both take similar time.
    assert len(checked) == 2 and checked[1] == auth._DUMMY_HASH


@pytest.mark.parametrize("email", ["asha@example.com", "ASHA@Example.COM", " Asha@example.com "])
def test_duplicate_email_in_any_letter_case(client, email):
    signup(client)
    assert signup(client, email=email).status_code == 409
    assert login(client, email=email).status_code == 200


def test_two_signups_at_the_same_moment(client, session):
    start = Barrier(6)

    def one(_):
        start.wait()
        return signup(TestClient(app)).status_code

    with ThreadPoolExecutor(6) as pool:
        assert sorted(pool.map(one, range(6))) == [201] + [409] * 5
    assert len(session.exec(select(User)).all()) == 1


@pytest.mark.parametrize("password", ["short77", ""])
def test_short_password_is_refused_and_not_repeated(client, password):
    response = signup(client, password=password)
    assert response.status_code == 422
    assert "input" not in response.text
    if password:
        assert password not in response.text


def test_missing_field_does_not_repeat_the_password(client):
    response = client.post(
        "/api/auth/signup", json={"email": "a@example.com", "password": PASSWORD}
    )
    assert response.status_code == 422
    assert PASSWORD not in response.text


@pytest.mark.parametrize("change", ["expires_at", "revoked_at"])
def test_expired_and_revoked_tokens_are_rejected(client, session, change):
    token = signup(client).json()["token"]
    assert me(client, token).status_code == 200
    session.exec(update(ApiToken).values({change: utcnow() - timedelta(seconds=1)}))
    session.commit()
    assert me(client, token).status_code == 401


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer twg_wrong"}, {"Authorization": "Basic abc"}]
)
def test_no_valid_token(client, headers):
    response = client.get("/api/me", headers=headers)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_the_stored_hash_does_not_work_as_a_token(client, session):
    signup(client)
    assert me(client, session.exec(select(ApiToken.token_hash)).one()).status_code == 401


def test_token_lifetimes(client, session):
    token = signup(client).json()["token"]
    client.post("/api/me/tokens", json={"name": "Claude"}, headers=bearer(token))
    client.post("/api/eval/token", json={"diet": "veg", "city": "Pune"})
    lifetimes = {t.kind: t.expires_at - t.created_at for t in session.exec(select(ApiToken))}
    assert lifetimes == {
        "login": timedelta(days=30),
        "mcp": timedelta(days=90),
        "eval": timedelta(hours=24),
    }


def test_mcp_token_is_shown_once_and_can_be_revoked(client):
    headers = bearer(signup(client).json()["token"])
    created = client.post("/api/me/tokens", json={"name": "Claude"}, headers=headers)
    assert created.status_code == 201
    raw = created.json()["token"]
    assert me(client, raw).status_code == 200

    listed = client.get("/api/me/tokens", headers=headers)
    assert [t["name"] for t in listed.json()] == ["Claude", None]
    assert set(listed.json()[0]) == {"id", "kind", "name", "created_at", "expires_at"}
    assert raw not in listed.text

    url = f"/api/me/tokens/{created.json()['id']}"
    assert client.delete(url, headers=headers).status_code == 204
    assert me(client, raw).status_code == 401
    assert len(client.get("/api/me/tokens", headers=headers).json()) == 1


def test_one_user_cannot_see_or_revoke_anothers_tokens(client):
    asha = bearer(signup(client).json()["token"])
    ravi = bearer(signup(client, email="ravi@example.com").json()["token"])
    created = client.post("/api/me/tokens", json={"name": "Asha's"}, headers=asha).json()

    assert created["id"] not in client.get("/api/me/tokens", headers=ravi).text
    assert client.delete(f"/api/me/tokens/{created['id']}", headers=ravi).status_code == 404
    assert me(client, created["token"]).status_code == 200


def test_user_id_cannot_be_chosen_by_the_caller(client, session):
    ravi = signup(client, email="ravi@example.com").json()["token"]
    asha = signup(client).json()["token"]
    ravi_id = session.exec(select(User.id).where(User.email == "ravi@example.com")).one()

    seen = client.get(f"/api/me?user_id={ravi_id}", headers=bearer(asha)).json()
    assert seen["email"] == "asha@example.com"
    body = {"user_id": str(ravi_id), "budget": 1}
    response = client.patch("/api/me/profile", json=body, headers=bearer(asha))
    assert response.status_code == 422
    assert me(client, ravi).json()["profile"]["budget"] is None


def test_raw_secrets_are_never_stored_logged_or_returned(client, session, caplog):
    caplog.set_level(logging.DEBUG)
    created = signup(client)
    raw = created.json()["token"]
    login(client, password="a wrong password")
    client.post("/api/me/tokens", json={"name": "Claude"}, headers=bearer(raw))
    signup(client)  # a duplicate, so the database reports an error

    stored = ""
    for table in ("users", "api_tokens", "login_failures"):
        stored += str(session.execute(text(f"SELECT * FROM {table}")).all())
    password_hash = session.exec(select(User.password_hash)).one()
    assert password_hash.startswith("$argon2id$")
    for secret in (raw, PASSWORD, "a wrong password"):
        assert secret not in stored
        assert secret not in caplog.text
    assert "password" not in created.text
    assert password_hash not in caplog.text


def test_repeated_failed_logins_are_limited(client):
    signup(client)
    signup(client, email="ravi@example.com")
    for _ in range(MAX_PER_EMAIL):
        assert login(client, password="wrong").status_code == 401
    blocked = login(client)  # even the right password must wait
    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0
    # Another account and another IP are not affected.
    assert login(client, email="ravi@example.com").status_code == 200
    assert login(TestClient(app, client=("10.0.0.9", 1))).status_code == 200


def test_a_burst_of_guesses_cannot_pass_the_limit(client):
    signup(client)
    with ThreadPoolExecutor(12) as pool:
        codes = list(pool.map(lambda _: login(client, password="wrong").status_code, range(12)))
    assert codes.count(401) == MAX_PER_EMAIL


def test_many_emails_from_one_ip_are_limited(client, session):
    session.add_all(LoginFailure(ip="testclient", email=f"{i}@x.com") for i in range(MAX_PER_IP))
    session.commit()
    assert login(client, email="new@example.com").status_code == 429


def test_the_limit_ends_and_success_resets_it(client, session):
    signup(client)
    for _ in range(MAX_PER_EMAIL - 1):
        login(client, password="wrong")
    assert login(client).status_code == 200
    assert session.exec(select(LoginFailure)).all() == []

    for _ in range(MAX_PER_EMAIL):
        login(client, password="wrong")
    assert login(client).status_code == 429
    old = utcnow() - timedelta(minutes=16)
    session.exec(update(LoginFailure).values(created_at=old))
    session.commit()
    assert login(client).status_code == 200


def test_two_eval_calls_make_two_users(client, session):
    first = {"diet": "jain", "allergens": ["peanuts"], "city": "Mumbai", "budget": 300}
    tokens = [
        client.post("/api/eval/token", json=body).json()
        for body in (first, {"diet": "eggetarian", "city": "delhi"})
    ]
    assert all(set(t) == {"token"} for t in tokens)
    one, two = (me(client, t["token"]).json() for t in tokens)
    assert one["email"] != two["email"]

    def profile(user):
        return {k: user["profile"][k] for k in ("diet", "allergens", "city", "budget")}

    assert profile(one) == first | {"allergens": ["peanut"]}
    assert profile(two) == {"diet": "eggetarian", "allergens": [], "city": "Delhi", "budget": 500}
    evals = session.exec(select(User).where(col(User.is_eval))).all()
    assert len(evals) == 2 and all(u.password_hash is None and u.lat for u in evals)


def test_test_tokens_have_a_high_limit_for_each_ip(client, monkeypatch):
    body = {"diet": "veg", "city": "Pune"}
    monkeypatch.setattr("app.services.auth.eval_tokens", HourlyCount())
    assert get_settings().eval_tokens_per_hour >= 1000  # far more than any test run needs
    monkeypatch.setattr(get_settings(), "eval_tokens_per_hour", 3)
    answers = [client.post("/api/eval/token", json=body) for _ in range(4)]
    assert [answer.status_code for answer in answers] == [200, 200, 200, 429]
    assert 0 < int(answers[-1].headers["Retry-After"]) <= 3600
    # Someone else is not affected.
    other = TestClient(app, client=("203.0.113.9", 1))
    assert other.post("/api/eval/token", json=body).status_code == 200
