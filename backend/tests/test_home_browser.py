"""The dashboard and the page that connects an assistant, in a real browser."""

import httpx2
import pytest
from playwright.sync_api import expect
from sqlmodel import select

from app.models import CartItem, Order
from tests.test_browser import LAPTOP, PHONE, browser, open_site  # noqa: F401
from tests.test_chat import PLACE, add


@pytest.fixture(params=[PHONE, LAPTOP], ids=["phone", "laptop"])
def site(open_site, request):  # noqa: F811
    return open_site(request.param)


def test_the_dashboard_finds_food_and_fills_the_cart(site, session):
    page = site.page
    site.start_as_guest(diet="Veg", allergies=("Dairy",), path="/home")
    expect(page.get_by_role("heading", name="Hello. What are you craving?")).to_be_visible()
    cards = page.locator("main [data-dish]")
    expect(cards).to_have_count(6)
    you = page.get_by_role("complementary", name="You")
    expect(you).to_contain_text("Your orders will show up here.")
    page.get_by_role("group", name="Cuisine").get_by_role("button", name="South Indian").click()
    expect(cards.first).to_contain_text("South Indian")
    dish = cards.first.get_attribute("data-dish")
    cards.first.get_by_role("button").click()
    expect(you).to_contain_text("1 item, ₹")
    assert session.exec(select(CartItem.dish_id)).all() == [dish]
    site.fits()
    site.shot("home-new")

    # The question goes to the chat, and an order comes back to the dashboard.
    site.model(add(dish), "Shall I order it?")
    page.get_by_label("What would you like to eat?").fill("order it")
    page.get_by_role("button", name="Ask Genie").click()
    page.wait_for_url("**/chat")
    expect(site.bill).to_be_visible()
    site.shot("home-chat")
    site.say("yes", PLACE, "Done.")
    expect(page.get_by_text("Order placed", exact=True)).to_be_visible()
    order = session.exec(select(Order)).one()
    page.goto("/home")
    expect(you).to_contain_text(f"₹{order.total:,}")
    expect(you).to_contain_text("1 order")
    site.shot("home")
    assert not site.errors


def test_a_token_from_the_connect_page_works(site):
    page = site.page
    site.start_as_guest(path="/connect")
    setup = page.get_by_label("Setup for Claude Code")
    expect(setup).to_contain_text("YOUR_TOKEN")
    page.get_by_role("button", name="Make a token").click()
    expect(setup).to_contain_text("Bearer twg_")
    token = setup.inner_text().split("Bearer ")[1].split('"')[0]
    assert f"{site.url}/mcp" in setup.inner_text()
    for name in ("Codex", "Antigravity", "Cursor", "VS Code", "Gemini CLI", "Windsurf"):
        page.get_by_role("tab", name=name).click()
        expect(page.get_by_label(f"Setup for {name}")).to_contain_text(token)
    site.fits()
    site.shot("connect")

    def ask():
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        accept = "application/json, text/event-stream"
        headers = {"Authorization": f"Bearer {token}", "Accept": accept}
        return httpx2.post(f"{site.url}/mcp", json=body, headers=headers)

    assert ask().status_code == 200 and "place_order" in ask().text
    page.get_by_role("button", name="Delete the token").click()
    expect(page.get_by_role("heading", name="Your tokens")).to_have_count(0)
    assert ask().status_code == 401
    assert not site.errors


@pytest.mark.parametrize("path", ["/home", "/orders", "/profile", "/group", "/connect", "/chat"])
def test_every_page_has_the_navigation(site, path):
    site.start_as_guest(path=path)
    if site.page.viewport_size["width"] < 700:
        site.page.get_by_role("button", name="Menu").click()
        expect(site.page.get_by_role("menuitem")).to_have_count(7)
    else:
        links = site.page.get_by_role("navigation", name="Main").get_by_role("link")
        expect(links).to_have_count(6)
        expect(site.page.locator("nav [aria-current=page]")).to_have_attribute("href", path)
    site.fits()
    site.shot(f"nav{path.replace('/', '-')}")
