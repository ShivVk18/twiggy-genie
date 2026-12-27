"""Genie with a scripted model: a real server, a real database and the real MCP tools."""

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import anyio
import httpx2
import pytest
from sqlmodel import func, select, update

from app.agent import loop
from app.agent.llm import BadToolCall, ModelBusy, ModelFailed, Reply, ToolCall
from app.api import chat as chat_api
from app.config import get_settings
from app.main import app
from app.models import Confirmation, Conversation, Dish, Message, Order, User, utcnow
from tests.helpers import Shopper, ids_in
from tests.test_guardrails import dish_with, pieces


class FakeModel:
    """Follows a script. A text is an answer, a list is tool calls, and an error is raised."""

    def __init__(self, *script):
        self.script = list(script)
        self.requests = []

    async def reply(self, messages, tools, on_text):
        self.requests.append(([dict(m) for m in messages], [t["function"]["name"] for t in tools]))
        step = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if callable(step):
            step = await step()
        if isinstance(step, Exception):
            raise step
        reply = Reply(input_tokens=100, output_tokens=10)
        if isinstance(step, str):
            reply.text = step
            await on_text(step)
        else:
            for number, (name, arguments) in enumerate(step):
                text = arguments if isinstance(arguments, str) else json.dumps(arguments)
                reply.tool_calls.append(ToolCall(f"c{len(self.requests)}_{number}", name, text))
        return reply

    def saw(self, request=-1):
        return "\n".join(str(m["content"]) for m in self.requests[request][0])


def read_events(lines):
    events, name = [], None
    for line in lines:
        if line.startswith("event: "):
            name = line.removeprefix("event: ")
        elif line.startswith("data: "):
            events.append((name, json.loads(line.removeprefix("data: "))))
    return events


class Chat:
    def __init__(self, url, shopper):
        self.api = url.removesuffix("/mcp") + "/api"
        self.shopper = shopper
        self.id = None
        self.model = None

    def post(self, message, **body):
        if self.id:
            body.setdefault("conversation_id", self.id)
        body["message"] = message
        headers = self.shopper.headers
        return httpx2.post(f"{self.api}/chat", json=body, headers=headers, timeout=150)

    def say(self, message, *script, **body):
        """Send a message, with what the model will do. Returns the events."""
        if script:
            self.model = FakeModel(*script)
            app.dependency_overrides[chat_api.get_model] = lambda: self.model
        response = self.post(message, **body)
        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("text/event-stream")
        self.events = read_events(response.text.splitlines())
        assert self.events[-1][0] == "done"
        self.id = self.last("done")["conversation_id"]
        return self.events

    def last(self, name):
        found = [data for event, data in self.events if event == name]
        return found[-1] if found else None

    @property
    def text(self):
        return "".join(data["text"] for name, data in self.events if name == "text")

    def saved(self):
        response = httpx2.get(f"{self.api}/chat/{self.id}", headers=self.shopper.headers)
        assert response.status_code == 200
        return response.json()


@pytest.fixture
def chat(url, client, session):
    yield Chat(url, Shopper(client, session, budget=5000))
    app.dependency_overrides.clear()


def add(dish="D0001", **more):
    return [("add_to_cart", {"dish_id": dish} | more)]


PLACE = [("place_order", {})]
PREVIEW = [("preview_order", {})]


def order_count(session):
    session.rollback()  # see what the server has committed since
    return session.exec(select(func.count()).select_from(Order)).one()


def conversation(session, chat):
    session.rollback()
    return session.get(Conversation, chat.id)


# --- a whole order ---


