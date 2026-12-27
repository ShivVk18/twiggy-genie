"""Scheduled orders in the chat, over MCP and by voice, with a scripted model and a fake clock."""

import pytest
from sqlmodel import select

from app.agent import loop
from app.models import Order
from app.services import orders
from app.voice.spoken import bill
from tests.clock import Clock
from tests.helpers import Shopper
from tests.test_chat import PLACE, add, chat, conversation, order_count  # noqa: F401
from tests.test_guardrails import dish_with
from tests.test_mcp import connect
from tests.test_schedule import NOW

EIGHT = "Monday, 28 December 2026, 8:00 pm IST"


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    return Clock(monkeypatch, NOW)


def later(words):
    return [("preview_order", {"deliver_at": words})]


def bills(chat):  # noqa: F811
    return [data for name, data in chat.events if name == "preview"]


def only_order(session) -> Order:
    session.rollback()
    return session.exec(select(Order)).one()


def test_schedule_in_the_chat(chat, session):  # noqa: F811
    chat.say("dosa kal raat 8 baje", add(), later("kal raat 8 baje"), "Shall I place it?")
    # Only one bill, and not one for right away first.
    assert [shown["deliver_at_ist"] for shown in bills(chat)] == [EIGHT]
    assert EIGHT in chat.model.saw() and "cnf_" not in chat.model.saw()
    assert order_count(session) == 0
    chat.say("yes", PLACE, "Your order is scheduled.")
    placed = chat.last("order_placed")
    assert placed["status"] == "SCHEDULED" and only_order(session).status == "SCHEDULED"
    assert chat.text == "Your order is scheduled."
    assert conversation(session, chat).deliver_at is None  # the next cart starts at "now" again
    # The model hears about it in the next message, with the id it needs to cancel it.
    chat.say("cancel it", [("cancel_order", {"order_id": placed["order_id"]})], "Cancelled.")
    assert placed["order_id"] in chat.model.saw(0) and EIGHT in chat.model.saw(0)
    assert only_order(session).status == "CANCELLED"


def test_a_change_keeps_the_time_and_needs_a_new_yes(chat, session):  # noqa: F811
    chat.say("dosa kal raat 8 baje", add(), later("kal raat 8 baje"), "Shall I?")
    first = conversation(session, chat).pending_confirmation_id
    chat.say("make it two", [("update_cart_item", {"dish_id": "D0001", "quantity": 2})], "Shall I?")
    assert chat.last("preview")["total"] == 686
    assert chat.last("preview")["deliver_at_ist"] == EIGHT
    assert conversation(session, chat).pending_confirmation_id != first
    # Asking for the bill keeps it too, and only "now" ends it.
    chat.say("show the bill", [("preview_order", {})], "Here.")
    assert chat.last("preview")["deliver_at_ist"] == EIGHT
    chat.say("no, right now", later("now"), "Here.")
    assert chat.last("preview")["deliver_at"] is None
    chat.say("yes", PLACE, "Placed.")
    assert only_order(session).status == "PLACED"


@pytest.mark.parametrize("chosen", ["8 pm tomorrow", "2026-12-28T20:00"])
def test_the_model_cannot_choose_between_morning_and_evening(chat, session, chosen):  # noqa: F811
    chat.say("dosa kal 8 baje", add(), later(chosen), "Morning or evening?")
    assert bills(chat) == [] and "did not say morning or evening" in chat.model.saw()
    assert chat.text == "Morning or evening?"
    assert chat.last("done")["awaiting_confirmation"] is False
    chat.say("raat", later("kal raat 8 baje"), "Shall I?")
    assert chat.last("preview")["deliver_at_ist"] == EIGHT


def test_a_time_the_model_forgot_still_counts(chat, session):  # noqa: F811
    """It calls no preview, or one without the time. A bill for right away would be wrong."""
    chat.say("dosa kal raat 8 baje", add(), "Added.")
    assert [shown["deliver_at_ist"] for shown in bills(chat)] == [EIGHT]
    assert EIGHT in chat.text
    chat.say("make it 9 pm tomorrow", [("preview_order", {})], "Here.")
    assert "9:00 pm" in chat.last("preview")["deliver_at_ist"]
    chat.say("D0002 kal 8 baje", add("D0002"), "Added.")
    assert bills(chat) == [] and "in the morning or in the evening" in chat.text


def test_a_refused_time_ends_the_bill_before_it(chat, session):  # noqa: F811
    chat.say("dosa", add(), "Shall I?")
    chat.say("deliver at 4 pm today", later("today 4 pm"), "That has passed.")
    assert "SCHEDULE_PAST" in chat.model.saw() and "has already passed" in chat.model.saw()
    chat.say("yes", PLACE, "What time?")
    assert order_count(session) == 0


@pytest.mark.parametrize("message", ["yes, now", "haan abhi kar do", "jaldi kar do"])
def test_yes_now_is_no_yes_to_a_bill_for_later(chat, session, message):  # noqa: F811
    chat.say("dosa kal raat 8 baje", add(), later("kal raat 8 baje"), "Shall I?")
    chat.say(message, PLACE, "Right away, or tomorrow at 8 pm?")
    assert order_count(session) == 0 and "place_order" not in chat.model.requests[0][1]


def test_yes_now_is_still_a_yes_to_a_bill_for_now(chat, session):  # noqa: F811
    chat.say("dosa", add(), "Shall I?")
    chat.say("yes, now", PLACE, "Placed.")
    assert only_order(session).status == "PLACED"


