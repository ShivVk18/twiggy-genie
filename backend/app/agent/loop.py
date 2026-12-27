"""Genie answers one message: ask the model, run the tools it wants, repeat until it answers.

Everything that must be right is decided here and not by the model: when an order may be placed,
which confirmation is used, and which allergens are avoided.
"""

import json
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

import anyio
import anyio.to_thread
import httpx2
from jsonschema import Draft202012Validator
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlmodel import Session

from app.agent import store
from app.agent.llm import BadToolCall, Model, ModelBusy, ModelFailed, Reply, ToolCall
from app.agent.prompt import as_model_message, recent_history, system_prompt
from app.agent.tools import (
    CHANGES_CART,
    GROUP_TOOL,
    GROUP_TOOL_FOR_MODEL,
    HIDDEN_INPUTS,
    MOST_SEARCH_RESULTS,
    bill_line,
    end_summary,
    failed_summary,
    for_model,
    result_text,
    start_summary,
    upcoming_line,
    without_secrets,
)
from app.agent.yes import is_clear_yes
from app.config import get_settings
from app.db import engine
from app.models import Conversation, Message, User, utcnow
from app.services import groups, orders, schedule

logger = logging.getLogger(__name__)

MOST_MODEL_CALLS = 8
MOST_TOOLS_AT_ONCE = 5
MOST_UPCOMING = 5  # scheduled orders the model is told about
PREVIEWS = {"preview_order", "preview_new_time"}

# Only a name: see connect(). It has a port because /mcp allows localhost only with one.
IN_APP_URL = "http://localhost:8000/mcp"

STUCK = "Sorry, I could not work that out. Could you say it in a different way?"
BUSY = "I am getting a lot of requests right now. Please try again in a minute."
FAILED = "Sorry, something went wrong on my side. Please try again."
OFFER = 'I will avoid {} in this chat. Say "save my allergies" to keep that for next time.'
NOT_PLACED = 'Your order is not placed yet. If the bill is right, say "yes" to place it.'
STUCK_WITH_BILL = f"Sorry, I could not work that out. {NOT_PLACED}"

Emit = Callable[[str, dict], Awaitable[None]]


class Stuck(Exception):
    """The model keeps making the same kind of mistake."""


@dataclass
class Result:
    ok: bool
    text: str  # for the model
    summary: str  # for the user
    data: dict[str, Any] | None = None
    code: str | None = None  # of one of our own errors
    # Set when the tool ran, for the trace.
    input: dict[str, Any] | None = None
    ms: int | None = None

    @property
    def shown(self) -> dict[str, Any] | None:
        if self.input is None:
            return None
        if self.ok:
            return without_secrets(self.data)
        return {"code": self.code, "message": self.summary}


@asynccontextmanager
async def connect(app: Any, token: str) -> AsyncIterator[Client]:
    """Our own /mcp, as this user. The requests go straight to the app, without the network, so
    this works on any port and behind any proxy. Everything else is as for an outside client.
    """
    async with (
        httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        ) as http,
        Client(streamable_http_client(IN_APP_URL, http_client=http)) as client,
    ):
        yield client


_CLAIM = re.compile(
    r"\border(?:'s| is| has been| was)?(?: now| already| successfully)* "
    r"(?:placed|confirmed|scheduled|booked)\b"
    r"|\bi(?:'ve| have)?(?: just| now)? (?:placed|ordered|scheduled|booked)\b"
    r"|\border (?:place )?(?:ho ga?ya|kar diya)\b"
)
# With a bill for later, "yes, now" is not a yes to that bill.
_RIGHT_AWAY = re.compile(r"\b(?:now|abhi|jaldi)\b|अभी")
_NO_CLAIM = re.compile(r"\b(?:not|once|after|when|if|before|until|will|nahi|yet)\b|n't|\?")


