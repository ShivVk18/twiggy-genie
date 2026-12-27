"""The website in a real browser, with a real server and database, and a scripted model.

SCREENSHOTS=folder also saves pictures there.
"""

import os
import re
from pathlib import Path

import anyio
import pytest
from playwright.sync_api import Error, Page, expect, sync_playwright
from sqlmodel import func, select, update

from app.agent.llm import ModelBusy
from app.api import chat as chat_api
from app.api.deps import COOKIE
from app.config import get_settings
from app.main import app
from app.models import ApiToken, Dish, Order, Restaurant, utcnow
from tests.helpers import ids_in
from tests.test_chat import PLACE, FakeModel, add
from tests.test_guardrails import dish_with

PHONE = {"width": 360, "height": 740}
LAPTOP = {"width": 1280, "height": 800}
HTML = "<img src=x onerror=window.hacked=1>"


@pytest.fixture(scope="module")
def browser(built):
    # Software WebGL, so that the mascot is drawn on a computer without a screen too.
    args = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"]
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(channel="chrome", args=args)
        except Error:  # no Chrome here: uv run playwright install chromium
            browser = playwright.chromium.launch(args=args)
        yield browser
        browser.close()


class Site:
    """One visitor with one tab."""

    def __init__(self, browser, url, size, **options):
        self.url = url.removesuffix("/mcp")
        self.context = browser.new_context(viewport=size, base_url=self.url, **options)
        self.page: Page = self.context.new_page()
        self.page.set_default_timeout(10_000)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.on("console", self._console)

    def _console(self, message):
        if "Content Security Policy" in message.text:
            self.errors.append(message.text)

    def model(self, *script):
        model = FakeModel(*script)
        app.dependency_overrides[chat_api.get_model] = lambda: model
        return model

    def start_as_guest(self, diet="Everything", allergies=(), path="/chat"):
        self.page.goto(path)
        self.page.get_by_role("radio", name=diet, exact=True).click()
        for name in allergies:
            self.page.get_by_role("button", name=name, exact=True).click()
        self.page.get_by_role("button", name="Start as a guest").click()

    def say(self, text, *script):
        if script:
            self.model(*script)
        box = self.page.get_by_label("Message to Genie")
        box.fill(text)
        box.press("Enter")

    def ready(self):
        expect(self.page.get_by_role("button", name="Send")).to_be_visible()

    def button(self, name):
        return self.page.get_by_role("button", name=name)

    @property
    def replies(self):
        return self.page.locator("[data-reply]")

    @property
    def bill(self):
        return self.page.locator("[data-bill]").last

    def shot(self, name):
        if folder := os.environ.get("SCREENSHOTS"):
            Path(folder).mkdir(parents=True, exist_ok=True)
            self.page.wait_for_timeout(400)
            size = "phone" if self.page.viewport_size["width"] < 700 else "laptop"
            self.page.screenshot(path=f"{folder}/{size}-{name}.png")

    def fits(self):
        wide = self.page.evaluate(
            "[document.documentElement.scrollWidth, document.documentElement.clientWidth]"
        )
        assert wide[0] <= wide[1], f"{self.page.url} scrolls sideways: {wide}"


@pytest.fixture
def open_site(browser, url, client, monkeypatch):
    # The page is on http://localhost, so its Origin has to count as ours.
    monkeypatch.setattr(get_settings(), "public_host", "localhost")
    monkeypatch.setattr(get_settings(), "guests_per_hour", 100)
    sites = []

    def make(size=LAPTOP, **options):
        sites.append(Site(browser, url, size, **options))
        return sites[-1]

    yield make
    for site in sites:
        site.context.close()
    app.dependency_overrides.clear()
    assert [error for site in sites for error in site.errors] == []


@pytest.fixture
def site(open_site):
    return open_site()


def order_count(session):
    session.rollback()
    return session.exec(select(func.count()).select_from(Order)).one()


