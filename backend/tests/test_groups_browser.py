"""A group order in real browsers: the host on a laptop, the friends on their phones.

SCREENSHOTS=folder also saves pictures there.
"""

import json

import pytest
from playwright.sync_api import expect
from sqlmodel import func, select, update

from app.models import Dish, GroupCart, Order, User, utcnow
from tests.test_browser import HTML, LAPTOP, PHONE, browser, open_site  # noqa: F401

ADDRESS = "77 Hidden Lane"


class Party:
    def __init__(self, make_site, session):
        self.open_site = make_site
        self.session = session
        self.host = make_site(LAPTOP)
        self.host.start_as_guest(path="/group")
        page = self.host.page
        expect(page.get_by_role("heading", name="Order as a group")).to_be_visible()
        session.exec(update(User).values(address=ADDRESS))
        session.commit()
        page.get_by_label("Your name").fill("Asha")
        page.locator("input[value=R001]").check()
        self.host.shot("host-create")
        self.host.button("Create the group").click()
        self.link = page.get_by_label("Link to share").input_value()

    def friend(self, name="Rahul", diet="Everything", allergies="None", size=PHONE):
        site = self.open_site(size)
        site.seen = []
        site.page.on("response", lambda response: self._keep(site, response))
        site.page.goto(self.link)
        site.page.get_by_label("Your name").fill(name)
        site.page.get_by_role("radio", name=diet, exact=True).click()
        site.page.get_by_role("button", name=allergies, exact=True).click()
        site.shot(f"friend-1-join-{allergies.lower()}")
        site.button("Join the order").click()
        expect(site.page.locator("main[data-group=open]")).to_be_visible()
        return site

    @staticmethod
    def _keep(site, response):
        if "/api/groups" in response.url and "/events" not in response.url:
            site.seen.append(response)


@pytest.fixture
def party(open_site, session):  # noqa: F811
    return Party(open_site, session)


def total(site, amount):
    expect(site.page.locator(f"main[data-total='{amount}']")).to_be_visible()


def cart(site):
    site.page.get_by_role("button", name="Shared cart").click()


def add(site, dish="D0001"):
    site.page.locator(f"[aria-label=Menu] [data-dish={dish}]").get_by_text("Add").click()


def test_from_the_link_to_the_delivery(party, session):
    host, rahul = party.host, party.friend(allergies="Peanut")
    menu = rahul.page.get_by_role("region", name="Menu")
    expect(menu.locator("[data-dish=D0010]")).to_contain_text("Not for you. Contains peanut")
    expect(menu.locator("[data-dish=D0010] button")).to_have_count(0)
    add(rahul)
    rahul.button("One more Mysore Masala Dosa").first.click()
    total(rahul, 686)
    total(host, 686)  # without a reload
    rahul.shot("friend-2-menu")
    menu.locator("[data-dish=D0010]").scroll_into_view_if_needed()
    rahul.shot("friend-2-menu-blocked")
    add(host, "D0010")
    cart(rahul)
    expect(rahul.page.locator("[data-person=Asha]")).to_contain_text("Lemon Rice")
    rahul.button("Add note for Mysore Masala Dosa").click()
    rahul.page.get_by_label("Note for Mysore Masala Dosa").fill("Less spicy please")
    rahul.button("Save").click()
    expect(host.page.locator("[data-person=Rahul]")).to_contain_text("Less spicy please")
    rahul.shot("friend-3-shared-cart")
    host.shot("host-group")
    rahul.fits()
    assert rahul.button("Lock the cart").count() == 0
    # Nobody else's food can be touched from here.
    assert rahul.page.locator("[data-person=Asha] button").count() == 0

    host.button("Lock the cart").click()
    expect(host.page.locator("[data-share=Rahul]")).to_contain_text("₹686")
    expect(host.page.locator("[data-bill]")).to_contain_text(ADDRESS)
    host.shot("host-bill")
    expect(rahul.page.get_by_text("Asha locked the cart")).to_be_visible()
    rahul.shot("friend-4-locked")
    assert rahul.page.get_by_role("button").count() == 0

    host.button("Yes, place the order").click()
    expect(rahul.page.locator("[data-order=PLACED]")).to_be_visible()
    expect(host.page.locator("[data-order=PLACED]")).to_contain_text(ADDRESS)
    rahul.shot("friend-5-tracking")
    rahul.fits()
    host.page.reload()
    expect(host.page.locator("[data-order]")).to_be_visible()

    text = rahul.page.content() + "".join(json.dumps(r.json()) for r in rahul.seen if r.ok)
    for secret in (ADDRESS, "guest-", 'order_id": "', "cnf_"):
        assert secret not in text
    assert not host.errors and not rahul.errors


