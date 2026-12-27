"""Scheduled orders, with a fake clock. It is Sunday, 27 December 2026, 5 pm in India."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError
from sqlmodel import Session, func, select, update

from app.config import Settings, get_settings
from app.db import engine
from app.main import app
from app.models import Confirmation, Dish, Order, OrderEvent, Restaurant, User
from app.services import orders
from app.services.errors import AppError
from app.services.geo import INDIA
from app.services.schedule import asks_for_later, in_words, read_time, says_which_half
from tests.clock import Clock
from tests.helpers import Shopper, fails, startable_app
from tests.test_orders import count, eventually, simulator_queries, statuses  # noqa: F401

NOW = datetime(2026, 12, 27, 17, 0, tzinfo=INDIA)
TOMORROW_8PM = "kal raat 8 baje"
SECRET = "a-secret-for-the-tests"


@pytest.fixture
def clock(monkeypatch):
    return Clock(monkeypatch, NOW)


@pytest.fixture
def me(clock, client, session):
    return Shopper(client, session)


def ask(who, deliver_at):
    return who.call("POST", "/orders/preview", json={"deliver_at": deliver_at})


def schedule(who, deliver_at=TOMORROW_8PM, dish="D0001", quantity=1):
    who.add(dish, quantity)
    bill = ask(who, deliver_at)
    assert bill.status_code == 200, bill.text
    placed = who.place(bill.json()["confirmation_id"])
    assert placed.status_code == 201, placed.text
    return placed.json()


def order_of(session, order) -> Order:
    session.rollback()
    return session.get(Order, order["id"], populate_existing=True)


def release(clock):
    with Session(engine) as own:
        return orders.release_due_orders(own, clock.now)


def seen(session, who, order):
    """The order as its user sees it. Not through the API, because a login lasts only 24 hours."""
    session.rollback()
    user = session.exec(select(User)).first() if who is None else who
    return orders.get_order(session, user, order["id"]).model_dump(mode="json")


# --- the flow ---


def test_schedule_release_and_track(me, session, clock):
    me.add("D0001", 2)
    bill = ask(me, TOMORROW_8PM).json()
    assert bill["deliver_at_ist"] == "Monday, 28 December 2026, 8:00 pm IST"
    assert bill["deliver_at"] == "2026-12-28T14:30:00Z"  # stored in UTC
    assert count(session, Order) == 0

    order = me.place(bill["confirmation_id"]).json()
    assert (order["status"], order["total"], statuses(order)) == ("SCHEDULED", 686, ["SCHEDULED"])
    assert me.cart()["items"] == []
    saved = order_of(session, order)
    assert saved.release_at == saved.deliver_at - timedelta(minutes=bill["eta_minutes"])
    assert saved.next_step_at is None

    user = me.user
    clock.to(saved.release_at - timedelta(seconds=1))
    assert release(clock).placed == 0
    assert orders.advance_due_orders(session, clock.now) == 0
    clock.to(saved.release_at)
    assert release(clock).placed == 1
    now = seen(session, user, order)
    assert now["status"] == "PLACED" and now["is_late"] is False
    assert now["expected_at_ist"] == "Monday, 28 December 2026, 8:00 pm IST"
    for _ in range(4):
        clock.forward(seconds=21)
        assert orders.advance_due_orders(session, clock.now) == 1
    assert statuses(seen(session, user, order)) == [
        *("SCHEDULED", "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
    ]


def test_without_a_time_nothing_changes(me):
    me.add("D0001")
    for body in ({}, {"deliver_at": None}, {"deliver_at": "now"}):
        bill = me.call("POST", "/orders/preview", json=body).json()
        assert bill["deliver_at"] is None and bill["deliver_at_ist"] is None
    order = me.place(me.preview().json()["confirmation_id"]).json()
    assert order["status"] == "PLACED" and order["deliver_at"] is None


def test_a_new_time_ends_the_old_confirmation(me, session):
    me.add("D0001")
    bills = [
        response.json()["confirmation_id"]
        for response in (ask(me, "kal 8 pm"), ask(me, "kal 9 pm"), me.preview())
    ]
    for old in bills[:2]:
        fails(me.place(old), "INVALID_CONFIRMATION")
    later = ask(me, "kal 9 pm").json()["confirmation_id"]
    fails(me.place(bills[2]), "INVALID_CONFIRMATION")  # from now to later counts too
    assert me.place(later).json()["deliver_at"] == "2026-12-28T15:30:00Z"
    assert count(session, Order) == 1


def test_the_time_is_part_of_what_was_agreed_to(me, session):
    me.add("D0001")
    confirmation = ask(me, "kal 8 pm").json()["confirmation_id"]
    session.exec(update(Confirmation).values(deliver_at=NOW + timedelta(days=2)))
    session.commit()
    fails(me.place(confirmation), "CART_CHANGED")


def test_above_2000_needs_the_second_yes_when_scheduling(me, session):
    me.add("D0001", 6)
    first = me.place(ask(me, TOMORROW_8PM).json()["confirmation_id"])
    assert first.status_code == 200 and first.json()["placed"] is False
    assert count(session, Order) == 0
    order = me.place(first.json()["confirmation_id"]).json()
    assert order["status"] == "SCHEDULED" and order["deliver_at"] == "2026-12-28T14:30:00Z"


# --- the time rules ---


def test_too_soon_too_far_and_past(me):
    me.add("D0001")
    fails(ask(me, "5:59 pm"), "SCHEDULE_TOO_SOON")
    assert ask(me, "6 pm").status_code == 200
    assert ask(me, "2027-01-03T17:00").status_code == 200
    fails(ask(me, "2027-01-03T17:01"), "SCHEDULE_TOO_FAR")
    for past in ("aaj 4 pm", "aaj subah 9 baje", "yesterday 8 pm", "2026-12-27T17:00"):
        assert "has already passed" in ask(me, past).json()["message"]
        fails(ask(me, past), "SCHEDULE_PAST")


def test_the_limits_are_settings(me, monkeypatch):
    monkeypatch.setattr(get_settings(), "schedule_min_minutes", 180)
    monkeypatch.setattr(get_settings(), "schedule_max_days", 1)
    me.add("D0001")
    fails(ask(me, "7 pm"), "SCHEDULE_TOO_SOON")
    fails(ask(me, "parso 1 pm"), "SCHEDULE_TOO_FAR")


def test_a_slow_restaurant_needs_more_than_the_minimum(me, session):
    session.get(Dish, "D0001").prep_minutes = 90
    session.commit()
    me.add("D0001")
    fails(ask(me, "6:15 pm"), "SCHEDULE_TOO_SOON")


def test_a_yes_that_comes_after_the_release_time_is_refused(me, session, clock):
    me.add("D0001")
    bill = ask(me, "6 pm").json()
    session.exec(update(Confirmation).values(expires_at=NOW + timedelta(hours=2)))
    session.commit()
    clock.forward(minutes=61 - bill["eta_minutes"])
    fails(me.place(bill["confirmation_id"]), "SCHEDULE_TOO_SOON")
    assert count(session, Order) == 0


def test_closed_at_that_time(me, session):
    """R001 is open from 10:00 to 23:00. It counts although ENFORCE_OPEN_HOURS is off."""
    assert get_settings().enforce_open_hours is False
    me.add("D0001")
    response = ask(me, "kal subah 9 baje")
    fails(response, "SCHEDULE_CLOSED")
    assert "open from 10:00 am to 11:00 pm" in response.json()["message"]
    assert ask(me, "2026-12-28T10:00").status_code == 200
    assert ask(me, "2026-12-28T22:59").status_code == 200
    fails(ask(me, "2026-12-28T23:00"), "SCHEDULE_CLOSED")
    session.get(Restaurant, "R001").is_open = False
    session.commit()
    fails(ask(me, "kal 8 pm"), "RESTAURANT_CLOSED")


def test_a_kitchen_that_closes_after_midnight(clock, client, session):
    late = session.exec(
        select(Restaurant).where(Restaurant.closes_at < Restaurant.opens_at, Restaurant.is_open)
    ).first()
    assert (late.opens_at.hour, late.closes_at.hour) == (18, 2)
    dish = session.exec(select(Dish.id).where(Dish.restaurant_id == late.id)).first()
    me = Shopper(client, session, city=late.city)
    assert me.add(dish).status_code == 200
    for at, open_then in [
        ("2026-12-28T17:59", False),
        ("2026-12-28T18:00", True),
        ("2026-12-28T23:59", True),
        ("2026-12-29T00:00", True),
        ("2026-12-29T01:59", True),
        ("2026-12-29T02:00", False),
    ]:
        response = ask(me, at)
        assert (response.status_code == 200) is open_then, at
    tonight = ask(me, "aaj raat 1 baje").json()
    assert tonight["deliver_at_ist"] == "Monday, 28 December 2026, 1:00 am IST"


@pytest.mark.parametrize(
    ("said", "expected"),
    [
        ("kal raat 8 baje", "2026-12-28T20:00"),
        ("Tomorrow, 8:30 p.m. please", "2026-12-28T20:30"),
        ("कल रात आठ बजे", "2026-12-28T20:00"),
        ("sadhe 8 baje raat kal", "2026-12-28T20:30"),
        ("parso dopahar 1 baje", "2026-12-29T13:00"),
        ("day after tomorrow 9am", "2026-12-29T09:00"),
        ("Sunday 8 pm", "2026-12-27T20:00"),  # today is Sunday
        ("Sunday 1 pm", "2027-01-03T13:00"),  # and 1 pm has passed
        ("next Sunday 8 pm", "2027-01-03T20:00"),
        ("Saturday lunch at 1", "2027-01-02T13:00"),
        ("28 December 2026 at 8:00 pm", "2026-12-28T20:00"),
        ("2 January 1 pm", "2027-01-02T13:00"),
        ("28/12 20:30", "2026-12-28T20:30"),
        ("tonight 1 am", "2026-12-28T01:00"),
        ("midnight", "2026-12-28T00:00"),
        ("in 2 hours", "2026-12-27T19:00"),
        ("2 ghante baad", "2026-12-27T19:00"),
        ("2026-12-28T14:30:00Z", "2026-12-28T20:00"),
    ],
)
def test_times_as_people_say_them(said, expected):
    assert read_time(said, NOW.astimezone(UTC)) == datetime.fromisoformat(expected).replace(
        tzinfo=INDIA
    )


@pytest.mark.parametrize(
    ("said", "question"),
    [
        ("8 baje", "8:00 in the morning or in the evening"),
        ("kal 8 baje", "or in the evening on Monday, 28 December 2026"),
        ("tomorrow at 8", "in the morning or in the evening"),
        ("8:00", "in the morning or in the evening"),
        ("good morning, kal 8 baje", "in the morning or in the evening"),
        ("12 baje", "at midnight or at noon"),
        ("kal raat 1 baje", "1:00 am on Monday, 28 December 2026 or on Tuesday, 29 December 2026"),
        ("kal", "the exact time for the delivery on Monday, 28 December 2026"),
        ("tomorrow evening", "the exact time"),
        ("7 to 8 pm", "one exact time"),
        ("Sunday ya Monday 8 pm", "one day"),
        ("every Sunday 8 pm", "not a repeating one"),
        ("31/2 8 pm", "does not exist"),
        ("0001-01-01T00:00", "does not exist"),
        ("25 pm", "not a time on the clock"),
        ("8 am at night", "do not fit together"),
        ("whenever", "the exact time"),
        ("", "the exact time"),
    ],
)
def test_two_meanings_are_never_guessed(said, question):
    with pytest.raises(AppError) as error:
        read_time(said, NOW.astimezone(UTC))
    assert error.value.code == "SCHEDULE_UNCLEAR" and question in error.value.message


def test_india_decides_which_day_it_is():
    """At 1 am in India it is still the day before in UTC."""
    now = datetime(2026, 12, 28, 1, 0, tzinfo=INDIA)
    assert in_words(read_time("kal 8 pm", now)).startswith("Tuesday, 29 December 2026")
    assert in_words(read_time("aaj 8 pm", now)).startswith("Monday, 28 December 2026")


@pytest.mark.parametrize("part", ["8 ", "do ya ", "kal ", "1 to ", "8.", "at ", "28 dec "])
def test_a_long_odd_time_is_read_quickly(part):
    started = time.perf_counter()
    try:
        read_time((part * 1000)[:1000], NOW)
    except AppError:
        pass
    assert time.perf_counter() - started < 0.5


def test_what_counts_as_asking_for_later():
    for text in ("dosa kal 8 baje", "dosa at 8 pm", "schedule it", "tomorrow please"):
        assert asks_for_later(text), text
    for text in ("dosa within 40 minutes", "2 dosa under 300", "kal wala order phir se"):
        assert not asks_for_later(text), text
    assert says_which_half("8 pm") and says_which_half("raat 8 baje") and says_which_half("20:30")
    assert not says_which_half("I am hungry, kal 8 baje")


# --- release ---


def test_five_workers_release_each_order_exactly_once(me, session, clock):
    made = [schedule(me)["id"] for _ in range(12)]
    clock.to("2026-12-28T20:00+05:30")
    together = threading.Barrier(5)

    def worker(_):
        with Session(engine) as own:
            together.wait()
            return orders.release_due_orders(own, clock.now).placed

    with ThreadPoolExecutor(5) as pool:
        released = list(pool.map(worker, range(5)))
    assert sum(released) == 12, released
    events = session.exec(
        select(OrderEvent.order_id, func.count())
        .where(OrderEvent.status == "PLACED")
        .group_by(OrderEvent.order_id)
    ).all()
    assert sorted(str(order_id) for order_id, _ in events) == sorted(made)
    assert {number for _, number in events} == {1}


def test_five_workers_and_one_order(me, session, clock):
    for _ in range(10):
        schedule(me)
        due = clock.now + timedelta(days=1, hours=4)
        together = threading.Barrier(5)

        def worker(_, due=due, together=together):
            with Session(engine) as own:
                together.wait()
                return orders.release_due_orders(own, due).placed

        with ThreadPoolExecutor(5) as pool:
            assert sorted(pool.map(worker, range(5))) == [0, 0, 0, 0, 1]
    assert count(session, OrderEvent) == 20


def failed(session, user, order, reason):
    now = seen(session, user, order)
    assert now["status"] == "SCHEDULE_FAILED" and statuses(now) == ["SCHEDULED", "SCHEDULE_FAILED"]
    assert reason in now["reason"], now["reason"]
    assert [item["dish_id"] for item in now["items"]] == ["D0001"]  # nothing was swapped
    return True


def test_a_dish_that_is_gone_at_release(me, session, clock):
    user, order = me.user, schedule(me)
    session.get(Dish, "D0001").is_available = False
    session.commit()
    clock.to("2026-12-28T20:00+05:30")
    result = release(clock)
    assert (result.placed, result.failed) == (0, 1)
    assert failed(session, user, order, "Mysore Masala Dosa is not available any more")
    # It is final: nothing tries it again, moves it on or cancels it.
    assert release(clock).failed == 0
    assert orders.advance_due_orders(session, clock.forward(days=1)) == 0
    # The user is told about it for a day.
    clock.to("2026-12-28T21:00+05:30")
    assert [o.status for o in orders.upcoming_orders(session, user)] == ["SCHEDULE_FAILED"]
    clock.forward(days=1)
    assert orders.upcoming_orders(session, user) == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"allergens": ["dairy"]}, "Contains dairy, which is in your allergies"),
        ({"diet": "jain"}, "Does not fit your jain diet"),
    ],
)
def test_an_allergy_or_diet_added_after_scheduling(me, session, clock, change, reason):
    dish = session.get(Dish, "D0001")
    dish.allergens, dish.jain_friendly = ["dairy"], False
    session.commit()
    user, order = me.user, schedule(me)
    me.call("PATCH", "/me/profile", json=change)
    clock.to("2026-12-28T20:00+05:30")
    assert release(clock).failed == 1
    assert failed(session, user, order, reason)


def test_a_restaurant_that_closed_before_the_release(me, session, clock):
    user, order = me.user, schedule(me)
    session.get(Restaurant, "R001").is_open = False
    session.commit()
    clock.to("2026-12-28T20:00+05:30")
    assert release(clock).failed == 1
    assert failed(session, user, order, "is closed")


def test_a_new_price_does_not_change_what_was_agreed(me, session, clock):
    user, order = me.user, schedule(me)
    session.get(Dish, "D0001").price = 999
    session.commit()
    clock.to("2026-12-28T20:00+05:30")
    assert release(clock).placed == 1
    assert seen(session, user, order)["total"] == 343


def test_a_broken_order_does_not_hold_up_the_others(me, session, clock, monkeypatch):
    first, second = schedule(me, "kal 7 pm"), schedule(me, "kal 8 pm")
    real = orders._why_not

    def broken(session, user, order):
        if str(order.id) == first["id"]:
            raise RuntimeError("odd data")
        return real(session, user, order)

    monkeypatch.setattr(orders, "_why_not", broken)
    clock.to("2026-12-28T20:00+05:30")
    with pytest.raises(RuntimeError):
        release(clock)
    assert order_of(session, first).status == "SCHEDULED"
    assert order_of(session, second).status == "PLACED"
    monkeypatch.setattr(orders, "_why_not", real)
    assert release(clock).placed == 1


# --- a host that was asleep ---


def test_released_late_with_an_honest_time(me, session, clock):
    user, order = me.user, schedule(me)
    eta = order_of(session, order).eta_minutes
    clock.to("2026-12-28T21:00+05:30")  # an hour after it should have been there
    assert release(clock).placed == 1
    now = seen(session, user, order)
    assert now["status"] == "PLACED" and now["is_late"] is True
    assert now["deliver_at_ist"] == "Monday, 28 December 2026, 8:00 pm IST"  # the promise
    assert now["expected_at_ist"] == in_words(clock.now + timedelta(minutes=eta))


def test_so_late_that_the_kitchen_is_closed(me, session, clock):
    user, order = me.user, schedule(me)
    clock.to("2026-12-29T03:00+05:30")
    assert release(clock).failed == 1
    assert failed(session, user, order, "is closed at Tuesday, 29 December 2026")


def test_due_orders_are_released_at_startup(me, session, clock):
    order = schedule(me)
    clock.to("2026-12-28T20:30+05:30")
    with TestClient(startable_app()):
        eventually(lambda: order_of(session, order).status != "SCHEDULED")
    assert order_of(session, order).released_at == clock.now


def test_the_outside_timer(me, session, clock, monkeypatch):
    order = schedule(me)
    later = schedule(me, "parso 8 pm")
    outside = TestClient(app)
    path, header = "/internal/release-due", {"Authorization": f"Bearer {SECRET}"}
    assert outside.post(path, headers=header).status_code == 503  # off without a secret
    monkeypatch.setattr(get_settings(), "release_secret", SecretStr(SECRET))
    clock.to("2026-12-28T20:00+05:30")
    for wrong in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Bearer {SECRET}x"}):
        assert outside.post(path, headers=wrong).status_code == 401
    assert outside.post(path, headers=me.headers).status_code == 401  # a user is nobody here
    assert outside.get(path, headers=header).status_code != 200
    assert order_of(session, order).status == "SCHEDULED"

    answer = outside.post(path, headers=header)
    next_one = order_of(session, later).release_at
    assert answer.json() == {
        "placed": 1,
        "failed": 0,
        "next_release_at": next_one.isoformat().replace("+00:00", "Z"),
    }
    assert outside.post(path, headers=header).json()["placed"] == 0


def test_the_secret_cannot_be_empty_or_short():
    assert Settings(release_secret="").release_secret is None
    with pytest.raises(ValidationError):
        Settings(release_secret="short")
    assert SECRET not in repr(Settings(release_secret=SECRET))


# --- sleeping and waking, with the real clock ---


def test_it_sleeps_until_the_release_and_wakes_for_a_new_order(
    client,
    session,
    simulator_queries,  # noqa: F811
):
    me = Shopper(client, session)
    with TestClient(startable_app()):
        eventually(lambda: simulator_queries)
        time.sleep(0.3)
        at_start = len(simulator_queries)
        user = me.user
        now = datetime.now(INDIA)
        release_at = now + timedelta(seconds=2.5)
        plan = orders.Schedule(now + timedelta(minutes=30), release_at, 30)
        restaurant = session.get(Restaurant, "R001")
        restaurant.opens_at, restaurant.closes_at = datetime.min.time(), datetime.max.time()
        order = orders.create_order(
            session, user, restaurant, [(session.get(Dish, "D0001"), 1)], 343, now, plan
        )
        session.commit()
        order_id = order.id
        orders.simulator_alarm.set()  # as place_order does
        eventually(lambda: len(simulator_queries) > at_start)
        time.sleep(0.4)
        asleep = len(simulator_queries)
        time.sleep(1)
        assert len(simulator_queries) == asleep  # it does not poll
        assert order_of(session, {"id": order_id}).status == "SCHEDULED"
        eventually(lambda: order_of(session, {"id": order_id}).status == "PLACED", 5)
    assert abs(order_of(session, {"id": order_id}).released_at - release_at).total_seconds() < 1


def test_scheduling_wakes_the_simulator(me):
    orders.simulator_alarm.clear()
    schedule(me)
    assert orders.simulator_alarm.is_set()


# --- cancelling and moving ---


def test_cancel_before_release(me, session, clock):
    order = schedule(me)
    cancelled = me.call("POST", f"/orders/{order['id']}/cancel").json()
    assert statuses(cancelled) == ["SCHEDULED", "CANCELLED"]
    clock.to("2026-12-28T20:00+05:30")
    result = release(clock)
    assert (result.placed, result.failed, result.next_release_at) == (0, 0, None)
    assert order_of(session, order).status == "CANCELLED"


def move(who, order, deliver_at):
    return who.call("POST", f"/orders/{order['id']}/new-time", json={"deliver_at": deliver_at})


def test_a_new_time_needs_a_new_yes(me, session, clock):
    old = schedule(me)
    me.add("D0002")  # the cart has nothing to do with it
    bill = move(me, old, "parso 1 pm").json()
    assert bill["replaces_order_id"] == old["id"] and bill["total"] == 343
    assert order_of(session, old).status == "SCHEDULED" and count(session, Order) == 1

    new = me.place(bill["confirmation_id"]).json()
    assert new["status"] == "SCHEDULED" and new["replaced_order_id"] == old["id"]
    assert new["deliver_at_ist"] == "Tuesday, 29 December 2026, 1:00 pm IST"
    gone = me.call("GET", f"/orders/{old['id']}").json()
    assert gone["status"] == "CANCELLED"
    assert gone["reason"] == "Moved to Tuesday, 29 December 2026, 1:00 pm IST"
    assert [item["dish_id"] for item in me.cart()["items"]] == ["D0002"]
    fails(me.place(bill["confirmation_id"]), "INVALID_CONFIRMATION")


def test_a_move_that_fails_leaves_the_old_order(me, session, clock, monkeypatch):
    old = schedule(me)
    for bad, code, status in [
        ("5:30 pm", "SCHEDULE_TOO_SOON", 409),
        ("kal 8 baje", "SCHEDULE_UNCLEAR", 422),
        ("now", "SCHEDULE_UNCLEAR", 422),
        ("kal subah 5 baje", "SCHEDULE_CLOSED", 409),
    ]:
        fails(move(me, old, bad), code, status)
    confirmation = move(me, old, "parso 1 pm").json()["confirmation_id"]

    def broken(*_):
        raise RuntimeError("the last step failed")

    with monkeypatch.context() as patch:
        patch.setattr(orders, "move_order", broken)
        with pytest.raises(RuntimeError):
            me.place(confirmation)
    assert count(session, Order) == 1 and order_of(session, old).status == "SCHEDULED"
    assert me.place(confirmation).status_code == 201  # not even the yes was used up


def test_a_large_order_is_moved_with_two_yes_answers(me, session):
    me.add("D0001", 6)
    first = me.place(ask(me, TOMORROW_8PM).json()["confirmation_id"]).json()
    old = me.place(first["confirmation_id"]).json()
    first = me.place(move(me, old, "parso 1 pm").json()["confirmation_id"]).json()
    assert first["placed"] is False and order_of(session, old).status == "SCHEDULED"
    assert me.place(first["confirmation_id"]).json()["replaced_order_id"] == old["id"]


def test_an_order_already_placed_cannot_move(me, session, clock):
    order = me.order()
    for steps, words in [(0, "can still be cancelled"), (2, "too late to cancel")]:
        for _ in range(steps):
            orders.advance_due_orders(session, clock.forward(seconds=21))
        response = move(me, order, "kal 8 pm")
        fails(response, "CANNOT_RESCHEDULE")
        assert words in response.json()["message"]


def test_other_people_cannot_move_it(me, client, session):
    order = schedule(me)
    fails(move(Shopper(client, session), order, "parso 1 pm"), "ORDER_NOT_FOUND", 404)


@pytest.mark.parametrize("action", ["cancel", "move"])
def test_a_release_at_the_same_moment(me, session, clock, action):
    """Whoever is first wins. There is always exactly one order, or a cancelled one."""
    user = me.user
    for _ in range(12):
        order = schedule(me, "6:30 pm")
        confirmation = move(me, order, "kal 8 pm").json()["confirmation_id"]
        due = order_of(session, order).release_at
        together = threading.Barrier(2)

        def releasing(due=due, together=together):
            with Session(engine) as own:
                together.wait()
                return orders.release_due_orders(own, due).placed

        def acting(together=together, order=order, confirmation=confirmation):
            together.wait()
            if action == "move":
                return me.place(confirmation).status_code
            return me.call("POST", f"/orders/{order['id']}/cancel").status_code

        with ThreadPoolExecutor(2) as pool:
            released, acted = pool.submit(releasing), pool.submit(acting)
        old, acted = order_of(session, order).status, acted.result()
        alive = [o.status for o in orders.list_orders(session, user) if o.status != "CANCELLED"]
        if action == "cancel":  # also possible just after the release: it is PLACED then
            assert (old, acted, alive) == ("CANCELLED", 200, [])
        elif released.result():
            assert (old, acted, alive) == ("PLACED", 409, ["PLACED"])
        else:
            assert (old, acted, alive) == ("CANCELLED", 201, ["SCHEDULED"])
        session.exec(update(Order).values(status="CANCELLED", next_step_at=None))
        session.commit()


# --- dishes that are sold out ---


def test_a_sold_out_dish_cannot_be_ordered(me, session):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    session.get(Dish, "D0001").is_available = False
    session.commit()
    fails(me.add("D0001"), "DISH_UNAVAILABLE")
    fails(me.preview(), "DISH_UNAVAILABLE")
    fails(me.place(confirmation), "DISH_UNAVAILABLE")
    found = [
        d["id"] for r in me.search(limit=100, query="dosa")["restaurants"] for d in r["dishes"]
    ]
    assert found and "D0001" not in found
    menu = me.call("GET", "/restaurants/R001/menu").json()["restaurant"]["dishes"]
    dish = next(d for d in menu if d["id"] == "D0001")
    assert dish["allowed"] is False and dish["blocked_reason"] == "Not available right now"