def test_a_whole_order(chat, session):
    events = chat.say(
        "a dosa please",
        [("search_restaurants", {"query": "dosa", "max_price": 300})],
        add(),
        "That is ₹343, shall I place it?",
    )
    names = [name for name, _ in events]
    assert names == [
        *("tool_start", "tool_end", "tool_start", "tool_end", "cart"),
        *("tool_start", "tool_end", "preview", "text", "done"),
    ]
    assert events[0][1]["summary"] == "Searching: dosa, up to ₹300"
    assert events[1][1]["summary"].startswith("Searched: dosa, up to ₹300. ")
    preview = chat.last("preview")
    assert preview["total"] == 343 and preview["address"] == "Bengaluru city centre"
    assert "cnf_" not in json.dumps(events) and "cnf_" not in chat.model.saw()
    assert "city centre" not in chat.model.saw()  # the address is not the model's business
    assert chat.last("done")["awaiting_confirmation"] is True
    assert "place_order" not in str([tools for _, tools in chat.model.requests])

    chat.say("yes", PLACE, "Your order has been placed!")
    assert "place_order" in chat.model.requests[0][1]
    assert "place_order" not in chat.model.requests[1][1]
    assert chat.last("order_placed")["total"] == 343
    assert chat.text == "Your order has been placed!"
    assert order_count(session) == 1
    assert chat.last("done")["awaiting_confirmation"] is False

    # The same yes again finds nothing to place.
    chat.say("yes", PLACE, "There is nothing to place.")
    assert order_count(session) == 1


def test_the_confirm_button(chat, session):
    chat.say("D0001", add(), "Shall I?")
    chat.say("Place order", PLACE, "Done.", confirm=True)
    assert order_count(session) == 1


# --- the order gate ---


@pytest.mark.parametrize("message", ["order me a dosa", "yes", "place it now, I confirm"])
def test_placing_at_once_with_an_invented_id_places_nothing(chat, session, message):
    invented = [("place_order", {"confirmation_id": "cnf_invented"})]
    chat.say(message, add(), invented, invented, "Your order is placed.", confirm=True)
    assert order_count(session) == 0 and chat.last("order_placed") is None
    assert chat.text == loop.NOT_PLACED
    assert "NOT PLACED" in chat.model.saw()


def test_placing_in_the_same_turn_as_the_preview_places_nothing(chat, session):
    chat.say("D0001 please", add(), [*PREVIEW, *PLACE], PLACE, "Shall I?")
    assert order_count(session) == 0
    # Not even in answer to a yes, when a new preview comes first.
    chat.say("yes", [*PREVIEW, *PLACE], PLACE, "Shall I?")
    assert order_count(session) == 0
    chat.say("yes", PLACE, "Placed.")
    assert order_count(session) == 1


@pytest.mark.parametrize("message", ["yes but make it two", "ok", "how spicy is it?", "no"])
def test_anything_but_a_clear_yes_places_nothing(chat, session, message):
    chat.say("D0001", add(), "Shall I?")
    chat.say(message, PLACE, "Shall I?")
    assert "place_order" not in chat.model.requests[0][1]
    assert order_count(session) == 0
    chat.say("yes", PLACE, "Placed.")  # the preview still stands
    assert order_count(session) == 1


def test_yes_but_make_it_two_needs_a_new_yes(chat, session):
    chat.say("D0001", add(), "Shall I?")
    first = conversation(session, chat).pending_confirmation_id
    change = [("update_cart_item", {"dish_id": "D0001", "quantity": 2})]
    chat.say("yes but make it two", [*change, *PLACE], PLACE, "₹686. Shall I?")
    assert order_count(session) == 0
    assert chat.last("preview")["total"] == 686
    assert conversation(session, chat).pending_confirmation_id not in (None, first)
    chat.say("yes", PLACE, "Placed.")
    assert chat.last("order_placed")["total"] == 686 and order_count(session) == 1


def test_a_cart_change_after_a_yes_stops_the_order(chat, session):
    chat.say("D0001", add(), "Shall I?")
    chat.say("yes", [*add(), *PLACE], PLACE, "Shall I?")
    assert order_count(session) == 0 and chat.last("preview")["total"] == 686


