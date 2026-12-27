"""Now or later on the bill, and the upcoming orders, in a real browser.

The browser is in New York on purpose: every time on the page must still be India's.
"""

from datetime import UTC, datetime, timedelta

import pytest
from playwright.sync_api import expect
from sqlmodel import select, update

from app.models import Dish, Order, OrderEvent
from app.services import orders
from app.services.geo import INDIA
from app.services.schedule import in_words
from tests.test_browser import (  # noqa: F401
    ASK,
    FIRST,
    LAPTOP,
    PHONE,
    PLACE,
    browser,
    open_site,
    order_count,
)

FIELD = "Delivery time in India (IST)"


def tomorrow(hour):
    day = datetime.now(INDIA) + timedelta(days=1)
    return day.replace(hour=hour, minute=0, second=0, microsecond=0)


def choose(site, moment):
    site.page.get_by_role("radio", name="Schedule").last.click()
    site.page.get_by_label(FIELD).last.fill(f"{moment:%Y-%m-%dT%H:%M}")
    site.button("Show the bill for this time").last.click()


def schedule(site):
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    choose(site, tomorrow(20))
    expect(site.bill).to_contain_text(in_words(tomorrow(20)))
    site.ready()
    site.model(PLACE, "It is scheduled.")
    site.button("Yes, place the order").last.click()
    expect(site.page.get_by_text("Order scheduled", exact=True)).to_be_visible()


@pytest.mark.parametrize("size", [PHONE, LAPTOP], ids=["phone", "laptop"])
def test_schedule_see_and_cancel(open_site, session, size):  # noqa: F811
    site = open_site(size, timezone_id="America/New_York")
    page = site.page
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    expect(page.get_by_role("radio", name="Now")).to_be_checked()
    yes = site.button("Yes, place the order")
    page.get_by_role("radio", name="Schedule").click()
    expect(yes).to_be_disabled()  # it would still be a yes to "now"
    site.fits()
    site.shot("schedule-1-choose")
    page.get_by_role("radio", name="Now").click()
    expect(yes).to_be_enabled()

    choose(site, tomorrow(20))
    expect(page.locator("[data-bill]")).to_have_count(2)
    expect(page.locator("[data-bill]").first).to_contain_text("No longer open")
    expect(site.bill).to_contain_text(in_words(tomorrow(20)))
    assert order_count(session) == 0
    site.ready()
    site.fits()
    site.shot("schedule-2-bill")
    site.model(PLACE, "It is scheduled.")
    yes.last.click()
    expect(page.get_by_text("Order scheduled", exact=True)).to_be_visible()
    expect(page.locator("[data-order=SCHEDULED]")).to_contain_text(in_words(tomorrow(20)))
    site.ready()
    page.reload()
    expect(page.get_by_text("Order scheduled", exact=True)).to_be_visible()

    page.goto("/orders")
    expect(page.get_by_role("heading", name="Upcoming orders")).to_be_visible()
    card = page.locator("[data-order=SCHEDULED]")
    made = datetime.now(INDIA)  # shown in India's time as well, give or take the minute
    shown = {f"{(m := made - timedelta(minutes=n)).hour % 12 or 12}:{m:%M}" for n in range(3)}
    assert any(card.locator("time").inner_text().startswith(clock) for clock in shown)
    expect(card).to_contain_text(in_words(tomorrow(20)))
    site.fits()
    site.shot("schedule-3-upcoming")
    site.button("Cancel order").click()
    site.button("Yes, cancel it").click()
    expect(page.get_by_role("heading", name="Upcoming orders")).to_have_count(0)
    expect(page.get_by_text("Cancelled")).to_be_visible()
    session.rollback()
    assert session.exec(select(Order.status)).all() == ["CANCELLED"]


def test_a_refused_time_can_be_chosen_again(open_site, session):  # noqa: F811
    site = open_site()
    site.start_as_guest()
    site.say(ASK, *FIRST)
    site.ready()
    choose(site, tomorrow(5))
    expect(site.replies.last).to_contain_text("is closed at")
    site.ready()
    choose(site, tomorrow(20))
    expect(site.bill).to_contain_text(in_words(tomorrow(20)))
    assert order_count(session) == 0


def test_a_failed_and_a_late_order_are_explained(open_site, session):  # noqa: F811
    site = open_site()
    schedule(site)
    session.rollback()
    order = session.exec(select(Order)).one()
    due = datetime.now(UTC) - timedelta(hours=1)
    session.get(Dish, "D0001").is_available = False
    times = {"release_at": due, "deliver_at": due + timedelta(minutes=30)}
    session.exec(update(Order).values(**times))
    session.commit()
    orders.release_due_orders(session, datetime.now(UTC))
    site.page.goto("/orders")
    alert = site.page.get_by_role("alert")
    expect(alert).to_contain_text("was not placed")
    expect(alert).to_contain_text("is not available any more")
    site.shot("schedule-4-failed")

    values = {"status": "PLACED", "released_at": datetime.now(UTC), "status_reason": None}
    session.exec(update(Order).values(next_step_at=None, **values))
    session.add(OrderEvent(order_id=order.id, status="PLACED"))  # what the page follows
    session.commit()
    session.expire_all()
    site.page.reload()
    late = in_words(session.get(Order, order.id).released_at + timedelta(minutes=order.eta_minutes))
    expect(site.page.locator("[data-late]")).to_contain_text(late)
