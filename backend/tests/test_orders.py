import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.exc import ProgrammingError
from sqlmodel import Session, func, select, update

from app import simulator
from app.config import get_settings
from app.db import engine
from app.models import Confirmation, Dish, Order, OrderEvent, Restaurant, utcnow
from app.services.errors import AppError
from app.services.orders import MOVES, advance_due_orders, move_order
from tests.helpers import Shopper, fails, startable_app


@pytest.fixture
def me(client, session):
    return Shopper(client, session)


def count(session, model):
    return session.exec(select(func.count()).select_from(model)).one()


def statuses(order):
    return [event["status"] for event in order["history"]]


def test_preview_then_place(me, session):
    me.add("D0001", 2)
    preview = me.preview().json()
    assert preview["confirmation_id"].startswith("cnf_")
    assert preview["total"] == 686 and preview["address"] == "Bengaluru city centre"
    saved = session.get(Confirmation, preview["confirmation_id"])
    assert timedelta(minutes=9) < saved.expires_at - utcnow() <= timedelta(minutes=10)
    assert count(session, Order) == 0 and me.cart()["total"] == 686  # nothing placed yet

    response = me.place(preview["confirmation_id"])
    assert response.status_code == 201
    order = response.json()
    assert (order["status"], order["total"], statuses(order)) == ("PLACED", 686, ["PLACED"])
    line = {"dish_id": "D0001", "name": "Mysore Masala Dosa", "price": 343, "quantity": 2}
    assert order["items"] == [line]
    assert me.cart()["items"] == []
    assert order.pop("placed") is True and order.pop("replaced_order_id") is None
    assert me.call("GET", f"/orders/{order['id']}").json() == order
    assert [o["id"] for o in me.call("GET", "/orders").json()] == [order["id"]]


def test_an_empty_cart_cannot_be_previewed(me):
    fails(me.preview(), "CART_EMPTY")


def test_confirmation_works_once(me, session):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    assert me.place(confirmation).status_code == 201
    me.add("D0001")  # the same cart again
    fails(me.place(confirmation), "INVALID_CONFIRMATION")
    assert count(session, Order) == 1


def test_unknown_expired_and_other_peoples_confirmations(client, session, me):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    other = Shopper(client, session)
    other.add("D0001")
    fails(other.place(confirmation), "INVALID_CONFIRMATION")
    fails(me.place("cnf_wrong"), "INVALID_CONFIRMATION")
    session.exec(update(Confirmation).values(expires_at=utcnow() - timedelta(seconds=1)))
    session.commit()
    fails(me.place(confirmation), "INVALID_CONFIRMATION")
    assert count(session, Order) == 0


@pytest.mark.parametrize("change", ["quantity", "dish", "price", "address", "emptied"])
def test_any_change_after_preview_is_caught(me, session, change):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    if change == "quantity":
        me.add("D0001")
    elif change == "dish":
        me.add("D0002")
    elif change == "price":
        session.get(Dish, "D0001").price += 1
        session.commit()
    elif change == "address":
        me.call("PATCH", "/me/profile", json={"address": "1 Main Road"})
    else:
        me.call("DELETE", "/cart")
    before = me.cart()
    fails(me.place(confirmation), "CART_CHANGED")
    assert count(session, Order) == 0 and me.cart() == before


def test_a_failed_order_does_not_use_up_the_confirmation(me):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    me.add("D0001")
    fails(me.place(confirmation), "CART_CHANGED")
    me.call("PATCH", "/cart/items/D0001", json={"quantity": 1})
    assert me.place(confirmation).status_code == 201


def test_a_closed_restaurant_fails_at_add_preview_and_place(me, session):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    session.get(Restaurant, "R001").is_open = False
    session.commit()
    fails(me.add("D0002"), "RESTAURANT_CLOSED")
    fails(me.preview(), "RESTAURANT_CLOSED")
    fails(me.place(confirmation), "RESTAURANT_CLOSED")
    assert count(session, Order) == 0


def test_moving_city_after_adding_is_caught(me):
    me.add("D0001")
    me.call("PATCH", "/me/profile", json={"city": "Pune"})
    fails(me.preview(), "OUT_OF_AREA")
    assert me.cart()["eta_minutes"] is None