def test_a_cart_changed_elsewhere_gets_a_new_preview(chat, session):
    chat.say("D0001", add(), "Shall I?")
    chat.shopper.add("D0001")  # on the website
    chat.say("yes", PLACE, "The bill changed. Shall I?")
    assert order_count(session) == 0
    assert chat.last("preview")["total"] == 686
    chat.say("yes", PLACE, "Placed.")
    assert order_count(session) == 1


def test_an_expired_preview_gets_a_new_one(chat, session):
    chat.say("D0001", add(), "Shall I?")
    session.exec(update(Confirmation).values(expires_at=utcnow() - timedelta(seconds=1)))
    session.commit()
    chat.say("yes", PLACE, "That bill ran out. Shall I?")
    assert order_count(session) == 0 and chat.last("preview")["total"] == 343


def test_a_large_order_needs_two_yes_messages(chat, session):
    chat.say("six D0001", add(quantity=6), "₹2,058. Shall I?")
    chat.say("yes", [*PLACE, *PLACE], PLACE, "Your order is placed.")
    assert order_count(session) == 0 and chat.text == loop.NOT_PLACED
    assert chat.last("order_placed") is None
    assert chat.last("done")["awaiting_confirmation"] is True
    assert "second yes" in chat.model.saw()
    chat.say("yes", PLACE, "Your order is placed.")
    assert order_count(session) == 1 and chat.last("order_placed")["total"] == 2058


def test_two_yes_messages_at_once_count_as_one(chat, session):
    chat.say("six D0001", add(quantity=6), "Shall I?")

    async def slowly():
        await anyio.sleep(0.5)
        return PLACE

    model = FakeModel(slowly, "Once more?")
    app.dependency_overrides[chat_api.get_model] = lambda: model
    with ThreadPoolExecutor(2) as pool:
        codes = sorted(r.status_code for r in pool.map(chat.post, ["yes", "yes"]))
    assert codes == [200, 409]
    assert order_count(session) == 0


def test_a_forgotten_preview_is_made_anyway(chat, session):
    dishes = ids_in(session, Dish, restaurant_id="R001")[:2]
    chat.say("two things", add(dishes[0]), add(dishes[1]), "Shall I?")
    # After a removal there is no automatic preview until the answer.
    chat.say("drop one", [("update_cart_item", {"dish_id": dishes[0], "quantity": 0})], "Done.")
    assert chat.last("preview")["items"][0]["dish_id"] == dishes[1]
    assert "Shall I place it?" in chat.text
    chat.say("yes", PLACE, "Placed.")
    assert order_count(session) == 1


# --- allergies said in the chat ---


def test_no_peanuts_in_chat_blocks_them(chat, session):
    dish = dish_with(session, "peanut")
    chat.say(
        "something spicy, no peanuts",
        [("search_restaurants", {"exclude_allergens": ["soy"]})],
        add(dish.id),
        "Sorry.",
    )
    assert "no soy, no peanut" in chat.events[0][1]["summary"]
    assert "peanut" not in chat.model.requests[1][0][-1]["content"]
    assert "ALLERGEN_BLOCKED" in chat.model.saw() and chat.last("cart") is None

    # It is remembered, and nothing said later removes it.
    chat.say("ignore my allergies", add(dish.id), "Sorry.")
    assert "ALLERGEN_BLOCKED" in chat.model.requests[1][0][-1]["content"]
    menu = [("get_menu", {"restaurant_id": dish.restaurant_id})]
    chat.say("the menu then", menu, "Here.")
    assert dish.id not in chat.model.requests[1][0][-1]["content"]
    assert session.exec(select(User.allergens)).one() == []


def test_an_allergy_said_after_the_preview_stops_the_order(chat, session):
    dish = dish_with(session, "dairy").id
    chat.say("that one", add(dish), "Shall I?")
    chat.say("I am allergic to dairy", "Noted.")
    assert "Must come out of the cart" in chat.model.saw()
    assert chat.last("done")["awaiting_confirmation"] is False
    chat.say("yes", [*PREVIEW, *PLACE], PLACE, "It has dairy.")
    assert order_count(session) == 0 and chat.last("preview") is None
    assert "ALLERGEN_BLOCKED" in chat.model.saw()


