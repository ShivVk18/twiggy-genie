"""The website may be on another host than the API, such as Vercel."""

import pytest
from pydantic import AnyHttpUrl

from app.config import Settings, get_settings

GUEST = {"diet": "veg", "allergens": [], "city": "Bengaluru"}


@pytest.mark.parametrize(
    ("origin", "status"),
    [
        ("https://genie.vercel.app", 201),
        ("https://api.example.com", 201),
        ("http://genie.vercel.app", 403),
        ("https://other.vercel.app", 403),
        ("https://genie.vercel.app.evil.com", 403),
        ("null", 403),
        ("", 403),
    ],
)
def test_only_our_two_addresses_may_sign_in(client, monkeypatch, origin, status):
    settings = get_settings()
    monkeypatch.setattr(settings, "public_host", "api.example.com")
    monkeypatch.setattr(settings, "public_url", AnyHttpUrl("https://api.example.com"))
    monkeypatch.setattr(settings, "website_url", AnyHttpUrl("https://genie.vercel.app"))
    answer = client.post("/api/web/guest", json=GUEST, headers={"Origin": origin})
    assert answer.status_code == status, answer.text


def test_an_empty_website_url_means_none():
    assert Settings(database_url="postgresql://x/x", website_url="").website_url is None