class Speaker:
    """Sends the model's text on, a sentence at a time.

    When one says that an order was placed, and none was, it is replaced and the rest is dropped:
    "It will arrive in 30 minutes" would be just as wrong.
    """

    def __init__(self, emit: Emit, may_say_placed: Callable[[], bool]) -> None:
        self._emit = emit
        self._may_say_placed = may_say_placed
        self._waiting = ""
        self._stopped = False
        self.said = ""

    async def hear(self, text: str) -> None:
        self._waiting += text
        *sentences, self._waiting = re.split(r"(?<=[.!?\n।])(?=\s)", self._waiting)
        for sentence in sentences:
            await self._say(sentence)

    async def finish(self) -> str:
        await self._say(self._waiting)
        self._waiting = ""
        return self.said.strip()

    async def _say(self, sentence: str) -> None:
        if not sentence or self._stopped:
            return
        plain = sentence.lower().replace("’", "'")
        if _CLAIM.search(plain) and not _NO_CLAIM.search(plain) and not self._may_say_placed():
            logger.warning("Stopped a false claim that an order was placed")
            space = sentence[: len(sentence) - len(sentence.lstrip())]
            sentence = space + NOT_PLACED
            self._stopped = True
        self.said += sentence
        await self._emit("text", {"text": sentence})


async def _db(function: Callable, *args: Any, **kwargs: Any) -> Any:
    """Our database code blocks, so run it in a thread, each time with its own session."""

    def run() -> Any:
        with Session(engine, expire_on_commit=False) as session:
            return function(session, *args, **kwargs)

    return await anyio.to_thread.run_sync(run)


