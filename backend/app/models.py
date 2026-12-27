"""Every database table. Change a table here, then create an Alembic migration.

Money is whole rupees. Every timestamp is timestamptz.
"""

from datetime import UTC, datetime, time
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Column, DateTime, Index, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlmodel import Field, SQLModel

# Predictable constraint names, so later migrations can refer to them.
SQLModel.metadata.naming_convention = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    return datetime.now(UTC)


def text_array() -> Column:
    return Column(ARRAY(Text), nullable=False, server_default=text("'{}'"))


def created_at() -> datetime:
    return Field(
        default_factory=utcnow,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": text("now()")},
    )


class User(SQLModel, table=True):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("diet IN ('jain', 'veg', 'eggetarian', 'nonveg')", name="diet"),
        CheckConstraint("budget > 0", name="budget"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    email: str = Field(unique=True)
    password_hash: str | None = None
    name: str
    is_eval: bool = Field(default=False, sa_column_kwargs={"server_default": text("false")})
    is_guest: bool = Field(default=False, sa_column_kwargs={"server_default": text("false")})
    address: str | None = None
    city: str | None = None
    lat: float | None = None
    lng: float | None = None
    diet: str | None = None
    allergens: list[str] = Field(default_factory=list, sa_column=text_array())
    budget: int | None = None
    created_at: datetime = created_at()


class ApiToken(SQLModel, table=True):
    __tablename__ = "api_tokens"

    # Only the hash is stored. The real token is never written anywhere.
    token_hash: str = Field(primary_key=True)
    # What the owner uses to name a token. Safe to show, and useless for logging in.
    id: UUID = Field(
        default_factory=uuid4,
        unique=True,
        sa_column_kwargs={"server_default": text("gen_random_uuid()")},
    )
    user_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE", index=True)
    kind: str
    name: str | None = None
    created_at: datetime = created_at()
    expires_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    revoked_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class LoginFailure(SQLModel, table=True):
    """Recent failed logins. Kept in the database so the limit survives a restart."""

    __tablename__ = "login_failures"
    __table_args__ = (Index(None, "ip", "email"),)

    id: int | None = Field(default=None, primary_key=True)
    ip: str
    email: str
    created_at: datetime = Field(
        default_factory=utcnow,
        index=True,
        sa_type=DateTime(timezone=True),
        sa_column_kwargs={"server_default": text("now()")},
    )


class GuestStart(SQLModel, table=True):
    """Guests started recently, to limit how many one IP address can make."""

    __tablename__ = "guest_starts"

    id: int | None = Field(default=None, primary_key=True)
    ip: str = Field(index=True)
    created_at: datetime = created_at()


class GroupCart(SQLModel, table=True):
    """One order that several people fill. It has nothing to do with anybody's own cart."""

    __tablename__ = "group_carts"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'locked', 'placed', 'cancelled')", name="status"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    host_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE", index=True)
    restaurant_id: str = Field(foreign_key="restaurants.id", index=True)
    # Of the token in the link. The token itself is stored nowhere.
    link_hash: str = Field(unique=True)
    link_cancelled: bool = Field(default=False, sa_column_kwargs={"server_default": text("false")})
    status: str = Field(default="open", sa_column_kwargs={"server_default": text("'open'")})
    # Goes up with every change, so that a page knows when to read it all again.
    version: int = Field(default=1, sa_column_kwargs={"server_default": text("1")})
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))
    order_id: UUID | None = Field(
        default=None, foreign_key="orders.id", ondelete="SET NULL", unique=True
    )
    created_at: datetime = created_at()


class GroupMember(SQLModel, table=True):
    """A person in a group. The host has an account, and friends have only this row."""

    __tablename__ = "group_members"
    __table_args__ = (
        CheckConstraint("diet IN ('jain', 'veg', 'eggetarian', 'nonveg')", name="diet"),
        # The host's diet and allergies are read from the profile. A friend always has a diet.
        CheckConstraint("(user_id IS NULL) = (diet IS NOT NULL)", name="host_or_friend"),
        CheckConstraint("(user_id IS NULL) = (token_hash IS NOT NULL)", name="one_way_in"),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    group_id: UUID = Field(foreign_key="group_carts.id", ondelete="CASCADE", index=True)
    # Set only for the host.
    user_id: UUID | None = Field(
        default=None, foreign_key="users.id", ondelete="CASCADE", index=True
    )
    token_hash: str | None = Field(default=None, unique=True)
    name: str = Field(sa_column_kwargs={"comment": "UNTRUSTED TEXT. Never send it to an LLM."})
    diet: str | None = None
    allergens: list[str] = Field(default_factory=list, sa_column=text_array())
    created_at: datetime = created_at()


class GroupItem(SQLModel, table=True):
    __tablename__ = "group_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity"),)

    # The person it is for.
    member_id: UUID = Field(primary_key=True, foreign_key="group_members.id", ondelete="CASCADE")
    dish_id: str = Field(primary_key=True, foreign_key="dishes.id", index=True)
    quantity: int
    note: str | None = Field(
        default=None, sa_column_kwargs={"comment": "UNTRUSTED TEXT. Never send it to an LLM."}
    )


