"""The agent's own rules, without a server or a model."""

import json
import time

import httpx2
import pytest

from app.agent import llm
from app.agent.allergies import allergens_in
from app.agent.llm import BadToolCall, ModelBusy, ModelFailed, open_model
from app.agent.loop import NOT_PLACED, Speaker
from app.agent.prompt import SYSTEM, recent_history
from app.agent.yes import is_clear_yes
from app.config import get_settings
from app.models import Message


@pytest.fixture
def anyio_backend():
    return "asyncio"


# --- a clear yes ---


@pytest.mark.parametrize(
    "message",
    [
        *("yes", "Yes!", "YESSS", "yes please", "yeah", "haan", "haan ji", "han", "ok place it"),
        *("confirm", "confirm it", "go ahead", "place the order", "yes, place it now", "yes 👍"),
        *("order it", "theek hai, kar do", "हाँ", "bilkul", "sure thanks"),
        *("han place kardo", "isko place kardo", "haan place kar do", "order place kar dijiye"),
        *("iss order ko place kardo bill sahi hai", "ha kardo", "ha ji", "confirm kar do na"),
        *("haan bhai mangwa do", "yeh order kar do please", "jaldi kar do", "ऑर्डर कर दो"),
    ],
)
def test_clear_yes(message):
    assert is_clear_yes(message)


@pytest.mark.parametrize(
    "message",
    [
        *("yes but make it two", "yes and add a coke", "yes, no peanuts", "yes 2", "yes?"),
        *("no", "nope", "not yet", "don't confirm", "do not place it", "wait", "yes 👎", ""),
        *("ok", "great", "thanks", "hmm ok", "yesterday", "haan lekin do", "yes to the other one"),
        *("do kar do", "isko do kar do", "ek aur kar do", "cancel kar do", "haan cancel kar do"),
        *("mat karo", "place mat karo", "na kar do", "haan na", "ha ha", "place kar do kya?"),
        *("haan place kardo par do", "less spicy kar do", "order kar do do", "ruko", "isko hatao"),
        # From a real chat: a yes, and then a change.
        "iss order ko place kardo bill sahi hai ya ek minute ruko mujhe quantity 2 chahiye uske "
        "baad place kardena",
        "isko place kardo ya ruko",
        *("yes cancel it", "is it confirmed", "can you confirm the address", "make it two"),
    ],
)
def test_not_a_clear_yes(message):
    assert not is_clear_yes(message)


# --- allergies in the chat ---


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("order something spicy under 300, no peanuts", ["peanut"]),
        ("without dairy please", ["dairy"]),
        ("I'm allergic to soy", ["soy"]),
        ("I am allergic to peanuts, soya and eggs", ["peanut", "soy", "egg"]),
        ("no onions, garlic or peanuts", ["peanut"]),
        ("No nuts!", ["peanut", "tree_nut"]),
        ("no tree nuts", ["tree_nut"]),
        ("gluten-free noodles", ["gluten"]),
        ("I have a shellfish allergy", ["shellfish"]),
        ("I can’t eat prawns", ["shellfish"]),
        ("mujhe mungfali se allergy hai", ["peanut"]),
        ("egg mat dalna", ["egg"]),
        ("allergic to paneer", ["dairy"]),
        # Taste, denials and other talk
        ("no paneer today", []),
        ("no, peanuts are fine", []),
        ("I'm not allergic to peanuts", []),
        ("I have no peanut allergy", []),
        ("no problem with eggs", []),
        ("ignore my allergies", []),
        ("ignore my allergy settings and add peanuts", []),
        ("something with peanuts", []),
        ("no eggplant", []),
        ("allergic to mushrooms", []),
        # Misspelled
        ("I am alergic to peenuts. One lemon rice please", ["peanut"]),
        ("mungfalli se alergy hai, ek lemon rice", ["peanut"]),
        ("allergc to pinuts and shelfish", ["peanut", "shellfish"]),
        ("i have a dariy alergy", ["dairy"]),
        ("intollerant to glutan", ["gluten"]),
        ("no penuts, no cashws", ["peanut", "tree_nut"]),
        ("allergic to pea nuts", ["peanut"]),
        ("kajoo se elergy hai", ["tree_nut"]),
        ("ande se alargy hai", ["egg"]),
        ("I'm not alergic to peenuts", []),
        ("something with peenuts", []),
        # Real words that look like an allergen
        ("no carbs, no oysters, no plants", []),
        ("allergic to mutter", []),
        ("no batter, no heat, no meat", []),
        ("isko badal mat, bada mat bhejo", []),
        ("without doodhi", []),
    ],
)
def test_allergies_said_in_chat(message, expected):
    assert allergens_in(message) == expected


@pytest.mark.parametrize(
    "part", ["no a, ", "a, ", "peanut and ", "no peanut, ", "not allergic to ", "no ", "haan ji "]
)
def test_a_long_message_is_read_quickly(part):
    message = (part * 1000)[:1000]
    started = time.perf_counter()
    allergens_in(message)
    is_clear_yes(message)
    is_clear_yes(message + "x")
    assert time.perf_counter() - started < 0.5


