"""Saved chats. After a restart, everything Genie needs is here."""

from datetime import datetime, timedelta
from uuid import UUID

from sqlmodel import Session, col, or_, select, update

from app.agent.allergies import allergens_in
from app.db import transaction
from app.models import Conversation, Message, User, utcnow

# Longer than one step of the loop can take. Each step renews it.
BUSY_FOR = timedelta(minutes=3)
MOST_ROWS = 80


class ChatNotFound(Exception):
    """Also when it belongs to someone else, so nobody learns that it exists."""


class ChatBusy(Exception):
    """An earlier message is still being answered."""


def get_chat(session: Session, user: User, conversation_id: UUID) -> Conversation:
    chat = session.exec(
        select(Conversation).where(
            Conversation.id == conversation_id, Conversation.user_id == user.id
        )
    ).first()
    if chat is None:
        raise ChatNotFound
    return chat


def start_message(
    session: Session, user: User, conversation_id: UUID | None, text: str
) -> tuple[Conversation, Message]:
    """Save the user's message, and any allergy in it, before anything else happens."""
    with transaction(session):
        if conversation_id is None:
            chat = Conversation(user_id=user.id)
            session.add(chat)
            session.flush()
        else:
            chat = get_chat(session, user, conversation_id)
        # One UPDATE checks and takes it. Otherwise two messages sent together could both count
        # as a yes, the second to a question its sender had not seen.
        now = utcnow()
        taken = session.exec(
            update(Conversation)
            .where(
                col(Conversation.id) == chat.id,
                or_(col(Conversation.busy_until).is_(None), col(Conversation.busy_until) < now),
            )
            .values(busy_until=now + BUSY_FOR)
        )
        if taken.rowcount != 1:
            raise ChatBusy
        session.refresh(chat)
        new = [a for a in allergens_in(text) if a not in chat.extra_allergens]
        if new:
            chat.extra_allergens = [*chat.extra_allergens, *new]
            # What was shown may contain it, so that preview can no longer be agreed to.
            chat.pending_confirmation_id = None
        message = Message(conversation_id=chat.id, role="user", content=text)
        session.add_all([chat, message])
        session.flush()
    session.refresh(chat)
    session.refresh(message)
    return chat, message


def stay_busy(session: Session, conversation_id: UUID) -> None:
    _change(session, conversation_id, busy_until=utcnow() + BUSY_FOR)


def keep_time(session: Session, conversation_id: UUID, deliver_at: datetime | None) -> None:
    """The delivery time of the cart's last bill. None is right away."""
    _change(session, conversation_id, deliver_at=deliver_at)


def save_preview(session: Session, conversation_id: UUID, confirmation: str, message: int) -> None:
    _change(
        session,
        conversation_id,
        pending_confirmation_id=confirmation,
        preview_message_id=message,
    )


def drop_preview(session: Session, conversation_id: UUID) -> None:
    _change(session, conversation_id, pending_confirmation_id=None)


def take_confirmation(session: Session, conversation_id: UUID, message_id: int) -> str | None:
    """The saved id, only if this message came after its preview. It is gone once taken."""
    with transaction(session):
        chat = session.exec(
            select(Conversation).where(Conversation.id == conversation_id).with_for_update()
        ).one()
        confirmation = chat.pending_confirmation_id
        if confirmation is None or message_id <= chat.preview_message_id:
            return None
        chat.pending_confirmation_id = None
        session.add(chat)
        return confirmation


def offer_made(session: Session, conversation_id: UUID) -> None:
    _change(session, conversation_id, allergy_offer_made=True)


def add_messages(session: Session, *messages: Message) -> None:
    with transaction(session):
        for message in messages:
            session.add(message)
            session.flush()  # one at a time, so that the ids follow this order


def finish_message(session: Session, conversation_id: UUID, message_id: int, **usage) -> bool:
    """Save what the answer took, and let the next message in. Returns whether a yes is awaited."""
    with transaction(session):
        session.exec(update(Message).where(col(Message.id) == message_id).values(**usage))
        _set(session, conversation_id, busy_until=None)
        chat = session.exec(
            select(Conversation.pending_confirmation_id).where(Conversation.id == conversation_id)
        ).one()
        return chat is not None


def recent_messages(session: Session, conversation_id: UUID) -> list[Message]:
    """Oldest first."""
    rows = session.exec(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(col(Message.id).desc())
        .limit(MOST_ROWS)
    ).all()
    return list(reversed(rows))


def all_messages(session: Session, conversation_id: UUID) -> list[Message]:
    statement = select(Message).where(Message.conversation_id == conversation_id)
    return list(session.exec(statement.order_by(col(Message.id))))


def has_ordered(session: Session, conversation_id: UUID) -> bool:
    """Has this chat already placed an order?"""
    statement = select(Message.id).where(
        Message.conversation_id == conversation_id,
        Message.tool_name == "place_order",
        or_(
            col(Message.content).startswith("PLACED"),
            col(Message.content).startswith("SCHEDULED"),
        ),
    )
    return session.exec(statement.limit(1)).first() is not None


def _set(session: Session, conversation_id: UUID, **values) -> None:
    session.exec(
        update(Conversation).where(col(Conversation.id) == conversation_id).values(**values)
    )


def _change(session: Session, conversation_id: UUID, **values) -> None:
    with transaction(session):
        _set(session, conversation_id, **values)