ASK = "Something with dosa under 400"
FIRST = (
    [("search_restaurants", {"query": "dosa", "max_price": 400})],
    add(),
    "I found a dosa for ₹343. Shall I place the order?",
)
TWO = (
    [("update_cart_item", {"dish_id": "D0001", "quantity": 2})],
    "Two now, ₹686 in total. Shall I place it?",
)
SIX = (add(quantity=6), "That is ₹2,058. Shall I place it?")


# --- the main story ---


@pytest.mark.parametrize("size", [PHONE, LAPTOP], ids=["phone", "laptop"])
def test_guest_ask_change_yes_and_track(open_site, session, monkeypatch, size):
    monkeypatch.setattr(get_settings(), "sim_step_seconds", 1.5)
    site = open_site(size)
    page = site.page
    page.goto("/chat")
    expect(page.get_by_role("heading", name="Tell Genie who’s eating")).to_be_visible()
    site.fits()
    site.shot("0-start")
    site.start_as_guest(allergies=["Peanut"])
    expect(page.get_by_role("heading", name="Hello. What are you craving?")).to_be_visible()
    assert page.locator("main ul button").count() == 4
    site.fits()
    site.shot("1-empty")
    cookie = next(c for c in site.context.cookies() if c["name"] == COOKIE)
    assert cookie["httpOnly"] and cookie["secure"] and cookie["sameSite"] == "Lax"
    assert page.evaluate("document.cookie") == ""
    assert "twg_" not in page.evaluate("JSON.stringify([{...localStorage}, {...sessionStorage}])")

    site.say(ASK, *FIRST)
    search = page.locator("[data-tool=search_restaurants]")
    expect(search).to_have_attribute("data-state", "done")
    expect(search).to_contain_text(re.compile(r"Searched: dosa, up to ₹400\. \d+ dishes found\."))
    expect(search).to_contain_text(re.compile(r"\d\.\ds"))
    expect(site.replies.last).to_contain_text("Shall I place the order?")
    expect(site.bill).to_contain_text("₹343")
    expect(site.bill).to_contain_text("Bengaluru city centre")
    site.ready()
    site.shot("3-preview")
    search.get_by_role("button").click()
    expect(search).to_contain_text('"max_price": 400')
    expect(search).to_contain_text("total_dishes")
    search.scroll_into_view_if_needed()
    site.fits()
    site.shot("2-trace")
    search.get_by_role("button").click()

    site.say("make it two", *TWO)
    expect(page.locator("[data-bill]")).to_have_count(2)
    expect(page.locator("[data-bill]").first).to_contain_text("Cart changed")
    expect(site.bill).to_contain_text("₹686")
    if size == PHONE:
        site.button("Open cart: 2 items, ₹686").click()
        expect(page.get_by_role("dialog", name="Your cart")).to_contain_text("₹686")
        site.shot("4-cart")
        page.keyboard.press("Escape")
    else:
        expect(page.get_by_role("complementary", name="Your cart")).to_contain_text("₹686")
    assert order_count(session) == 0
    expect(page.get_by_text("Order placed", exact=True)).to_have_count(0)

    site.say("yes", PLACE, "Your order is on its way.")
    expect(page.get_by_text("Order placed", exact=True)).to_be_visible()
    order = page.locator("[data-order]")
    expect(order).to_have_attribute("data-order", "PREPARING", timeout=15_000)
    expect(site.button("Cancel order")).to_have_count(0)
    page.evaluate("document.querySelector('[data-order]').scrollIntoView({block: 'end'})")
    site.fits()
    site.shot("5-tracking")
    expect(order).to_have_attribute("data-order", "DELIVERED", timeout=15_000)
    assert order.locator("time").count() == 5
    assert order_count(session) == 1
    if size == PHONE:
        expect(site.button("Open cart: empty")).to_be_visible()
    else:
        cart = page.get_by_role("complementary", name="Your cart")
        expect(cart).to_contain_text("Nothing here yet")

    page.goto("/orders")
    expect(page.locator("main li").first).to_contain_text("Delivered")
    site.fits()
    site.shot("6-orders")
    page.goto("/profile")
    expect(page.get_by_role("button", name="Peanut")).to_have_attribute("aria-pressed", "true")
    site.fits()
    site.shot("7-profile")