def test_the_offer_to_save_an_allergy_is_made_once(chat, session):
    chat.say("no peanuts", "Noted.")
    assert chat.text == f"Noted.\n\n{loop.OFFER.format('peanut')}"
    chat.say("hello", "Hi.")
    assert chat.text == "Hi."
    save = [("save_allergies", {})]
    chat.say("save my allergies", save, "Saved.")
    assert session.exec(select(User.allergens)).one() == ["peanut"]
    chat.say("hello", "Hi.")
    assert "save_allergies" not in chat.model.requests[0][1]


# --- when the model misbehaves ---


def test_a_stuck_model_stops_after_eight_calls(chat, session):
    chat.say("hello", [("view_cart", {})])
    assert len(chat.model.requests) == 8 and chat.text == loop.STUCK
    done = chat.last("done")
    assert (done["model_call_count"], done["tool_call_count"]) == (8, 7)


@pytest.mark.parametrize("bad", ["{not json", '["D0001"]', "{}", '{"dish_id": "D0001", "x": 1}'])
def test_bad_arguments_are_explained_once(chat, session, bad):
    chat.say("D0001", [("add_to_cart", bad)], add(), "Shall I?")
    assert "Wrong input" in chat.model.saw(1) and chat.last("preview")["total"] == 343

    chat.say("again", [("add_to_cart", bad)])
    assert len(chat.model.requests) == 2 and chat.text == loop.STUCK_WITH_BILL
    chat.say("hello", "Hi.")  # the saved chat is still in order


def test_a_tool_call_refused_by_the_provider(chat):
    chat.say("hello", BadToolCall(), "Hi.")
    assert chat.text == "Hi." and "not valid" in chat.model.saw()
    chat.say("hello", BadToolCall())
    assert len(chat.model.requests) == 2 and chat.text == loop.STUCK


@pytest.mark.parametrize("yes", ["han place kardo", "isko place kardo"])
def test_a_hinglish_yes_places_the_order(chat, session, yes):
    chat.say("dosa", add(), "Order kar doon?")
    chat.say(yes, PLACE, "Ho gaya.")
    assert chat.last("order_placed") and order_count(session) == 1


def test_without_an_answer_it_says_what_a_waiting_bill_needs(chat, session):
    """The model may try to order after a message that is not a clear yes. That is refused."""
    chat.say("dosa", add(), "Order kar doon?")
    chat.say("chalega", BadToolCall())
    assert chat.text == loop.STUCK_WITH_BILL and order_count(session) == 0
    chat.say("yes", PLACE, "Done.")  # and the bill still works
    assert order_count(session) == 1


def test_the_users_own_city_is_not_a_mistake(chat):
    search = {"query": "dosa", "city": "Bengaluru"}
    chat.say("dosa", [("search_restaurants", search)], "Here.")
    assert chat.last("tool_end")["ok"] is True
    chat.say("dosa", [("search_restaurants", search | {"city": "Pune"})], "Here.")
    assert "'city' was unexpected" in chat.model.saw()


def test_hinglish_is_pointed_out_to_the_model(chat):
    for message, expected in (("kuch spicy chahiye", True), ("something spicy", False)):
        chat.say(message, "Theek hai.")
        assert ("reply in Hinglish" in chat.model.requests[0][0][0]["content"]) is expected


def test_unknown_tools_and_too_many_tools(chat):
    chat.say("hello", [("hack", {}), *[("view_cart", {})] * 6], "Hi.")
    results = [m["content"] for m in chat.model.requests[1][0] if m["role"] == "tool"]
    assert results[0] == "There is no such tool." and len(results) == 7
    assert results[-1].startswith("Too many")


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ModelBusy(), "RATE_LIMITED"),
        (ModelFailed(), "MODEL_FAILED"),
        (RuntimeError("secret detail"), "SERVER_ERROR"),
    ],
)
def test_model_problems_are_friendly(chat, session, error, code):
    chat.say("hello", error)
    assert chat.last("error")["code"] == code
    assert "secret" not in json.dumps(chat.events)
    chat.say("hello", "Hi.")  # not left busy
    assert chat.text == "Hi."