def test_the_choice_on_the_bill_needs_no_model(chat, session):  # noqa: F811
    chat.say("dosa", add(), "Shall I?")
    chat.say("Deliver it on 28 December 2026 at 8:00 pm", "unused", deliver_at="2026-12-28T20:00")
    assert chat.model.requests == [] and chat.last("done")["awaiting_confirmation"] is True
    assert chat.last("preview")["deliver_at_ist"] == EIGHT and EIGHT in chat.text
    assert order_count(session) == 0
    chat.say("Deliver it", "unused", deliver_at="2026-12-28T09:00")
    assert chat.last("preview") is None and "is closed at" in chat.text
    chat.say("Deliver it right away", "unused", deliver_at="now")
    assert chat.last("preview")["deliver_at"] is None


def test_moving_an_order_in_the_chat(chat, session):  # noqa: F811
    chat.say("dosa kal raat 8 baje", add(), later("kal raat 8 baje"), "Shall I?")
    chat.say("yes", PLACE, "Scheduled.")
    old = chat.last("order_placed")["order_id"]
    chat.shopper.add("D0002")
    new_time = [("preview_new_time", {"order_id": old, "deliver_at": "parso 1 pm"})]
    chat.say("make that parso 1 pm", new_time, "Your order is now scheduled for Tuesday.")
    assert chat.text == loop.NOT_PLACED  # a claim that is not true yet
    assert only_order(session).status == "SCHEDULED"
    chat.say("yes", PLACE, "Moved.")
    assert chat.last("order_placed")["replaced_order_id"] == old
    session.rollback()
    found = session.exec(select(Order.status).order_by(Order.created_at, Order.status)).all()
    assert sorted(found) == ["CANCELLED", "SCHEDULED"]
    assert [item["dish_id"] for item in chat.shopper.cart()["items"]] == ["D0002"]


def test_a_move_that_comes_too_late(chat, session, clock):  # noqa: F811
    chat.say("dosa aaj 7 pm", add(), later("aaj 7 pm"), "Shall I?")
    chat.say("yes", PLACE, "Scheduled.")
    order = only_order(session)
    new_time = [("preview_new_time", {"order_id": str(order.id), "deliver_at": "kal 8 pm"})]
    chat.say("make it kal 8 pm", new_time, "Shall I?")
    release_at = order.release_at
    orders.release_due_orders(session, release_at)
    chat.say("yes", PLACE, "It is already placed. Shall I cancel it?")
    assert "CANNOT_RESCHEDULE" in chat.model.saw() and "can still be cancelled" in chat.model.saw()
    assert bills(chat) == [] and only_order(session).status == "PLACED"


def test_an_allergy_said_in_the_chat_stops_a_move_too(chat, session):  # noqa: F811
    dish = dish_with(session, "dairy").id
    chat.say("D kal raat 8 baje", add(dish), later("kal raat 8 baje"), "Shall I?")
    chat.say("yes", PLACE, "Scheduled.")
    old = chat.last("order_placed")["order_id"]
    new_time = [("preview_new_time", {"order_id": old, "deliver_at": "parso 8 pm"})]
    chat.say("parso 8 pm, and I am allergic to milk", new_time, "It has dairy.")
    assert chat.last("preview") is None and "ALLERGEN_BLOCKED" in chat.model.saw()
    chat.say("yes", PLACE, "No.")
    assert only_order(session).status == "SCHEDULED"


def test_the_time_is_said_aloud_with_the_bill():
    preview = {
        "restaurant": {"name": "Chaat Hub 1"},
        "items": [{"quantity": 2, "name": f"A dish with a rather long name {n}"} for n in range(9)],
        "total": 1200,
        "deliver_at_ist": "Wednesday, 30 September 2026, 12:30 pm IST",
    }
    for second in (False, True):
        said = bill(preview, second)
        assert "For Wednesday, 30 September 2026, 12:30 pm, from Chaat Hub 1" in said
        assert len(said) <= 200 and "1200 rupees" in said


@pytest.mark.anyio
async def test_schedule_move_and_cancel_over_mcp(url, client, session):
    shopper = Shopper(client, session)
    async with connect(url, shopper.token) as agent:
        await agent.ok("add_to_cart", dish_id="D0001")
        text = await agent.fails("preview_order", "SCHEDULE_UNCLEAR", deliver_at="kal 8 baje")
        assert "in the morning or in the evening" in text and "do not choose" in text
        shown = await agent.ok("preview_order", deliver_at="kal raat 8 baje")
        assert shown["deliver_at_ist"] == EIGHT
        placed = await agent.ok("place_order", confirmation_id=shown["confirmation_id"])
        assert (placed["placed"], placed["status"]) == (True, "SCHEDULED")
        assert EIGHT in placed["message"]
        assert (await agent.ok("track_order"))["deliver_at_ist"] == EIGHT

        shown = await agent.ok(
            "preview_new_time", order_id=placed["order_id"], deliver_at="Tuesday 1 pm"
        )
        moved = await agent.ok("place_order", confirmation_id=shown["confirmation_id"])
        assert moved["replaced_order_id"] == placed["order_id"]
        upcoming = (await agent.ok("get_order_history"))["upcoming"]
        assert [order["order_id"] for order in upcoming] == [moved["order_id"]]
        gone = await agent.ok("cancel_order", order_id=moved["order_id"])
        assert gone["status"] == "CANCELLED"
