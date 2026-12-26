import pytest
from sqlalchemy import text

from app.services.profile import ALLERGENS, clean_allergens


@pytest.fixture
def user(client):
    """Changes the profile of a new user in Pune, and returns the response."""
    body = {"email": "a@example.com", "password": "long enough", "name": "A", "city": "Pune"}
    token = client.post("/api/auth/signup", json=body).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    return lambda **changes: client.patch("/api/me/profile", json=changes, headers=headers)


def centre(session, city):
    row = session.execute(
        text("SELECT avg(lat), avg(lng) FROM restaurants WHERE city = :c"), {"c": city}
    ).one()
    return pytest.approx(tuple(row))


def position(response):
    assert response.status_code == 200, response.text
    profile = response.json()["profile"]
    return profile["lat"], profile["lng"]


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        (["Peanuts", "tree nuts", "MILK"], ["peanut", "tree_nut", "dairy"]),
        (
            ["tree-nut", "tree_nut", "Shell Fish", "eggs", "soya"],
            ["tree_nut", "soy", "egg", "shellfish"],
        ),
        (["nuts"], ["peanut", "tree_nut"]),
        ([], []),
    ],
)
def test_allergen_spellings(sent, stored):
    assert clean_allergens(sent) == stored


def test_every_allergen_in_the_menu_is_known(session):
    used = session.execute(text("SELECT DISTINCT unnest(allergens) FROM dishes")).scalars()
    assert set(used) == set(ALLERGENS)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"allergens": ["peanut", "kiwi"]}, ", ".join(ALLERGENS)),
        ({"allergens": [""]}, "Unknown allergen"),
        ({"allergens": None}, "valid list"),
        ({"alergens": ["peanut"]}, "Extra inputs"),
        ({"city": "Paris"}, "Valid cities: Bengaluru"),
        ({"diet": "keto"}, "Valid diets: jain"),
        ({"lat": 18.5}, "together"),
        ({"lat": 18.5, "lng": None}, "together"),
        ({"lat": 91, "lng": 0}, "less than or equal"),
        ({"budget": 0}, "greater than 0"),
        ({"budget": 10**12}, "less than or equal"),
        ({"address": "a\u0000b"}, "match pattern"),
    ],
)
def test_bad_values_are_refused(user, change, message):
    response = user(**change)
    assert response.status_code == 422
    assert message in response.text


@pytest.mark.parametrize("change", [{"allergens": ["kiwi"]}, {"city": "Paris"}])
def test_signup_and_eval_refuse_unknown_values_too(client, session, change):
    account = {"email": "b@example.com", "password": "long enough", "name": "B"}
    assert client.post("/api/auth/signup", json=account | change).status_code == 422
    body = {"diet": "veg", "city": "Pune"} | change
    assert client.post("/api/eval/token", json=body).status_code == 422
    assert session.execute(text("SELECT count(*) FROM users")).scalar_one() == 0


@pytest.mark.parametrize(
    ("sent", "stored"), [("bangalore", "Bengaluru"), ("BOMBAY", "Mumbai"), (" chennai ", "Chennai")]
)
def test_city_spellings_and_centre(user, session, sent, stored):
    response = user(city=sent)
    assert response.json()["profile"]["city"] == stored
    assert position(response) == centre(session, stored)


def test_patch_changes_only_what_was_sent(user):
    before = user(diet="veg", allergens=["egg"], budget=400, address="1 Main Road").json()[
        "profile"
    ]
    after = user(budget=700).json()["profile"]
    assert after == before | {"budget": 700}
    assert user().json()["profile"] == after
    assert user(allergens=[]).json()["profile"]["allergens"] == []


def test_position_follows_the_city_unless_sent(user, session):
    mine = (18.51, 73.81)
    assert position(user()) == centre(session, "Pune")
    assert position(user(lat=mine[0], lng=mine[1])) == mine
    assert position(user(diet="veg")) == mine
    assert position(user(city="Pune")) == mine  # same city, so the position still fits
    assert position(user(city="Delhi")) == centre(session, "Delhi")
    assert position(user(city="Mumbai", lat=19.1, lng=72.9)) == (19.1, 72.9)
    assert position(user(lat=None, lng=None)) == centre(session, "Mumbai")
    assert position(user(city=None)) == (None, None)