def test_above_2000_needs_two_yes(site, session):
    site.start_as_guest()
    site.say("six dosas", *SIX)
    expect(site.bill).to_contain_text("₹2,058")
    expect(site.bill).to_contain_text("ask you twice")
    site.model(PLACE, "This is a large order. Are you sure?")
    site.button("Yes, place the order").click()
    second = site.page.locator("[data-bill=second]")
    expect(second).to_contain_text("₹2,058")
    assert order_count(session) == 0
    expect(site.page.get_by_text("Order placed", exact=True)).to_have_count(0)
    site.ready()
    site.shot("8-second-yes")
    # The second card is still there after a reload, and still works.
    site.page.reload()
    site.model(PLACE, "It is on its way.")
    site.button("Yes, I’m sure").click()
    expect(site.page.get_by_text("Order placed", exact=True)).to_be_visible()
    expect(site.page.locator("[data-genie=heart]")).to_have_count(1)
    assert order_count(session) == 1


def test_a_double_click_on_yes_makes_one_order(site, session):
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    sent = []
    site.page.on("request", lambda r: r.method == "POST" and sent.append(r.url))
    site.model(PLACE, "It is on its way.")
    site.button("Yes, place the order").dblclick()
    expect(site.page.get_by_text("Order placed", exact=True)).to_be_visible()
    site.ready()
    assert len([url for url in sent if url.endswith("/api/chat")]) == 1
    assert order_count(session) == 1


# --- the cart ---


def test_the_cart_buttons_and_the_old_bill(site, session):
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    cart = site.page.get_by_role("complementary", name="Your cart")
    more = cart.get_by_role("button", name=re.compile("^One more"))
    for _ in range(3):  # quick clicks, all of which count
        more.click()
    expect(cart).to_contain_text("₹1,372")
    expect(site.bill).to_contain_text("Cart changed")
    expect(site.button("Yes, place the order")).to_be_disabled()
    site.shot("9-changed")
    site.page.reload()
    expect(cart).to_contain_text("₹1,372")
    expect(site.bill).to_contain_text("Cart changed")
    # The new bill is for the new cart.
    site.model([("preview_order", {})], "₹1,372. Shall I?")
    site.button("Show the new bill").click()
    expect(site.bill).to_contain_text("₹1,372")
    expect(site.button("Yes, place the order").last).to_be_enabled()
    cart.get_by_role("button", name=re.compile("^Remove")).click()
    expect(cart).to_contain_text("Nothing here yet")
    assert order_count(session) == 0


def test_a_closed_restaurant_is_explained(site, session):
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    session.exec(update(Restaurant).values(is_open=False))
    session.commit()
    cart = site.page.get_by_role("complementary", name="Your cart")
    cart.get_by_role("button", name=re.compile("^One more")).click()
    expect(cart.get_by_role("alert")).to_contain_text("is closed")
    expect(cart).to_contain_text("₹343")


# --- text is only text ---


def test_html_in_a_dish_or_a_reply_is_shown_as_text(site, session):
    session.exec(update(Dish).where(Dish.id == "D0001").values(name=HTML))
    session.commit()
    site.start_as_guest()
    site.say(f"hello {HTML}", add(), f"**Here** it is: {HTML}\n- one\n- <b>two</b>")
    expect(site.replies.last).to_contain_text(HTML)
    expect(site.replies.last.locator("strong")).to_have_text("Here")
    expect(site.replies.last.locator("li").last).to_have_text("<b>two</b>")
    expect(site.bill).to_contain_text(HTML)
    expect(site.page.get_by_role("complementary", name="Your cart")).to_contain_text(HTML)
    site.page.locator("[data-tool=add_to_cart] button").click()
    assert site.page.locator("main img, aside img").count() == 0
    assert site.page.evaluate("window.hacked") is None