class VoiceUse(SQLModel, table=True):
    """One request to a speech provider. For the limits and the cost: no audio and no text."""

    __tablename__ = "voice_uses"
    __table_args__ = (
        CheckConstraint("kind IN ('stt', 'tts')", name="kind"),
        Index(None, "kind", "created_at"),
    )

    id: int | None = Field(default=None, primary_key=True)
    # Kept without the user after a deletion, because the day's total must not shrink.
    user_id: UUID | None = Field(
        default=None, foreign_key="users.id", ondelete="SET NULL", index=True
    )
    kind: str  # stt: speech to text. tts: text to speech
    provider: str
    # The second try of one request, so it does not count again for the user.
    is_fallback: bool = Field(default=False, sa_column_kwargs={"server_default": text("false")})
    amount: float  # seconds for stt, characters for tts
    cost_rupees: float
    ok: bool | None = None  # empty while it runs, and it then counts as used
    created_at: datetime = created_at()


class VoiceLine(SQLModel, table=True):
    """The audio of a fixed line, such as "Order placed". Made once, then used for everybody."""

    __tablename__ = "voice_lines"

    key: str = Field(primary_key=True)  # of the words, the model and the speaker
    audio: bytes
    created_at: datetime = created_at()


class Restaurant(SQLModel, table=True):
    __tablename__ = "restaurants"

    id: str = Field(primary_key=True)  # R001
    name: str
    city: str = Field(index=True)
    cuisine: str = Field(index=True)
    description: str = Field(
        sa_column_kwargs={"comment": "UNTRUSTED TEXT. Never send it to an LLM."}
    )
    lat: float
    lng: float
    rating: float
    # Local time in India. closes_at can be earlier than opens_at (18:00 to 02:00 passes midnight).
    opens_at: time
    closes_at: time
    is_open: bool
    price_band: int


class Dish(SQLModel, table=True):
    __tablename__ = "dishes"
    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="veg_type"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_level"),
        CheckConstraint("price > 0", name="price"),
    )

    id: str = Field(primary_key=True)  # D0001
    restaurant_id: str = Field(foreign_key="restaurants.id", index=True)
    # Names repeat inside one menu, so always identify a dish by its id.
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] = Field(default_factory=list, sa_column=text_array())
    price: int = Field(index=True)
    prep_minutes: int
    rating: float
    # False while it is sold out or off the menu. Nobody can order it then.
    is_available: bool = Field(default=True, sa_column_kwargs={"server_default": text("true")})


class Cart(SQLModel, table=True):
    __tablename__ = "carts"

    # The user is the key, so a second cart for the same user is impossible.
    user_id: UUID = Field(primary_key=True, foreign_key="users.id", ondelete="CASCADE")
    created_at: datetime = created_at()


class CartItem(SQLModel, table=True):
    __tablename__ = "cart_items"
    __table_args__ = (CheckConstraint("quantity > 0", name="quantity"),)

    user_id: UUID = Field(primary_key=True, foreign_key="carts.user_id", ondelete="CASCADE")
    dish_id: str = Field(primary_key=True, foreign_key="dishes.id", index=True)
    quantity: int


class Confirmation(SQLModel, table=True):
    __tablename__ = "confirmations"
    __table_args__ = (CheckConstraint("step IN (1, 2)", name="step"),)

    id: str = Field(primary_key=True)  # cnf_ and a random part that cannot be guessed
    user_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE", index=True)
    # Set when it is for a group's cart. It can then never place the user's own cart.
    group_id: UUID | None = Field(
        default=None, foreign_key="group_carts.id", ondelete="CASCADE", index=True
    )
    # When the user agreed to have it delivered. Empty means right away.
    deliver_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # Set when it is for a new time. That scheduled order is cancelled when the new one is saved.
    replaces_order_id: UUID | None = Field(
        default=None, foreign_key="orders.id", ondelete="CASCADE", index=True
    )
    cart_hash: str
    total: int
    # 2 means the user has already said yes once to a large order.
    step: int = Field(default=1, sa_column_kwargs={"server_default": text("1")})
    expires_at: datetime = Field(sa_type=DateTime(timezone=True))
    used_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))