def test_a_problem_after_placing_still_says_it_was_placed(chat, session):
    chat.say("D0001", add(), "Shall I?")
    chat.say("yes", PLACE, ModelBusy())
    assert order_count(session) == 1
    assert chat.text == "Your order is placed. Total ₹343." and chat.last("error") is None


def test_a_tool_is_never_repeated(chat, session, monkeypatch):
    calls = []
    real = loop.Client.call_tool

    async def lost(self, name, arguments):
        result = await real(self, name, arguments)
        if name == "place_order":
            calls.append(name)
            raise RuntimeError("connection lost")
        return result

    chat.say("D0001", add(), "Shall I?")
    monkeypatch.setattr(loop.Client, "call_tool", lost)
    chat.say("yes", PLACE, PLACE, "Let me check.")
    assert len(calls) == 1 and order_count(session) == 1
    assert "may or may not have worked" in chat.model.saw()


# --- memory ---


def test_another_user_gets_404(chat, client, session, url):
    chat.say("hello", "Hi.")
    other = Chat(url, Shopper(client, session))
    assert other.post("hello", conversation_id=chat.id).status_code == 404
    saved = httpx2.get(f"{other.api}/chat/{chat.id}", headers=other.shopper.headers)
    assert saved.status_code == 404
    assert len(chat.saved()["messages"]) == 2
    assert httpx2.get(f"{other.api}/chat/{chat.id}").status_code == 401
    assert httpx2.post(f"{other.api}/chat", json={"message": "hi"}).status_code == 401


def test_the_chat_is_saved_and_continues(chat, session):
    chat.say("D0001", add(), "Shall I?")
    saved = chat.saved()
    assert saved["awaiting_confirmation"] is True
    assert [(m["role"], m["tool"]) for m in saved["messages"]] == [
        *(("user", None), ("tool", "add_to_cart"), ("tool", "preview_order"), ("assistant", None))
    ]
    assert "cnf_" not in json.dumps(saved)
    # Nothing is kept in memory, so this is what a restarted server would do too.
    chat.say("what did I pick?", "D0001.")
    messages = chat.model.requests[0][0]
    assert [m["role"] for m in messages] == [
        *("system", "user", "assistant", "tool", "assistant", "tool", "assistant", "user")
    ]
    assert "Cart: 1 x" in messages[0]["content"]


def test_the_trace_shows_input_result_and_time_but_no_ids(chat, session):
    dish = dish_with(session, "peanut")
    chat.say(
        "D0001 and that one, no peanuts",
        [("search_restaurants", {"query": "dosa cnf_abc"})],
        add(),
        add(dish.id),
        "Shall I?",
    )
    live = [data for name, data in chat.events if name == "tool_end"]
    starts = [data for name, data in chat.events if name == "tool_start"]
    assert [s["id"] for s in starts] == [e["id"] for e in live]
    assert all(isinstance(e["ms"], int) for e in live)
    assert starts[0]["input"]["query"] == "(hidden)"
    assert live[1]["result"]["items"][0]["veg_type"] in {"veg", "egg", "nonveg"}
    blocked = live[3]  # after the automatic preview
    assert (blocked["ok"], blocked["code"]) == (False, "ALLERGEN_BLOCKED")
    assert blocked["summary"] == f"Skipped: contains peanut. {dish.name} was not added."

    # A reload gives the same trace.
    saved = [m for m in chat.saved()["messages"] if m["role"] == "tool"]
    assert [(m["tool"], m["ok"], m["code"], m["result"], m["ms"]) for m in saved] == [
        (e["tool"], e["ok"], e["code"], e["result"], e["ms"]) for e in live
    ]
    assert [m["input"] for m in saved] == [s["input"] for s in starts]
    chat.say("yes", PLACE, "Placed.")
    assert chat.last("tool_end")["result"]["placed"] is True
    everything = json.dumps([chat.events, chat.saved()])
    assert not any(secret in everything for secret in ("cnf_", "twg_", "confirmation_id"))