def test_a_blocked_dish_is_skipped_calmly(site, session):
    dish = dish_with(session, "peanut")
    site.start_as_guest(allergies=["Peanut"])
    site.say("that one", add(dish.id), "That has peanut, so I left it out.")
    line = site.page.locator("[data-tool=add_to_cart]")
    expect(line).to_have_attribute("data-state", "blocked")
    expect(line).to_contain_text("Skipped: contains peanut.")


# --- when things go wrong ---


def test_a_reload_in_the_middle_keeps_the_chat_and_the_cart(site, session):
    site.start_as_guest()

    async def slowly():
        await anyio.sleep(30)

    site.say(ASK, *FIRST[:2], slowly)
    expect(site.bill).to_contain_text("₹343")
    site.page.get_by_label("Message to Genie").fill("half a thought")
    site.page.reload()
    expect(site.page.get_by_text(ASK)).to_be_visible()
    expect(site.page.locator("[data-tool]")).to_have_count(3)
    expect(site.bill).to_contain_text("₹343")
    expect(site.page.get_by_role("complementary", name="Your cart")).to_contain_text("₹343")
    expect(site.page.get_by_label("Message to Genie")).to_have_value("half a thought")
    # And it goes on from there.
    site.model(PLACE, "It is on its way.")
    site.button("Yes, place the order").click()
    expect(site.page.get_by_text("Order placed", exact=True)).to_be_visible()
    site.page.reload()
    expect(site.page.locator("[data-order]")).to_be_visible()
    assert order_count(session) == 1


def test_stop(site, session):
    site.start_as_guest()

    async def slowly():
        await anyio.sleep(30)

    site.say("hello", slowly)
    expect(site.page.get_by_text("Genie is thinking")).to_be_visible()
    site.button("Stop").click()
    expect(site.page.get_by_text("Stopped.", exact=True).first).to_be_visible()
    site.model("Hi there.")
    site.button("Try again").click()
    expect(site.replies.last).to_have_text("Hi there.")


def test_typed_text_is_never_lost(site, session):
    site.start_as_guest()
    box = site.page.get_by_label("Message to Genie")
    expect(box).to_be_visible()
    site.context.set_offline(True)
    site.say("dosa please")
    expect(site.page.get_by_role("alert")).to_contain_text("Check your internet")
    expect(box).to_have_value("dosa please")
    site.context.set_offline(False)

    session.exec(update(ApiToken).values(expires_at=utcnow()))
    session.commit()
    box.press("Enter")
    expect(site.page.get_by_role("alert")).to_contain_text("Your session ended")
    site.page.get_by_role("radio", name="Veg", exact=True).click()
    site.button("Start as a guest").click()
    expect(box).to_have_value("dosa please")
    site.model(ModelBusy())
    box.press("Enter")
    expect(site.page.get_by_role("alert")).to_contain_text("reached the limit")
    site.model("Here you go.")
    site.button("Try again").click()
    expect(site.replies.last).to_have_text("Here you go.")


def test_tracking_comes_back_after_a_lost_connection(site, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "sim_step_seconds", 2)
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    lost = []

    def drop_twice(route):
        lost.append(1)
        route.abort() if len(lost) < 3 else route.continue_()

    site.page.route("**/api/orders/*/events", drop_twice)
    site.model(PLACE, "It is on its way.")
    site.button("Yes, place the order").click()
    expect(site.page.get_by_text("Connection lost. Reconnecting…")).to_be_visible()
    expect(site.page.locator("[data-order=DELIVERED]")).to_be_visible(timeout=25_000)
    assert site.page.locator("[data-order] time").count() == 5