class Order(SQLModel, table=True):
    __tablename__ = "orders"
    __table_args__ = (
        Index(None, "user_id", "created_at"),
        # Only orders still moving, which is all the simulator looks for.
        Index(None, "next_step_at", postgresql_where=text("next_step_at IS NOT NULL")),
        # Only orders that wait for their time.
        Index(None, "release_at", postgresql_where=text("status = 'SCHEDULED'")),
        CheckConstraint(
            "status <> 'SCHEDULED' OR (deliver_at IS NOT NULL AND release_at IS NOT NULL "
            "AND eta_minutes IS NOT NULL)",
            name="scheduled_has_times",
        ),
    )

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    # No cascade: deleting a user must not silently delete order history.
    user_id: UUID = Field(foreign_key="users.id")
    restaurant_id: str = Field(foreign_key="restaurants.id", index=True)
    status: str
    total: int
    address: str
    created_at: datetime = created_at()
    # When the simulator moves this order on. Empty once it is delivered or cancelled.
    next_step_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # Only for scheduled orders. release_at is deliver_at minus eta_minutes.
    deliver_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    release_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    eta_minutes: int | None = None
    released_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # For the user: why it was not placed, or why it was cancelled for them.
    status_reason: str | None = None


class OrderItem(SQLModel, table=True):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity"),
        CheckConstraint("price > 0", name="price"),
    )

    order_id: UUID = Field(primary_key=True, foreign_key="orders.id", ondelete="CASCADE")
    dish_id: str = Field(primary_key=True, foreign_key="dishes.id", index=True)
    # Copied when the order is placed, so later menu changes do not alter it.
    name: str
    price: int
    quantity: int


class OrderEvent(SQLModel, table=True):
    __tablename__ = "order_events"
    __table_args__ = (Index(None, "order_id", "created_at"),)

    id: int | None = Field(default=None, primary_key=True)
    order_id: UUID = Field(foreign_key="orders.id", ondelete="CASCADE")
    status: str
    created_at: datetime = created_at()


class Conversation(SQLModel, table=True):
    """A chat with Genie, and what its order gate needs to know."""

    __tablename__ = "conversations"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE", index=True)
    # Said in this chat, on top of the ones in the profile. Never removed.
    extra_allergens: list[str] = Field(default_factory=list, sa_column=text_array())
    allergy_offer_made: bool = Field(
        default=False, sa_column_kwargs={"server_default": text("false")}
    )
    # What a clear yes would place, and the user message that was being answered when it was shown.
    pending_confirmation_id: str | None = None
    preview_message_id: int | None = None
    # The delivery time last shown for the cart, so that "make it two" does not lose it.
    deliver_at: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    # A message is being answered until then. It runs out, so a crash cannot lock the chat.
    busy_until: datetime | None = Field(default=None, sa_type=DateTime(timezone=True))
    created_at: datetime = created_at()


class Message(SQLModel, table=True):
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint("role IN ('user', 'assistant', 'tool')", name="role"),
        Index(None, "conversation_id", "id"),
    )

    id: int | None = Field(default=None, primary_key=True)
    conversation_id: UUID = Field(foreign_key="conversations.id", ondelete="CASCADE")
    role: str
    content: str  # of a tool: the short result the model was given
    # What the model asked for: [{"id", "name", "arguments"}]
    tool_calls: list[dict] | None = Field(default=None, sa_column=Column(JSONB(none_as_null=True)))
    # Set on a tool's result.
    tool_call_id: str | None = None
    tool_name: str | None = None
    summary: str | None = None
    # Also on a tool's result, for the trace in the web chat. Empty when the tool did not run.
    tool_ok: bool | None = None
    tool_code: str | None = None  # of the error
    tool_input: dict | None = Field(default=None, sa_column=Column(JSONB(none_as_null=True)))
    tool_output: dict | None = Field(default=None, sa_column=Column(JSONB(none_as_null=True)))
    tool_ms: int | None = None
    # Set on a user's message: what answering it took.
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    model_call_count: int | None = None
    tool_call_count: int | None = None
    duration_ms: int | None = None
    created_at: datetime = created_at()
