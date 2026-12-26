"""The AI model, through any OpenAI-compatible API. Which one is set in .env."""

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Protocol

import httpx2
from openai import APIError, APIStatusError, AsyncOpenAI, RateLimitError

from app.config import Settings

logger = logging.getLogger(__name__)

RETRIES = 2
LONGEST_WAIT_SECONDS = 60

OnText = Callable[[str], Awaitable[None]]


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON, as the model wrote it


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0


class ModelBusy(Exception):
    """The provider's rate limit, even after waiting."""


class ModelFailed(Exception):
    pass


class BadToolCall(Exception):
    """The provider refused the tool call its own model wrote."""


class Model(Protocol):
    async def reply(self, messages: list[dict], tools: list[dict], on_text: OnText) -> Reply: ...


class OpenAIModel:
    def __init__(self, client: AsyncOpenAI, name: str, reasoning_effort: str = "") -> None:
        self._client = client
        self._name = name
        self.waited_seconds = 0.0  # for the provider's rate limit
        # Sent only when set, because some providers refuse a field they do not know.
        self._options = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}

    async def reply(self, messages: list[dict], tools: list[dict], on_text: OnText) -> Reply:
        for attempt in range(RETRIES + 1):
            try:
                return await self._once(messages, tools, on_text)
            except RateLimitError as error:
                # It is refused before the answer begins, so nothing was said or done yet.
                wait = _retry_after(error)
                logger.warning("The model is rate limited. Asked to wait %s s", wait)
                if attempt == RETRIES or wait > LONGEST_WAIT_SECONDS:
                    raise ModelBusy from None
                self.waited_seconds += wait
                await asyncio.sleep(wait)
            except APIError as error:
                if error.code == "tool_use_failed":
                    raise BadToolCall from None
                # The provider's own text can repeat our key or the chat, so it is not logged.
                status = error.status_code if isinstance(error, APIStatusError) else None
                logger.error("The model failed: %s %s", type(error).__name__, status)
                raise ModelFailed from None
        raise AssertionError("unreachable")

    async def _once(self, messages: list[dict], tools: list[dict], on_text: OnText) -> Reply:
        stream = await self._client.chat.completions.create(
            model=self._name,
            messages=messages,
            tools=tools,
            stream=True,
            stream_options={"include_usage": True},
            **self._options,
        )
        reply = Reply()
        calls: dict[int, ToolCall] = {}
        async with stream:
            async for chunk in stream:
                if chunk.usage:  # Groq sends the total twice, so do not add them up
                    reply.input_tokens = chunk.usage.prompt_tokens
                    reply.output_tokens = chunk.usage.completion_tokens
                for choice in chunk.choices:
                    if choice.delta.content:
                        reply.text += choice.delta.content
                        await on_text(choice.delta.content)
                    for part in choice.delta.tool_calls or []:
                        call = calls.setdefault(part.index, ToolCall("", "", ""))
                        call.id = part.id or call.id
                        if part.function:
                            call.name += part.function.name or ""
                            call.arguments += part.function.arguments or ""
        reply.tool_calls = [calls[index] for index in sorted(calls)]
        return reply


def _retry_after(error: RateLimitError) -> float:
    try:
        return max(0.0, float(error.response.headers["retry-after"]))
    except (KeyError, ValueError):
        return 5.0


@asynccontextmanager
async def open_model(
    settings: Settings, http_client: httpx2.AsyncClient | None = None
) -> AsyncIterator[OpenAIModel]:
    async with AsyncOpenAI(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key or settings.groq_api_key,
        max_retries=0,  # we do our own, above
        timeout=60,
        http_client=http_client,
    ) as client:
        yield OpenAIModel(client, settings.llm_model, settings.llm_reasoning_effort)