def test_menu_changes_do_not_alter_old_orders(me, session):
    order = me.order()
    del order["placed"], order["replaced_order_id"]
    dish = session.get(Dish, "D0001")
    dish.name, dish.price = "Renamed", 1
    session.commit()
    assert me.call("GET", f"/orders/{order['id']}").json() == order


def test_one_confirmation_sent_many_times_at_once_makes_one_order(me, session):
    me.add("D0001")
    confirmation = me.preview().json()["confirmation_id"]
    with ThreadPoolExecutor(8) as pool:
        codes = sorted(pool.map(lambda _: me.place(confirmation).status_code, range(8)))
    assert codes == [201] + [409] * 7
    assert count(session, Order) == 1


def test_two_confirmations_for_one_cart_make_one_order(me, session):
    me.add("D0001")
    confirmations = [me.preview().json()["confirmation_id"] for _ in range(4)]
    with ThreadPoolExecutor(4) as pool:
        codes = sorted(pool.map(lambda c: me.place(c).status_code, confirmations))
    assert codes == [201] + [409] * 3
    assert count(session, Order) == 1


def test_other_peoples_orders_are_hidden(client, session, me):
    order_id = me.order()["id"]
    other = Shopper(client, session)
    assert other.call("GET", "/orders").json() == []
    for missing in (order_id, uuid4()):
        fails(other.call("GET", f"/orders/{missing}"), "ORDER_NOT_FOUND", 404)
        fails(other.call("POST", f"/orders/{missing}/cancel"), "ORDER_NOT_FOUND", 404)


def test_the_simulator_moves_one_step_at_a_time(me, session):
    order_id = me.order()["id"]
    now = utcnow()
    assert advance_due_orders(session, now) == 0  # not due yet
    expected = ["PLACED"]
    for status in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        now += timedelta(seconds=21)
        assert advance_due_orders(session, now) == 1
        assert advance_due_orders(session, now) == 0
        expected.append(status)
        order = me.call("GET", f"/orders/{order_id}").json()
        assert order["status"] == status and statuses(order) == expected
    # A day later, a delivered order has nowhere to go.
    assert advance_due_orders(session, now + timedelta(days=1)) == 0


def test_cancel_only_from_placed_or_accepted(me, session):
    later = utcnow() + timedelta(minutes=1)
    for steps, allowed in [(0, True), (1, True), (2, False), (3, False), (4, False)]:
        order_id = me.order()["id"]
        for step in range(steps):
            advance_due_orders(session, later + timedelta(minutes=step))
        response = me.call("POST", f"/orders/{order_id}/cancel")
        if allowed:
            assert response.json()["status"] == statuses(response.json())[-1] == "CANCELLED"
            assert advance_due_orders(session, later + timedelta(days=1)) == 0
            fails(me.call("POST", f"/orders/{order_id}/cancel"), "CANNOT_CANCEL")
        else:
            fails(response, "CANNOT_CANCEL")


def test_only_listed_moves_are_allowed(session):
    for status, allowed in MOVES.items():
        for target in set(MOVES) - set(allowed):
            with pytest.raises(AppError, match="cannot go from"):
                move_order(session, Order(status=status), target, utcnow())


def test_two_workers_never_move_an_order_twice(me, session):
    for _ in range(6):
        me.order()
    later = utcnow() + timedelta(minutes=1)

    def worker(_):
        with Session(engine) as own:
            return advance_due_orders(own, later)

    with ThreadPoolExecutor(6) as pool:
        moved = sum(pool.map(worker, range(6)))
    assert moved == 6
    assert count(session, OrderEvent) == 12


def test_the_simulator_skips_an_order_someone_is_holding(me, session):
    me.order()
    later = utcnow() + timedelta(minutes=1)
    with Session(engine) as holder:
        holder.exec(select(Order).with_for_update()).one()
        assert advance_due_orders(session, later) == 0
    assert advance_due_orders(session, later) == 1


def test_cancel_and_simulator_cannot_both_win(me, session):
    def advance(when):
        with Session(engine) as own:
            return advance_due_orders(own, when)

    for _ in range(12):
        order_id = me.order()["id"]
        when = utcnow() + timedelta(minutes=1)
        advance(when)  # now ACCEPTED, the last status that can be cancelled
        with ThreadPoolExecutor(2) as pool:
            moving = pool.submit(advance, when + timedelta(minutes=1))
            cancelling = pool.submit(me.call, "POST", f"/orders/{order_id}/cancel")
        cancelled = cancelling.result().status_code == 200
        assert moving.result() == (0 if cancelled else 1)
        last = "CANCELLED" if cancelled else "PREPARING"
        order = me.call("GET", f"/orders/{order_id}").json()
        assert statuses(order) == ["PLACED", "ACCEPTED", last] and order["status"] == last
        session.exec(update(Order).values(next_step_at=None))
        session.commit()