def test_cancel_an_order(site, session):
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    site.model(PLACE, "It is on its way.")
    site.button("Yes, place the order").click()
    site.button("Cancel order").click()
    site.button("Yes, cancel it").click()
    expect(site.page.locator("[data-order=CANCELLED]")).to_contain_text("Cancelled")
    expect(site.page.locator("[data-genie=sad]")).to_have_count(1)
    expect(site.button("Cancel order")).to_have_count(0)


# --- reading and moving around ---


def test_the_page_follows_only_someone_at_the_bottom(site):
    site.start_as_guest()
    site.say("tell me a lot", "\n".join(f"- line {n}" for n in range(80)))
    expect(site.replies.last).to_contain_text("line 79")
    top = "document.querySelector('[aria-label=Messages]').scrollTop"
    assert site.page.evaluate(top) > 500

    async def slowly():
        await anyio.sleep(1.5)
        return "The newest words."

    site.say("more", slowly)
    site.page.evaluate(f"{top} = 100")
    expect(site.replies.last).to_have_text("The newest words.")
    assert site.page.evaluate(top) == 100
    site.button("Go to the newest message").click()
    expect(site.replies.last).to_be_in_viewport()


def test_a_reply_is_announced_once_and_not_while_it_streams(site):
    site.start_as_guest()
    expect(site.page.get_by_label("Message to Genie")).to_be_visible()
    site.page.evaluate(
        """() => { window.heard = []
        const el = document.querySelector('[aria-live=polite]')
        new MutationObserver(() => el.textContent && window.heard.push(el.textContent))
          .observe(el, {childList: true, characterData: true, subtree: true}) }"""
    )

    async def two_calls():
        return add()

    site.say("dosa", two_calls, "One dosa. It is ₹343. Shall I place it?")
    site.ready()
    assert site.page.evaluate("window.heard") == [
        "Bill ready: ₹343. Genie: One dosa. It is ₹343. Shall I place it?"
    ]
    assert (
        site.page.locator("[data-reply]").last.locator("xpath=ancestor::*[@aria-live]").count() == 0
    )


def test_the_keyboard_is_enough(site, session):
    page = site.page
    page.goto("/chat")
    page.get_by_role("tab", name="As a guest").focus()
    page.keyboard.press("Tab")
    page.keyboard.press("ArrowRight")
    expect(page.get_by_role("radio", name="Jain", exact=True)).to_be_focused()
    page.keyboard.press("Space")
    expect(page.get_by_role("radio", name="Jain", exact=True)).to_be_checked()
    page.get_by_label("City").focus()
    page.keyboard.press("Tab")
    outline = "getComputedStyle(document.activeElement).outlineStyle"
    assert page.evaluate(outline) == "solid"
    page.keyboard.press("Enter")
    box = page.get_by_label("Message to Genie")
    expect(box).to_be_visible()
    site.model("Hi.")
    box.focus()
    page.keyboard.type("hello")
    page.keyboard.press("Enter")
    expect(site.replies.last).to_have_text("Hi.")
    expect(box).to_be_focused()


def test_a_message_sent_while_the_chat_is_still_opening_is_kept(site, session):
    """As when the database has to wake up. Loading the saved chat must not wipe the new message."""

    page = site.page
    waiting = []
    page.route("**/api/cart", waiting.append)
    site.model("Hi.")
    site.start_as_guest()
    expect(page.get_by_text("Opening your chat")).to_be_visible()
    page.get_by_label("Message to Genie").fill("hello")
    page.keyboard.press("Enter")
    page.wait_for_timeout(700)  # long enough for the answer, if it was asked for too early
    for route in waiting:
        route.continue_()
    page.route("**/api/cart", lambda route: route.continue_())  # the newest rule wins
    expect(site.replies.last).to_have_text("Hi.")
    page.wait_for_timeout(300)
    expect(page.get_by_role("article")).to_contain_text("You: hello")
    expect(site.replies).to_have_count(1)