class Answer:
    """The answer to one user message."""

    def __init__(
        self,
        user: User,
        chat: Conversation,
        message: Message,
        confirm: bool,
        model: Model,
        emit: Emit,
        deliver_at: str | None = None,
    ) -> None:
        self.user = user
        self.chat = chat
        self.message = message
        self.model = model
        self.emit = emit
        self.confirm = confirm
        self.chosen_time = deliver_at  # with the button on the bill, and not in words
        # The time this message asks for has to reach a bill, whatever the model does.
        self.wants_time = schedule.asks_for_later(message.content)
        self.said_yes = confirm or is_clear_yes(message.content)
        self.may_order = (
            self.said_yes
            and chat.pending_confirmation_id is not None
            and message.id > chat.preview_message_id
        )
        self.avoid = chat.extra_allergens
        self.unsaved = [name for name in self.avoid if name not in user.allergens]
        self.cart: dict[str, Any] = {"items": []}
        self.needs_preview = False
        self.placed: dict[str, Any] | None = None
        self.ordered_before = False
        self.saw_orders = False
        self.hosts_group = False
        self.group_answer: str | None = None
        self.upcoming: list[dict[str, Any]] = []
        self.moving = False  # showed a bill for a new time, and nothing has moved yet
        self.user_words: list[str] = [message.content]
        self.mistakes: set[str] = set()
        self.messages: list[dict] = []
        self.reply_id: int | None = None  # the last text, which can be read aloud
        self.model_calls = self.tool_calls = self.input_tokens = self.output_tokens = 0

    async def run(self, app: Any, token: str) -> None:
        started = time.monotonic()
        finished = False
        try:
            await self._answer(app, token)
            finished = True
        finally:
            # Also when the client has gone away: the chat must not stay busy.
            with anyio.CancelScope(shield=True):
                settings = get_settings()
                usage = {
                    "input_tokens": self.input_tokens,
                    "output_tokens": self.output_tokens,
                    "cost_usd": (
                        self.input_tokens * settings.llm_input_price
                        + self.output_tokens * settings.llm_output_price
                    )
                    / 1_000_000,
                    "model_call_count": self.model_calls,
                    "tool_call_count": self.tool_calls,
                    "duration_ms": round((time.monotonic() - started) * 1000),
                }
                awaiting = await _db(store.finish_message, self.chat.id, self.message.id, **usage)
        if finished:
            await self.emit(
                "done",
                {
                    "conversation_id": str(self.chat.id),
                    "message_id": self.message.id,
                    "reply_id": self.reply_id,
                    "awaiting_confirmation": awaiting,
                    **usage,
                    # Part of duration_ms, but not the agent's own time.
                    "rate_limit_wait_ms": round(getattr(self.model, "waited_seconds", 0) * 1000),
                },
            )

    async def _answer(self, app: Any, token: str) -> None:
        try:
            async with connect(app, token) as mcp:
                self.mcp = mcp
                # Handled inside, because leaving the client would wrap the error in a group.
                try:
                    await self._loop()
                except Stuck:
                    await self._say(self._placed_line() or self._no_answer())
                except ModelBusy:
                    await self._problem("RATE_LIMITED", BUSY)
                except ModelFailed:
                    await self._problem("MODEL_FAILED", FAILED)
        except Exception:
            logger.exception("Could not answer message %s", self.message.id)
            await self._problem("SERVER_ERROR", FAILED)

    async def _loop(self) -> None:
        self.tools = {tool.name: tool for tool in (await self.mcp.list_tools()).tools}
        cart = await self.mcp.call_tool("view_cart", {})
        if cart.is_error:
            raise RuntimeError("view_cart failed")
        self.cart = cart.structured_content
        self.ordered_before = await _db(store.has_ordered, self.chat.id)
        self.hosts_group = await _db(groups.hosting, self.user) is not None
        if self.chosen_time:
            await self._bill_for(self.chosen_time)
            return
        if self.may_order and not self.confirm and _RIGHT_AWAY.search(self.message.content.lower()):
            bill = await _db(orders.pending_bill, self.chat.pending_confirmation_id)
            self.may_order = bill is not None and bill.deliver_at is None
        coming = await _db(orders.upcoming_orders, self.user)
        self.upcoming = [order.model_dump(mode="json") for order in coming][:MOST_UPCOMING]
        rows = await _db(store.recent_messages, self.chat.id)
        self.user_words += [row.content for row in rows if row.role == "user"]
        offer = [] if self.chat.allergy_offer_made else self.unsaved
        self.messages = [
            {
                "role": "system",
                "content": system_prompt(
                    self.user,
                    self.chat,
                    self.cart,
                    self.message.content,
                    self.may_order,
                    self.hosts_group,
                    schedule.in_words(self._time) if self._time else None,
                    [upcoming_line(order | {"order_id": order["id"]}) for order in self.upcoming],
                ),
            },
            *recent_history([row for row in rows if row.id < self.message.id]),
            as_model_message(self.message),
        ]

        while self.model_calls < MOST_MODEL_CALLS:
            try:
                reply, text = await self._ask()
            except BadToolCall:
                self._mistake("provider")
                self.messages.append(
                    {
                        "role": "system",
                        "content": "Your last tool call was not valid. Use only the tools listed, "
                        "with valid JSON. Or answer the user.",
                    }
                )
                continue
            if not reply.tool_calls:
                await self._last_words(text, offer)
                return
            if self.model_calls == MOST_MODEL_CALLS:
                break  # nobody would read the results, so do not start anything
            await self._use_tools(text, reply.tool_calls)
            if self.group_answer and not self.needs_preview:
                return  # code has answered, and the model could add nothing to it
        raise Stuck

    async def _ask(self) -> tuple[Reply, str]:
        await _db(store.stay_busy, self.chat.id)
        self.model_calls += 1
        speaker = Speaker(self.emit, self._may_say_placed)
        reply = await self.model.reply(self.messages, self._tools_for_model(), speaker.hear)
        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens
        return reply, await speaker.finish()

    def _tools_for_model(self) -> list[dict]:
        hidden = set()
        if not self.may_order:
            hidden.add("place_order")
        if not self.unsaved:
            hidden.add("save_allergies")
        tools = [for_model(tool) for name, tool in self.tools.items() if name not in hidden]
        return [*tools, GROUP_TOOL_FOR_MODEL] if self.hosts_group else tools

    def _may_say_placed(self) -> bool:
        if self.placed:
            return True
        if self.moving:
            return False
        # It may speak of an earlier order, but not while another one is being prepared.
        earlier = self.ordered_before or bool(self.upcoming)
        return self.saw_orders or (earlier and not self.cart["items"])

    @property
    def _time(self) -> datetime | None:
        """The delivery time of the cart's last bill, until it has passed."""
        chosen = self.chat.deliver_at
        return chosen if chosen and chosen > utcnow() else None

    async def _bill_for(self, deliver_at: str) -> None:
        """From "Now / Schedule" on the bill. Everything is known, so no model is needed."""
        preview = await self._preview(deliver_at)
        await self._say(self._ask_for_yes(preview) if preview.ok else preview.summary)

    @staticmethod
    def _ask_for_yes(preview: Result) -> str:
        line = re.sub(r" \([DR]\d+\)", "", bill_line(preview.data))  # ids are for the model
        return f"Your order: {line} Shall I place it?"

    async def _last_words(self, text: str, offer: list[str]) -> None:
        if text:
            await self._save(Message(role="assistant", content=text))
        if self.needs_preview and self.cart["items"]:
            # The model left out the time that was asked for. Then code reads it in the message.
            preview = await self._preview(self.message.content if self.wants_time else None)
            line = self._ask_for_yes(preview) if preview.ok else preview.summary
            asked = "?" in text and preview.code == "SCHEDULE_UNCLEAR"  # by the model already
            if not asked and (preview.ok or not text or self.wants_time or self._time):
                await self._say(line if not text else f"\n\n{line}")
        elif not text:
            await self._say(self._placed_line() or self._no_answer())
        if offer:
            # From code, because the model sometimes leaves it out.
            names = " and ".join(name.replace("_", " ") for name in offer)
            await self._say(f"\n\n{OFFER.format(names)}")
            await _db(store.offer_made, self.chat.id)

    # --- tools ---

    async def _use_tools(self, text: str, calls: list[ToolCall]) -> None:
        for call in calls:
            call.id = call.id or f"call_{uuid4().hex}"
        saved_calls = [
            {"id": call.id, "name": call.name, "arguments": self._clean(call)} for call in calls
        ]
        await self._save(Message(role="assistant", content=text, tool_calls=saved_calls))
        removed = False
        for number, call in enumerate(calls):
            if number < MOST_TOOLS_AT_ONCE:
                result, arguments = await self._use_tool(call)
            else:
                arguments = {}
                result = Result(False, "Too many tools at once. Not run.", "Skipped.")
            await self._save_result(call.id, call.name, result)
            if result.ok and call.name in CHANGES_CART:
                removed = call.name == "clear_cart" or arguments.get("quantity") == 0
        if self.group_answer:
            await self.emit(
                "text", {"text": f"\n\n{self.group_answer}" if text else self.group_answer}
            )
            await self._save(
                Message(role="assistant", content=self.group_answer, tool_name=GROUP_TOOL)
            )
        # Made here to save a model call. After a removal the model may still be adding the
        # other half of a swap, so then it waits for the end.
        # With a time in the message it waits too: a bill for right away would be the wrong one.
        if self.needs_preview and self.cart["items"] and not removed and not self.wants_time:
            await self._preview()

    @staticmethod
    def _clean(call: ToolCall) -> str:
        """Its arguments for the next request, where broken JSON would be refused."""
        try:
            arguments = json.loads(call.arguments or "{}")
        except ValueError:
            return "{}"
        if not isinstance(arguments, dict):
            return "{}"
        hidden = HIDDEN_INPUTS.get(call.name, set())
        return json.dumps(
            {k: v for k, v in arguments.items() if k not in hidden}, ensure_ascii=False
        )

    def _mistake(self, what: str) -> None:
        """The first is explained to the model. The second ends the answer."""
        if what in self.mistakes:
            raise Stuck
        self.mistakes.add(what)

    async def _use_tool(self, call: ToolCall) -> tuple[Result, dict]:
        if call.name == GROUP_TOOL and self.hosts_group:
            only_missing = json.loads(self._clean(call)).get("only_missing") is True
            self.group_answer = await _db(groups.spoken_status, self.user, only_missing)
            return Result(True, "The user was shown the answer.", "Your group order."), {}
        tool = self.tools.get(call.name)
        if tool is None:
            return Result(False, "There is no such tool.", "That did not work."), {}
        arguments, problem = self._read_arguments(call)
        if problem:
            try:
                self._mistake(call.name)
            except Stuck:
                # Saved first, so that this call is not left without a result.
                await self._save_result(
                    call.id, call.name, Result(False, problem, "That did not work.")
                )
                raise
            return Result(False, f"Wrong input: {problem}. Correct it.", "That did not work."), {}

        if call.name == "place_order":
            confirmation = None
            if self.may_order:
                self.may_order = False  # one yes, one try
                confirmation = await _db(store.take_confirmation, self.chat.id, self.message.id)
            if confirmation is None:
                logger.info("Order gate: refused in chat %s", self.chat.id)
                text = (
                    "NOT PLACED. The user must first see a preview and then say a clear yes in a "
                    "new message. Show the preview, ask, and wait."
                )
                return Result(False, text, "Waiting for your yes."), arguments
            arguments = {"confirmation_id": confirmation}
        elif call.name == "add_to_cart":
            arguments["exclude_allergens"] = self.avoid
        elif call.name in PREVIEWS:
            wanted = arguments.get("deliver_at")
            self.wants_time = False if wanted else self.wants_time
            if wanted and schedule.says_which_half(wanted):
                if not any(map(schedule.says_which_half, self.user_words)):
                    # "8 baje" became "8 pm" on the way. The model must not choose.
                    self.needs_preview = False
                    text = (
                        "SCHEDULE_UNCLEAR: the user did not say morning or evening. Ask them which "
                        "one, and do not choose."
                    )
                    return Result(False, text, "Morning or evening?"), arguments
            if call.name == "preview_order" and not wanted:
                if self.wants_time:  # left out by the model, so code reads it in the message
                    self.wants_time = False
                    arguments["deliver_at"] = self.message.content
                elif self._time:
                    arguments["deliver_at"] = self._time.isoformat()
        elif call.name == "save_allergies":
            if not self.unsaved:
                return Result(False, "There is nothing to save.", "Nothing to save."), arguments
            arguments = {"allergens": self.unsaved}
        elif call.name == "search_restaurants":
            wanted = arguments.get("exclude_allergens") or []
            arguments["exclude_allergens"] = list(dict.fromkeys([*wanted, *self.avoid]))
            limit = arguments.get("limit", MOST_SEARCH_RESULTS)
            arguments["limit"] = min(limit, MOST_SEARCH_RESULTS)
        return await self._run(call.name, arguments), arguments

    def _read_arguments(self, call: ToolCall) -> tuple[dict, str | None]:
        try:
            arguments = json.loads(call.arguments or "{}")
        except ValueError:
            return {}, "the arguments are not valid JSON"
        if not isinstance(arguments, dict):
            return {}, "the arguments must be a JSON object"
        hidden = HIDDEN_INPUTS.get(call.name, set())
        # Null means "not used", and an input we fill in ourselves is not the model's to choose.
        arguments = {k: v for k, v in arguments.items() if v is not None and k not in hidden}
        if call.name == "search_restaurants" and arguments.get("city") == self.user.city:
            del arguments["city"]  # models often add it, and it changes nothing
        schema = dict(self.tools[call.name].input_schema)
        schema["required"] = [name for name in schema.get("required", []) if name not in hidden]
        error = next(Draft202012Validator(schema).iter_errors(arguments), None)
        if error is None:
            return arguments, None
        field = ".".join(map(str, error.path))
        return {}, f"{field}: {error.message}"[:300] if field else error.message[:300]

    async def _run(self, name: str, arguments: dict) -> Result:
        """One tool call, never repeated: after a failure it may still have changed something."""
        self.tool_calls += 1
        call = {"id": f"t{self.message.id}_{self.tool_calls}", "tool": name}
        given = without_secrets(arguments)
        await self.emit(
            "tool_start", {**call, "input": given, "summary": start_summary(name, given)}
        )
        started = time.monotonic()
        # Once started it finishes, even if the client goes away, so our records stay true.
        with anyio.CancelScope(shield=True):
            try:
                answer = await self.mcp.call_tool(name, arguments)
            except Exception:
                logger.exception("Tool %s gave no answer", name)
                text = (
                    "No answer, so it may or may not have worked. Check view_cart or track_order."
                )
                result = Result(False, text, "No answer. It may or may not have worked.")
                if name in CHANGES_CART:
                    await self._cart_changed(self.cart)
            else:
                if answer.is_error:
                    text = answer.content[0].text.removeprefix(f"Error executing tool {name}: ")
                    result = Result(False, text, "That did not work.")
                    code, _, message = text.partition(": ")
                    if code.isupper():  # one of ours
                        result.code = code
                        result.summary = failed_summary(name, code, message.split(". ")[0])
                else:
                    data = answer.structured_content
                    result = Result(
                        True,
                        result_text(name, data, self.avoid),
                        end_summary(name, given, data),
                        data,
                    )
                await self._after(name, result, arguments.get("confirmation_id"))
        result.input = given
        result.ms = round((time.monotonic() - started) * 1000)
        await self.emit(
            "tool_end",
            {
                **call,
                "ok": result.ok,
                "code": result.code,
                "summary": result.summary,
                "result": result.shown,
                "ms": result.ms,
            },
        )
        if result.ok:
            await self._show(name, result.data)
        return result

    async def _keep_time(self, deliver_at: str | None) -> None:
        self.chat.deliver_at = datetime.fromisoformat(deliver_at) if deliver_at else None
        await _db(store.keep_time, self.chat.id, self.chat.deliver_at)

    async def _after(self, name: str, result: Result, confirmation: str | None) -> None:
        """Keep the order gate in step with what just happened."""
        data = result.data
        moves = False
        if name == "place_order" and not result.ok:
            bill = await _db(orders.pending_bill, confirmation) if confirmation else None
            moves = bill is not None and bill.replaces_order_id is not None
        if name in CHANGES_CART and result.ok:
            await self._cart_changed(data)
            if name == "clear_cart":
                await self._keep_time(None)
        elif name == "view_cart" and result.ok:
            self.cart = data
        elif name in PREVIEWS:
            self.needs_preview = False
            self.may_order = False
            unsafe = [
                item
                for item in (data["items"] if result.ok else [])
                if set(item["allergens"]) & set(self.avoid)
            ]
            if unsafe:
                names = ", ".join(f"{item['name']} ({item['dish_id']})" for item in unsafe)
                result.ok = False
                result.text = (
                    f"ALLERGEN_BLOCKED: the user asked to avoid {', '.join(self.avoid)}, and the "
                    f"cart has {names}. Take it out with update_cart_item, quantity 0."
                )
                result.summary = f"Cannot order {names}: it has something you avoid."
                result.code = "ALLERGEN_BLOCKED"
            if result.ok:
                self.moving = name == "preview_new_time"
                if not self.moving:
                    self.cart = data
                    await self._keep_time(data["deliver_at"])
                await _db(
                    store.save_preview, self.chat.id, data["confirmation_id"], self.message.id
                )
            else:
                await _db(store.drop_preview, self.chat.id)
        elif name == "place_order":
            if not result.ok:
                # The bill changed or ran out: show a new one. Not the cart's, if it was a bill
                # for moving a scheduled order.
                self.needs_preview = not moves
            elif data["placed"]:
                self.placed = data
                if not data["replaced_order_id"]:
                    self.cart = {"items": []}
                    await self._keep_time(None)
            else:
                await _db(
                    store.save_preview, self.chat.id, data["next_confirmation_id"], self.message.id
                )
        elif name in {"track_order", "cancel_order", "get_order_history"}:
            self.saw_orders = True
        elif name == "save_allergies" and result.ok:
            self.unsaved = []

    async def _cart_changed(self, cart: dict) -> None:
        self.cart = cart
        self.needs_preview = True
        self.may_order = False
        await _db(store.drop_preview, self.chat.id)

    async def _show(self, name: str, data: dict) -> None:
        if name in CHANGES_CART or name == "view_cart":
            await self.emit("cart", data)
        elif name in PREVIEWS:
            # Without the id: only our code may use it.
            await self.emit("preview", {k: v for k, v in data.items() if k != "confirmation_id"})
        elif name == "place_order" and data["placed"]:
            await self.emit(
                "order_placed",
                {
                    **{key: data[key] for key in ("order_id", "total", "status")},
                    "replaced_order_id": data["replaced_order_id"],
                },
            )

    async def _preview(self, deliver_at: str | None = None) -> Result:
        """Call preview_order without being asked by the model, and tell it so in the same form.

        Without a time it keeps the one that was chosen before, so "make it two" does not lose it.
        """
        if deliver_at is None and self._time:
            deliver_at = self._time.isoformat()
        given = {"deliver_at": deliver_at} if deliver_at else {}
        call = {
            "id": f"call_{uuid4().hex}",
            "name": "preview_order",
            "arguments": json.dumps(given, ensure_ascii=False),
        }
        await self._save(Message(role="assistant", content="", tool_calls=[call]))
        result = await self._run("preview_order", given)
        await self._save_result(call["id"], "preview_order", result)
        return result

    # --- messages ---

    async def _save(self, message: Message) -> None:
        """For the chat, and for the model's next request."""
        message.conversation_id = self.chat.id
        self.messages.append(as_model_message(message))
        with anyio.CancelScope(shield=True):
            await _db(store.add_messages, message)
        if message.role == "assistant" and message.content:
            self.reply_id = message.id

    async def _save_result(self, call_id: str, name: str, result: Result) -> None:
        await self._save(
            Message(
                role="tool",
                content=result.text,
                tool_call_id=call_id,
                tool_name=name,
                summary=result.summary,
                tool_ok=result.ok if result.input is not None else None,
                tool_code=result.code,
                tool_input=result.input,
                tool_output=result.shown,
                tool_ms=result.ms,
            )
        )

    async def _say(self, text: str) -> None:
        await self.emit("text", {"text": text})
        await self._save(Message(role="assistant", content=text.strip()))

    def _placed_line(self) -> str | None:
        if self.placed is None:
            return None
        if self.placed["status"] == "SCHEDULED":
            when = self.placed["deliver_at_ist"]
            return f"Your order is scheduled for {when}. Total ₹{self.placed['total']:,}."
        return f"Your order is placed. Total ₹{self.placed['total']:,}."

    def _no_answer(self) -> str:
        """With a bill waiting, say what to do about it. "Say it differently" would not help."""
        waiting = self.chat.pending_confirmation_id and self.cart["items"]
        return STUCK_WITH_BILL if waiting and not self.needs_preview else STUCK

    async def _problem(self, code: str, message: str) -> None:
        """If the order went through before the problem, that is what the user must hear."""
        if line := self._placed_line():
            await self._say(line)
            return
        await self.emit("error", {"code": code, "message": message})
        await self._save(Message(role="assistant", content=message))