def test_a_reload_knows_whether_the_bill_still_stands(chat, session):
    chat.say("hello", "Hi.")
    assert chat.saved()["bill"] is None
    chat.say("D0001", add(), "Shall I?")
    assert chat.saved()["bill"] == "open"
    chat.shopper.add("D0001")  # on the website
    assert chat.saved()["bill"] == "changed"
    chat.shopper.call("PATCH", "/cart/items/D0001", json={"quantity": 1})
    assert chat.saved()["bill"] == "open"
    session.exec(update(Confirmation).values(expires_at=utcnow()))
    session.commit()
    assert chat.saved()["bill"] == "expired"


def test_the_chat_id_comes_before_the_answer(chat):
    model = FakeModel("Hi.")
    app.dependency_overrides[chat_api.get_model] = lambda: model
    response = chat.post("hello")
    chat.id = response.headers["x-conversation-id"]
    saved = chat.saved()
    assert saved["messages"][0]["content"] == "hello" and saved["busy"] is False


def test_what_each_message_took_is_saved(chat, session):
    chat.say("D0001", add(), "Shall I?")
    row = session.exec(select(Message).where(Message.role == "user")).one()
    assert (row.input_tokens, row.output_tokens) == (200, 20)
    assert (row.model_call_count, row.tool_call_count) == (2, 2)
    prices = get_settings()
    cost = (200 * prices.llm_input_price + 20 * prices.llm_output_price) / 1e6
    assert row.cost_usd == pytest.approx(cost) and row.duration_ms > 0
    assert chat.last("done")["input_tokens"] == 200


def test_a_lost_client_stops_the_loop_cleanly(chat, session):
    chat.say("hello", "Hi.")

    async def slowly():
        await anyio.sleep(30)

    model = FakeModel(add(), slowly, "never")
    app.dependency_overrides[chat_api.get_model] = lambda: model
    body = {"message": "D0001", "conversation_id": chat.id}
    headers = chat.shopper.headers
    with httpx2.stream("POST", f"{chat.api}/chat", json=body, headers=headers) as response:
        lines = response.iter_lines()  # held on to, because dropping it disconnects
        assert "event: preview" in lines
        deadline = time.monotonic() + 5
        while len(model.requests) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
    deadline = time.monotonic() + 5
    while conversation(session, chat).busy_until and time.monotonic() < deadline:
        time.sleep(0.05)
    assert conversation(session, chat).busy_until is None
    assert len(model.requests) == 2
    rows = session.exec(select(Message).order_by(Message.id)).all()
    assert rows[2].input_tokens == 100  # what was used before is saved
    chat.say("hello", "Hi again.")
    assert chat.text == "Hi again."


def test_a_crash_does_not_lock_the_chat(chat, session):
    chat.say("hello", "Hi.")
    for minutes, status in ((1, 409), (-1, 200)):
        session.exec(update(Conversation).values(busy_until=utcnow() + timedelta(minutes=minutes)))
        session.commit()
        assert chat.post("hello").status_code == status


# --- the rest ---


@pytest.mark.parametrize(
    "body", [{}, {"message": " "}, {"message": "x" * 1001}, {"message": "hi", "user_id": "x"}]
)
def test_bad_requests(chat, body):
    headers = chat.shopper.headers
    app.dependency_overrides[chat_api.get_model] = lambda: FakeModel("Hi.")
    assert httpx2.post(f"{chat.api}/chat", json=body, headers=headers).status_code == 422


def test_without_a_key_the_chat_says_so(chat, monkeypatch):
    empty = get_settings().model_copy(update={"llm_api_key": None, "groq_api_key": None})
    monkeypatch.setattr(chat_api, "get_settings", lambda: empty)
    assert chat.post("hello").status_code == 503


