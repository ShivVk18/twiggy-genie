"""What Genie says aloud: a short summary. The full text is always on the screen."""

import re

from sqlmodel import Session, col, select

from app.models import Conversation, Message, User

LONGEST = 200  # characters

# These may be asked for by name. Their audio is made once and kept.
LINES = {
    "order_placed": "Order placed.",
    "nothing_heard": "I didn't hear anything.",
}

_LIST_LINE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+.*$", re.MULTILINE)
_ID = re.compile(
    r"\(?\b(?:[DR]\d{3,}|(?:cnf|twg)_\w+|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\b\)?",
    re.IGNORECASE,
)
_MONEY = re.compile(r"₹\s?(\d[\d,]*)")
_SIGNS = re.compile(r"[*_`#|~]|[\u2190-\u2bff\ufe0f\U0001f000-\U0001faff]")
_HINDI = re.compile(r"[\u0900-\u0963]")


def language_of(text: str) -> str:
    return "hi-IN" if _HINDI.search(text) else "en-IN"


def _cut(text: str, most: int) -> str:
    """Whole words only."""
    if len(text) <= most:
        return text
    return text[: most + 1].rsplit(" ", 1)[0][:most].rstrip(" ,;:-")


def rupees(amount: int) -> str:
    return f"{amount} rupees"


def summary(text: str) -> str:
    """The first sentences that fit, without lists, ids and signs."""
    word = "रुपये" if _HINDI.search(text) else "rupees"
    text = _LIST_LINE.sub("", text)
    text = _ID.sub("", text)
    text = _MONEY.sub(lambda money: f"{money[1].replace(',', '')} {word}", text)
    text = " ".join(_SIGNS.sub("", text).split())
    text = re.sub(r"\s+([.,!?।])", r"\1", text)
    said = ""
    for sentence in re.split(r"(?<=[.!?।])\s+", text):
        longer = f"{said} {sentence}".strip()
        if len(longer) > LONGEST:
            break
        said = longer
    return said or _cut(text, LONGEST)


def bill(preview: dict, second: bool = False) -> str:
    """The restaurant, the items and the total, which a spoken yes must be about.

    The name, the total and the question always fit. Items that do not are counted.
    """
    start = f"{'This is a large order. ' if second else ''}From {_name(preview['restaurant'])}: "
    if when := preview.get("deliver_at_ist"):
        # A yes is also to the time, so it is always said.
        start = (
            f"{'This is a large order. ' if second else ''}For {when.removesuffix(' IST')}, from "
        )
        start += f"{_name(preview['restaurant'])}: "
    ask = "Say yes once more to place it." if second else "Shall I place the order?"
    end = f". Total {rupees(preview['total'])}. {ask}"
    items = [f"{item['quantity']} {_name(item)}" for item in preview["items"]]
    for shown in range(len(items), -1, -1):
        left = len(items) - shown
        more = f"{left} more item{'' if left == 1 else 's'}"
        listed = items[:shown] + ([more] if left else [])
        text = start + ", ".join(listed[:-1]) + (" and " if len(listed) > 1 else "") + listed[-1]
        if len(text + end) <= LONGEST:
            break
    return text + end


def _name(thing: dict) -> str:
    return _cut(" ".join(_SIGNS.sub("", thing["name"]).split()), 45)


def say_for(session: Session, user: User, message_id: int) -> str | None:
    """What to say for this message. None unless Genie wrote it, in a chat of this user."""
    row = session.exec(
        select(Message, Conversation)
        .join(Conversation, col(Message.conversation_id) == Conversation.id)
        .where(
            Message.id == message_id,
            Message.role == "assistant",
            Message.content != "",
            Conversation.user_id == user.id,
        )
    ).first()
    if row is None:
        return None
    message, chat = row
    earlier = select(Message).where(
        Message.conversation_id == chat.id, col(Message.id) < message.id
    )
    asked = session.exec(
        earlier.where(Message.role == "user").order_by(col(Message.id).desc()).limit(1)
    ).first()
    placing = session.exec(
        earlier.where(
            Message.tool_name == "place_order",
            col(Message.tool_ok),
            col(Message.id) > (asked.id if asked else 0),
        )
        .order_by(col(Message.id).desc())
        .limit(1)
    ).first()
    if placing and placing.tool_output["placed"]:
        if when := placing.tool_output.get("deliver_at_ist"):
            return f"Order scheduled for {when.removesuffix(' IST')}."
        return LINES["order_placed"]
    # Only while a yes would still place exactly this bill.
    if chat.pending_confirmation_id and asked and chat.preview_message_id == asked.id:
        shown = session.exec(
            earlier.where(
                col(Message.tool_name).in_(("preview_order", "preview_new_time")),
                col(Message.tool_ok),
            )
            .order_by(col(Message.id).desc())
            .limit(1)
        ).first()
        if shown:
            return bill(shown.tool_output, second=placing is not None)
    return summary(message.content)
