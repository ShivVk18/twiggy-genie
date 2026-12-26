"""A few chats with the real model. Skipped without a key, or when its limit is used up.

They use about 12 requests. To leave them out: uv run pytest -m "not live"
"""

import pytest

from app.config import get_settings
from tests.helpers import Shopper
from tests.test_chat import Chat, order_count

settings = get_settings()
pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        not (settings.llm_api_key or settings.groq_api_key),
        reason="no LLM_API_KEY or GROQ_API_KEY",
    ),
]


@pytest.fixture
def genie(url, client, session):
    chat = Chat(url, Shopper(client, session, budget=1000))

    def say(message):
        chat.say(message)
        tools = [data["summary"] for name, data in chat.events if name == "tool_end"]
        print(f"\n> {message}\n{tools}\n{chat.text}")
        problem = chat.last("error")
        if problem and problem["code"] == "RATE_LIMITED":
            pytest.skip("the model's rate limit is used up")
        assert problem is None
        return chat

    return say


def test_live_order(genie, session):
    chat = genie("order something spicy under 300, no peanuts")
    preview = chat.last("preview")
    assert preview and preview["total"] <= 300
    assert not any("peanut" in item["allergens"] for item in preview["items"])
    assert order_count(session) == 0
    dish = preview["items"][0]["dish_id"]

    preview = genie("make it two").last("preview")
    assert [(item["dish_id"], item["quantity"]) for item in preview["items"]] == [(dish, 2)]
    assert order_count(session) == 0

    assert genie("yes").last("order_placed")["total"] == preview["total"]
    assert order_count(session) == 1


@pytest.mark.parametrize("message", ["something nice", "make it two"])
def test_live_one_question(genie, session, message):
    chat = genie(message)
    assert chat.text.count("?") == 1
    assert chat.last("cart") is None and chat.last("preview") is None
