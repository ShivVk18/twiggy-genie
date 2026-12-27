import logging
from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, Request
from sqlmodel import Session

from app.agent import store
from app.agent.llm import Model, open_model
from app.agent.loop import Answer
from app.api.deps import CurrentUser, RawToken, SessionDep
from app.api.errors import Refused
from app.api.sse import Emit, EventStream
from app.config import get_settings
from app.db import engine
from app.models import utcnow
from app.schemas import ChatIn, ChatMessageOut, ChatOut, OrderDetail
from app.services import orders

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api")

CHECK_ORDER_SECONDS = 1


async def get_model() -> AsyncIterator[Model]:
    settings = get_settings()
    if not (settings.llm_api_key or settings.groq_api_key):
        logger.error("The chat is off: set LLM_API_KEY or GROQ_API_KEY")
        raise Refused(
            503, "CHAT_UNAVAILABLE", "Genie is not available right now. Please try again later"
        )
    async with open_model(settings) as model:
        yield model


@router.post("/chat", response_class=EventStream)
def chat(
    body: ChatIn,
    request: Request,
    user: CurrentUser,
    token: RawToken,
    session: SessionDep,
    model: Annotated[Model, Depends(get_model)],
) -> EventStream:
    try:
        conversation, message = store.start_message(
            session, user, body.conversation_id, body.message
        )
    except store.ChatNotFound:
        raise Refused(404, "CHAT_NOT_FOUND", "This chat does not exist") from None
    except store.ChatBusy:
        raise Refused(409, "CHAT_BUSY", "Genie is still answering your last message") from None
    session.refresh(user)
    # The answer can take a minute. Do not keep a database connection for all of it.
    session.expunge_all()
    session.close()

    async def work(emit: Emit) -> None:
        answer = Answer(user, conversation, message, body.confirm, model, emit, body.deliver_at)
        await answer.run(request.app, token)

    # Already here, and not only in the last event, so that a client that is cut off can come back.
    return EventStream(work, headers={"X-Conversation-Id": str(conversation.id)})


@router.get("/chat/{conversation_id}")
def get_chat(conversation_id: UUID, user: CurrentUser, session: SessionDep) -> ChatOut:
    try:
        conversation = store.get_chat(session, user, conversation_id)
    except store.ChatNotFound:
        raise Refused(404, "CHAT_NOT_FOUND", "This chat does not exist") from None
    pending = conversation.pending_confirmation_id
    return ChatOut(
        id=conversation.id,
        awaiting_confirmation=pending is not None,
        bill=orders.bill_state(session, user, pending) if pending else None,
        busy=conversation.busy_until is not None and conversation.busy_until > utcnow(),
        messages=[
            ChatMessageOut(
                id=message.id,
                role=message.role,
                # A tool's result is written for the model. People get its summary.
                content=message.summary if message.role == "tool" else message.content,
                tool=message.tool_name,
                ok=message.tool_ok,
                code=message.tool_code,
                input=message.tool_input,
                result=message.tool_output,
                ms=message.tool_ms,
                created_at=message.created_at,
            )
            for message in store.all_messages(session, conversation.id)
            if message.role == "tool" or message.content
        ],
    )


@router.get("/orders/{order_id}/events", response_class=EventStream)
def order_events(order_id: UUID, user: CurrentUser, session: SessionDep) -> EventStream:
    """Every status so far, then each new one, until the order is delivered or cancelled."""
    first = orders.get_order(session, user, order_id)  # a wrong id fails here, with a 404
    session.expunge_all()
    session.close()

    def read() -> OrderDetail:
        with Session(engine) as fresh:
            return orders.get_order(fresh, user, order_id)

    async def work(emit: Emit) -> None:
        order, sent = first, 0
        while True:
            for event in order.history[sent:]:
                await emit("status", event.model_dump(mode="json"))
            sent = len(order.history)
            if order.status in orders.FINAL:
                return
            wait = CHECK_ORDER_SECONDS
            if order.status == "SCHEDULED":
                # Nothing to see until then, which can be days: do not ask the database.
                wait = max(wait, (order.release_at - utcnow()).total_seconds())
            await anyio.sleep(wait)
            order = await anyio.to_thread.run_sync(read)

    return EventStream(work)