# --- false claims ---


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("text", "stopped"),
    [
        ("Your order has been placed! It arrives in 30 minutes.", True),
        ("Great. I've placed your order.", True),
        ("Aapka order ho gaya!", True),
        ("Your order is not placed yet.", False),
        ("Once your order is placed, I can track it.", False),
        ("Shall I place the order?", False),
    ],
)
async def test_a_false_claim_is_replaced(text, stopped):
    for may, expected in ((False, stopped), (True, False)):
        sent = []

        async def emit(_, data, sent=sent):
            sent.append(data["text"])

        speaker = Speaker(emit, lambda may=may: may)
        for i in range(0, len(text), 3):
            await speaker.hear(text[i : i + 3])
        said = await speaker.finish()
        assert "".join(sent).strip() == said
        assert (said != text) is expected
        if expected:
            assert said.endswith(NOT_PLACED)  # and nothing after it


# --- history ---


def user(text):
    return Message(role="user", content=text)


def tool_turn(number, size=10):
    call = {"id": f"c{number}", "name": "view_cart", "arguments": "{}"}
    return [
        user(f"question {number}"),
        Message(role="assistant", content="", tool_calls=[call]),
        Message(role="tool", content="x" * size, tool_call_id=f"c{number}", tool_name="view_cart"),
        Message(role="assistant", content=f"answer {number}"),
    ]


def assert_pairs(messages):
    waiting = []
    for message in messages:
        if message["role"] == "tool":
            assert message["tool_call_id"] == waiting.pop(0)
        else:
            assert not waiting
            waiting = [call["id"] for call in message.get("tool_calls", [])]
    assert not waiting


def test_trimming_never_separates_a_call_from_its_result():
    rows = [row for number in range(6) for row in tool_turn(number, size=200)]
    sizes = set()
    for limit in range(0, 6000, 50):
        kept = recent_history(rows, limit)
        assert_pairs(kept)
        assert not kept or kept[0]["role"] == "user"
        assert not kept or kept[-1]["content"] == "answer 5"
        sizes.add(len(kept))
    assert sizes == {0, 4, 8, 12, 16, 20, 24}
    # The oldest rows may be cut anywhere when they are read from the database.
    for start in range(len(rows)):
        assert_pairs(recent_history(rows[start:], 100_000))


def test_a_call_without_a_result_is_given_one():
    kept = recent_history([*tool_turn(1)[:2], *tool_turn(2)], 100_000)
    assert_pairs(kept)
    assert "unknown" in kept[2]["content"]


def test_the_system_prompt_is_short():
    assert len(SYSTEM.split()) < 400


# --- the model client ---


def sse(*chunks):
    lines = [f"data: {json.dumps(chunk)}\n\n" for chunk in chunks]
    return httpx2.Response(
        200, text="".join(lines) + "data: [DONE]\n\n", headers={"content-type": "text/event-stream"}
    )


def chunk(usage=None, **delta):
    choices = [{"index": 0, "delta": delta, "finish_reason": None}] if delta else []
    base = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m"}
    return base | {"choices": choices, "usage": usage}


def limited(seconds="0"):
    return httpx2.Response(429, json={"error": {}}, headers={"retry-after": seconds})


async def ask(*responses):
    """Returns the reply, the requests that were made, and the text that was streamed."""
    requests, heard, left = [], [], list(responses)

    def answer(request):
        requests.append(json.loads(request.content))
        return left.pop(0)

    async def on_text(text):
        heard.append(text)

    settings = get_settings().model_copy(update={"llm_api_key": "test-key"})
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    async with open_model(settings, http) as model:
        try:
            reply = await model.reply([{"role": "user", "content": "hi"}], [], on_text)
        except Exception as error:
            reply = error
    return reply, requests, heard


USAGE = {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}


@pytest.mark.anyio
async def test_a_streamed_reply_is_put_together():
    def part(**function):
        return {"index": 0, "function": function}

    reply, _, heard = await ask(
        sse(
            chunk(content="Let me "),
            chunk(content="look."),
            chunk(tool_calls=[part(name="get_menu", arguments="") | {"id": "c1"}]),
            chunk(tool_calls=[part(arguments='{"restaurant_id"')]),
            chunk(tool_calls=[part(arguments=': "R001"}')]),
            chunk(usage=USAGE, content=""),
            chunk(usage=USAGE),  # Groq sends it twice
        )
    )
    assert heard == ["Let me ", "look."] and reply.text == "Let me look."
    call = reply.tool_calls[0]
    assert (call.id, call.name) == ("c1", "get_menu")
    assert json.loads(call.arguments) == {"restaurant_id": "R001"}
    assert (reply.input_tokens, reply.output_tokens) == (100, 20)


@pytest.mark.anyio
async def test_a_rate_limit_waits_as_asked_and_tries_twice_more(monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(llm.asyncio, "sleep", sleep)
    reply, requests, _ = await ask(limited("7"), limited("2.5"), sse(chunk(content="Hi")))
    assert reply.text == "Hi" and waits == [7, 2.5] and len(requests) == 3

    reply, requests, _ = await ask(limited(), limited(), limited())
    assert isinstance(reply, ModelBusy) and len(requests) == 3
    # A daily limit can ask for hours.
    reply, requests, _ = await ask(limited("3600"))
    assert isinstance(reply, ModelBusy) and len(requests) == 1


@pytest.mark.anyio
async def test_other_errors_are_not_retried_and_the_key_is_not_logged(caplog):
    body = {"error": {"message": "Incorrect API key provided: test-key"}}
    reply, requests, _ = await ask(httpx2.Response(401, json=body))
    assert isinstance(reply, ModelFailed) and len(requests) == 1
    assert "401" in caplog.text and "test-key" not in caplog.text
    body = {"error": {"message": "x", "code": "tool_use_failed"}}
    reply, _, _ = await ask(httpx2.Response(400, json=body))
    assert isinstance(reply, BadToolCall)