def test_the_background_task_runs_and_stops_with_the_app(me, session, monkeypatch):
    order_id = me.order()["id"]
    session.exec(update(Order).values(next_step_at=utcnow() - timedelta(hours=5)))
    session.commit()
    ran = simulator.Event()
    real = simulator.advance_due_orders

    def once(*args):
        real(*args)
        ran.set()

    monkeypatch.setattr(simulator, "advance_due_orders", once)
    with TestClient(startable_app()):  # starts and stops the app, unlike the other tests
        assert ran.wait(10)
    assert "order-simulator" not in [thread.name for thread in threading.enumerate()]
    # Five hours late, as after a restart: it continues from where it stopped, by one step.
    assert statuses(me.call("GET", f"/orders/{order_id}").json()) == ["PLACED", "ACCEPTED"]


@pytest.fixture
def simulator_queries():
    """Every query the simulator's thread runs, and nobody else's."""
    seen = []

    def note(_conn, _cursor, statement, *_):
        if threading.current_thread().name == "order-simulator":
            seen.append(statement)

    event.listen(engine, "before_cursor_execute", note)
    yield seen
    event.remove(engine, "before_cursor_execute", note)


def eventually(check, seconds=10):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "it did not happen in time"
        time.sleep(0.02)


def test_with_no_active_order_the_simulator_runs_no_queries(me, simulator_queries, monkeypatch):
    monkeypatch.setattr(get_settings(), "sim_step_seconds", 0.3)
    with TestClient(startable_app()):
        eventually(lambda: simulator_queries)  # the one look at startup
        time.sleep(0.3)
        at_startup = len(simulator_queries)
        time.sleep(1.5)
        assert len(simulator_queries) == at_startup

        order_id = me.order()["id"]  # wakes it
        eventually(lambda: me.call("GET", f"/orders/{order_id}").json()["status"] == "DELIVERED")
        time.sleep(0.3)
        when_delivered = len(simulator_queries)
        assert when_delivered > at_startup
        time.sleep(1.5)
        assert len(simulator_queries) == when_delivered


def test_the_simulator_sleeps_until_the_next_step(me, simulator_queries):
    """20 seconds between steps, so in the first 2 it must not look again."""
    with TestClient(startable_app()):
        eventually(lambda: simulator_queries)
        me.order()
        time.sleep(0.5)
        after_order = len(simulator_queries)
        time.sleep(1.5)
        assert len(simulator_queries) == after_order


def test_reading_an_order_the_simulator_missed_wakes_it(me, session):
    """As in a redeploy: the old version saved it after the new one had looked."""
    with TestClient(startable_app()):
        time.sleep(0.3)
        order_id = me.order()["id"]
        time.sleep(0.3)
        simulator.simulator_alarm.clear()
        session.exec(update(Order).values(next_step_at=utcnow() - timedelta(minutes=1)))
        session.commit()
        path = f"/orders/{order_id}"
        eventually(lambda: me.call("GET", path).json()["status"] == "ACCEPTED", 5)


def test_a_failing_step_does_not_end_the_simulator(monkeypatch, caplog):
    calls = []
    sim = simulator.Simulator()

    def broken(*_):
        calls.append(1)
        if len(calls) == 4:
            sim._stopping.set()
        if len(calls) < 4:
            raise ProgrammingError("secret detail", None, Exception("secret detail"))

    monkeypatch.setattr(simulator, "advance_due_orders", broken)
    monkeypatch.setattr(simulator, "release_due_orders", lambda *_: None)
    monkeypatch.setattr(simulator, "next_step_due", lambda _: utcnow())
    monkeypatch.setattr(simulator, "RETRY_SECONDS", 0)
    sim.start()
    sim._thread.join(10)
    assert len(calls) == 4 and "secret detail" not in caplog.text
    # Said once with the likely fix, and once more when it recovers.
    first, second = [record.getMessage() for record in caplog.records]
    assert "uv run alembic upgrade head" in first and "working again" in second