def test_the_mascot_is_still_with_reduced_motion(open_site):
    site = open_site(reduced_motion="reduce")
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    site.model(PLACE, "It is on its way.")
    site.button("Yes, place the order").click()
    # Hearts beat, unless the visitor asked for less motion.
    canvas = site.page.locator("canvas[data-shown=heart]")
    expect(canvas).to_be_visible()
    first = canvas.screenshot()
    site.page.wait_for_timeout(300)
    assert canvas.screenshot() == first


# --- getting in ---


def test_text_from_the_landing_page_is_sent_after_the_guest_start(site, session):
    page = site.page
    site.model("Dosas coming up.")
    page.goto("/")
    page.get_by_label("What would you like to eat?").fill("a dosa, no onions")
    page.get_by_role("button", name="Ask Genie").click()
    page.wait_for_url("**/chat")
    page.get_by_role("radio", name="Veg", exact=True).click()
    site.button("Start as a guest").click()
    expect(site.replies.last).to_have_text("Dosas coming up.")
    expect(page.get_by_text("a dosa, no onions")).to_be_visible()
    # Once only.
    page.reload()
    expect(page.get_by_text("a dosa, no onions")).to_have_count(1)
    page.goto("/")
    page.get_by_role("link", name="Try it").click()
    page.wait_for_url("**/chat")


def test_sign_up_profile_log_out_log_in(site, session):
    page = site.page
    page.goto("/login")
    page.get_by_role("tab", name="Sign up").click()
    page.get_by_label("Name").fill("Asha")
    page.get_by_label("Email").fill("asha@example.com")
    page.get_by_label("Password").fill("long enough")
    site.button("Create account").click()
    page.get_by_role("radio", name="Veg", exact=True).click()
    site.button("Dairy").click()
    page.get_by_label("City").select_option("Pune")
    page.get_by_label("Delivery address").fill("12 MG Road")
    page.get_by_label("Usual budget").fill("300")
    site.button("Save and start").click()
    expect(page.get_by_role("heading", name="Hello Asha. What are you craving?")).to_be_visible()

    page.goto("/profile")
    page.get_by_label("City").select_option("Mumbai")
    site.button("Save changes").click()
    expect(page.get_by_text("Saved.")).to_be_visible()
    page.get_by_role("button", name="Log out").click()
    page.wait_for_url("**/login")
    page.get_by_label("Email").fill("asha@example.com")
    page.get_by_label("Password").fill("wrong one")
    page.get_by_role("tabpanel").get_by_role("button", name="Log in").click()
    expect(page.get_by_role("alert")).to_contain_text("The email or password is incorrect.")
    page.get_by_label("Password").fill("long enough")
    page.get_by_role("tabpanel").get_by_role("button", name="Log in").click()
    expect(page.get_by_role("heading", name="Hello Asha. What are you craving?")).to_be_visible()
    page.goto("/profile")
    expect(page.get_by_label("City")).to_have_value("Mumbai")
    expect(page.get_by_label("Delivery address")).to_have_value("12 MG Road")


def test_another_visitor_does_not_see_the_chat(site, session):
    site.start_as_guest()
    site.say("my secret dinner", "Noted.")
    expect(site.replies.last).to_have_text("Noted.")
    site.context.clear_cookies()
    site.start_as_guest()
    expect(site.page.get_by_role("heading", name="Hello. What are you craving?")).to_be_visible()
    expect(site.page.get_by_text("my secret dinner")).to_have_count(0)


def test_over_budget_is_a_note_and_not_a_block(site, session):
    assert ids_in(session, Dish, id="D0001")
    site.start_as_guest()
    expect(site.page.get_by_label("Message to Genie")).to_be_visible()
    site.page.goto("/profile")
    site.page.get_by_label("Usual budget").fill("300")
    site.button("Save changes").click()
    expect(site.page.get_by_text("Saved.")).to_be_visible()
    site.page.goto("/chat")
    site.say(ASK, *FIRST)
    expect(site.bill).to_contain_text("₹43 over your usual budget. You can still order it.")
    expect(site.button("Yes, place the order")).to_be_enabled()