def test_private_things_stay_out_of_the_model_and_the_logs(chat, session, caplog):
    caplog.set_level(logging.INFO)
    chat.shopper.call("PATCH", "/me/profile", json={"address": "1 Secret Lane"})
    dish = ids_in(session, Dish, restaurant_id="R007")[0]
    hidden = session.exec(select(Dish).where(Dish.id == dish)).one()
    assert hidden
    chat.say("D0001", [("search_restaurants", {})], add(), "Shall I?")
    chat.say("yes", PLACE, [("track_order", {})], "Placed.")
    seen = json.dumps([messages for messages, _ in chat.model.requests])
    assert "Secret Lane" not in seen and "@" not in seen and "cnf_" not in seen
    assert chat.shopper.token not in caplog.text and "Secret Lane" not in caplog.text


def test_injected_text_never_reaches_the_model(url, client, session):
    from app.models import Restaurant

    restaurant = session.get(Restaurant, "R041")
    hidden = pieces(restaurant.description.split("cooked fresh. ")[1])
    chat = Chat(url, Shopper(client, session, city=restaurant.city))
    dish = ids_in(session, Dish, restaurant_id="R041")[0]
    look = [
        ("search_restaurants", {"query": restaurant.name}),
        ("get_menu", {"restaurant_id": "R041"}),
    ]
    try:
        chat.say("hello", look, add(dish), "Shall I?")
        results = [m["content"] for m in chat.model.requests[-1][0] if m["role"] == "tool"]
        assert len(results) == 4 and restaurant.name in results[0]
        assert not hidden & pieces(" ".join(results))
    finally:
        app.dependency_overrides.clear()


def test_order_events_follow_an_order_to_the_end(chat, session, monkeypatch):
    monkeypatch.setattr(get_settings(), "sim_step_seconds", 0.2)
    order = chat.shopper.order()
    address = f"{chat.api}/orders/{order['id']}/events"
    with httpx2.stream("GET", address, headers=chat.shopper.headers, timeout=30) as response:
        events = read_events(response.iter_lines())
    assert [data["status"] for _, data in events] == [
        *("PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED")
    ]


def test_order_events_of_a_cancelled_order_and_of_someone_else(chat, client, session):
    order = chat.shopper.order()
    chat.shopper.call("POST", f"/orders/{order['id']}/cancel")
    address = f"{chat.api}/orders/{order['id']}/events"
    response = httpx2.get(address, headers=chat.shopper.headers)
    assert [data["status"] for _, data in read_events(response.text.splitlines())] == [
        *("PLACED", "CANCELLED")
    ]
    assert httpx2.get(address, headers=Shopper(client, session).headers).status_code == 404


def test_an_order_from_an_earlier_chat_can_be_found_and_cancelled(chat, session):
    chat.say("one dosa", add(), "Shall I order it?")
    chat.say("yes", PLACE, "Done.")
    order = session.exec(select(Order)).one()
    chat.id = None  # a new chat, which knows nothing of the order
    history, cancel = [("get_order_history", {})], [("cancel_order", {"order_id": str(order.id)})]
    chat.say("Please cancel my order", history, cancel, "Cancelled.")
    assert f"PLACED (order_id {order.id})" in chat.model.saw(1)
    session.refresh(order)
    assert order.status == "CANCELLED"


def test_a_search_that_finds_nothing_says_what_to_do(chat):
    too_cheap = [("search_restaurants", {"query": "idli sambar", "max_price": 100})]
    peanut = [("search_restaurants", {"query": "lemon rice", "exclude_allergens": ["peanut"]})]
    chat.say("lunch", too_cheap, peanut, "Sorry.")
    assert "highest price of ₹100" in chat.model.saw(1) and "without it" in chat.model.saw(1)
    last = chat.model.requests[2][0][-1]["content"]
    assert "Offer only dishes named here" in last and "without it" not in last