def test_the_join_form_wants_an_answer_about_allergies(party):
    site = party.open_site(PHONE)
    site.page.goto(party.link)
    expect(site.page.get_by_role("heading", name="Join Asha’s order")).to_be_visible()
    site.shot("friend-0-open")
    site.page.get_by_label("Your name").fill("Rahul")
    site.page.get_by_role("radio", name="Veg", exact=True).click()
    site.button("Join the order").click()
    expect(site.page.get_by_role("alert")).to_contain_text("If you have none, choose None")
    none = site.page.get_by_role("button", name="None", exact=True)
    peanut = site.page.get_by_role("button", name="Peanut", exact=True)
    peanut.click()
    none.click()
    expect(peanut).to_have_attribute("aria-pressed", "false")
    peanut.click()
    expect(none).to_have_attribute("aria-pressed", "false")
    site.fits()


def test_a_large_order_asks_twice_and_unlocking_starts_again(party, session):
    host, rahul = party.host, party.friend()
    session.exec(update(Dish).where(Dish.id == "D0001").values(price=1500))
    session.commit()
    add(host)
    add(rahul)
    total(host, 3000)
    host.button("Lock the cart").click()
    host.button("Yes, place the order").click()
    expect(host.page.locator("[data-bill=second]")).to_contain_text("₹3,000")
    assert session.exec(select(func.count()).select_from(Order)).one() == 0
    host.button("Unlock and change").click()
    expect(rahul.page.locator("main[data-group=open]")).to_be_visible()
    host.button("Lock the cart").click()
    host.button("Yes, place the order").click()
    host.button("Yes, I’m sure").click()
    expect(host.page.locator("[data-order=PLACED]")).to_be_visible()
    session.rollback()
    assert session.exec(select(Order)).one().total == 3000


def test_names_and_notes_are_only_text(party):
    host, rahul = party.host, party.friend(HTML)
    add(rahul)
    cart(rahul)
    rahul.button("Add note for").click()
    rahul.page.get_by_label("Note for Mysore Masala Dosa").fill(HTML)
    rahul.button("Save").click()
    expect(host.page.get_by_text(f"Note: {HTML}")).to_be_visible()
    expect(host.page.get_by_role("heading", name=HTML)).to_be_visible()
    for site in (host, rahul):
        assert site.page.evaluate("window.hacked === undefined")
        assert site.page.locator("img[src=x]").count() == 0
        site.fits()


def test_a_dish_that_is_no_longer_allowed_stops_the_order(party, session):
    host, rahul = party.host, party.friend(allergies="Shellfish")
    add(rahul)
    total(host, 343)
    host.button("Lock the cart").click()
    expect(host.page.locator("[data-bill]")).to_be_visible()
    session.exec(update(Dish).where(Dish.id == "D0001").values(allergens=["shellfish"]))
    session.commit()
    host.button("Yes, place the order").click()
    expect(host.page.get_by_role("alert")).to_have_text("Mysore Masala Dosa is blocked for Rahul.")
    assert "hellfish" not in host.page.locator("main").inner_text()
    host.button("Unlock and change").click()
    host.button("Remove Mysore Masala Dosa from Rahul").click()
    total(rahul, 0)
    assert session.exec(select(func.count()).select_from(Order)).one() == 0


def test_removed_left_and_an_ended_link(party, session):
    host, rahul = party.host, party.friend()
    priya = party.friend("Priya")
    host.button("Remove Rahul from the group").click()
    expect(rahul.page.get_by_text("You are not in this group order now")).to_be_visible()
    cart(priya)
    priya.button("Leave the group").click()
    priya.button("Yes, leave").click()
    expect(priya.page.get_by_text("You are not in this group order now")).to_be_visible()
    expect(host.page.get_by_text("1 person.")).to_be_visible()
    session.exec(update(GroupCart).values(expires_at=utcnow()))
    session.commit()
    rahul.page.reload()
    expect(rahul.page.get_by_role("alert")).to_contain_text("This link does not work any more")
    rahul.shot("friend-6-old-link")
    expect(host.page.get_by_text("Time is up")).to_be_visible()


def test_a_reload_comes_back_to_the_group(party):
    rahul = party.friend()
    add(rahul)
    total(rahul, 343)
    rahul.page.reload()
    total(rahul, 343)
    party.host.page.goto("/chat")
    party.host.page.goto("/group")
    total(party.host, 343)
    assert party.host.page.get_by_label("Link to share").input_value() == party.link
