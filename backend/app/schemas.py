"""What the API accepts and returns. The rules themselves are in app/services."""

from datetime import datetime, time
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

from app.services.profile import clean_allergens, clean_city, clean_diet

Email = Annotated[EmailStr, AfterValidator(str.lower)]
# Postgres text cannot hold a zero byte, so refuse it here.
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=r"^[^\x00]*$"),
]
# An id sent by the caller. Whether it exists is for the services to say.
Id = Annotated[str, StringConstraints(max_length=100, pattern=r"^[^\x00]*$")]
Diet = Annotated[str, AfterValidator(clean_diet)]
Allergens = Annotated[list[str], Field(max_length=50), AfterValidator(clean_allergens)]
City = Annotated[str, AfterValidator(clean_city)]
Budget = Annotated[int, Field(gt=0, le=1_000_000)]


class Input(BaseModel):
    # A misspelled field is an error. Ignoring "alergens" would be a safety risk.
    model_config = ConfigDict(extra="forbid")


class ProfileIn(Input):
    """Every field is optional. Only the fields that were sent are used."""

    address: ShortText | None = None
    city: City | None = None
    lat: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    lng: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    diet: Diet | None = None
    allergens: Allergens = []
    budget: Budget | None = None

    @model_validator(mode="after")
    def _position_is_a_pair(self) -> Self:
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Send lat and lng together")
        return self

    def sent_profile(self) -> dict:
        return self.model_dump(include=set(ProfileIn.model_fields), exclude_unset=True)


class SignupIn(ProfileIn):
    email: Email
    password: str = Field(min_length=8, max_length=256)
    name: ShortText


class GuestIn(Input):
    diet: Diet
    allergens: Allergens = []
    city: City


class LoginIn(Input):
    email: Email
    password: str = Field(max_length=256)


class TokenNameIn(Input):
    name: ShortText


class EvalTokenIn(BaseModel):
    # Fixed by the judges' tests, so extra fields are allowed here.
    diet: Diet
    allergens: Allergens = []
    city: City
    budget: Budget = 500


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    address: str | None
    city: str | None
    lat: float | None
    lng: float | None
    diet: str | None
    allergens: list[str]
    budget: int | None


class MeOut(BaseModel):
    email: str
    name: str
    is_guest: bool
    created_at: datetime
    profile: ProfileOut


class TokenOut(BaseModel):
    token: str


class SignupOut(TokenOut):
    user: MeOut


class TokenInfo(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    kind: str
    name: str | None
    created_at: datetime
    expires_at: datetime


class NewTokenOut(TokenInfo):
    token: str


class DishOut(BaseModel):
    id: str
    name: str
    price: int
    spice_level: int
    allergens: list[str]
    veg_type: str
    jain_friendly: bool
    rating: float
    eta_minutes: int | None


class RestaurantOut(BaseModel):
    """Has no description on purpose: that text is untrusted."""

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    opens_at: time
    closes_at: time
    delivers_to_you: bool
    dishes: list[DishOut] = []


class MenuDishOut(DishOut):
    allowed: bool  # by this user's diet and allergies
    blocked_reason: str | None


class MenuRestaurantOut(RestaurantOut):
    dishes: list[MenuDishOut] = []


class SearchOut(BaseModel):
    city: str
    total_dishes: int  # before the limit, without the blocked ones
    blocked_dishes: int  # matched, but removed for the user's diet or allergies
    restaurants: list[RestaurantOut]
    reason: str | None  # why nothing was found


class RestaurantsOut(BaseModel):
    city: str
    restaurants: list[RestaurantOut]  # closed ones too, with their dishes left empty
    reason: str | None  # why nothing was found


class MenuOut(BaseModel):
    restaurant: MenuRestaurantOut


class RestaurantBrief(BaseModel):
    id: str
    name: str


class AddItemIn(Input):
    dish_id: Id
    quantity: int = 1


class QuantityIn(Input):
    quantity: int


class CartLine(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int
    allergens: list[str]
    veg_type: str


class CartOut(BaseModel):
    restaurant: RestaurantBrief | None
    items: list[CartLine]
    total: int
    eta_minutes: int | None


class PreviewIn(Input):
    # As people say it, such as "kal raat 8 baje", or as 2026-12-28T20:00 in India's time.
    deliver_at: Annotated[str, StringConstraints(max_length=1000)] | None = None


class NewTimeIn(Input):
    deliver_at: Annotated[str, StringConstraints(max_length=1000)]


class PreviewOut(CartOut):
    confirmation_id: str
    expires_at: datetime
    address: str
    needs_second_confirmation: bool
    over_budget: bool
    over_budget_by: int  # rupees
    # The time of a scheduled order, in UTC and in words for India. Empty means right away.
    deliver_at: datetime | None = None
    deliver_at_ist: str | None = None
    # Set when this bill is for a new time. That order is cancelled when this one is saved.
    replaces_order_id: UUID | None = None
    # What can be chosen now.
    schedule_from: datetime
    schedule_until: datetime


class PlaceOrderIn(Input):
    confirmation_id: Id


class OrderOut(BaseModel):
    id: UUID
    status: str
    restaurant: RestaurantBrief
    total: int
    address: str
    created_at: datetime
    # Only for a scheduled order. The first two are what the user agreed to.
    deliver_at: datetime | None = None
    deliver_at_ist: str | None = None
    release_at: datetime | None = None  # when the restaurant gets it
    # When it should arrive now. Later than agreed when the order was released late.
    expected_at: datetime | None = None
    expected_at_ist: str | None = None
    is_late: bool = False
    reason: str | None = None  # why it was not placed, or was cancelled for the user


class OrderLine(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    name: str
    price: int
    quantity: int


class OrderEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    status: str
    created_at: datetime


class OrderDetail(OrderOut):
    items: list[OrderLine]
    history: list[OrderEventOut]


class PastItem(BaseModel):
    dish_id: str
    name: str
    quantity: int


class PastOrder(BaseModel):
    id: UUID
    restaurant: RestaurantBrief
    total: int
    created_at: datetime
    items: list[PastItem]


class UsualDish(BaseModel):
    dish_id: str
    name: str
    restaurant: RestaurantBrief
    times_ordered: int
    last_quantity: int
    price: int  # today
    can_order: bool  # right now, by this user
    problem: str | None


class HistoryOut(BaseModel):
    orders: list[PastOrder]
    usual: list[UsualDish]


class PlacedOut(OrderDetail):
    placed: Literal[True] = True
    replaced_order_id: UUID | None = None  # cancelled, because this one has its new time


class ReleasedOut(BaseModel):
    """Only counts. Whoever calls this must not learn anything about an order."""

    placed: int
    failed: int
    next_release_at: datetime | None


class SecondConfirmationOut(BaseModel):
    """No order was placed. The user must say yes once more, with this new id."""

    placed: Literal[False] = False
    code: Literal["NEEDS_SECOND_CONFIRMATION"] = "NEEDS_SECOND_CONFIRMATION"
    total: int
    message: str
    confirmation_id: str
    expires_at: datetime


class ChatIn(Input):
    message: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=1000, pattern=r"^[^\x00]*$"
        ),
    ]
    conversation_id: UUID | None = None  # left out to start a new chat
    confirm: bool = False  # true from a "Place order" button
    # From "Now / Schedule" on the bill: show the bill again for this time, or for "now".
    deliver_at: Annotated[str, StringConstraints(min_length=1, max_length=1000)] | None = None


class ChatMessageOut(BaseModel):
    id: int
    role: str
    content: str
    tool: str | None
    # Set when a tool ran. A tool call that was refused before it ran has none of them.
    ok: bool | None
    code: str | None
    input: dict | None
    result: dict | None
    ms: int | None
    created_at: datetime


class ChatOut(BaseModel):
    id: UUID
    awaiting_confirmation: bool  # a clear yes would place the order that was shown
    # Of the order that was shown last: is it still the same as the cart?
    bill: Literal["open", "changed", "expired"] | None
    busy: bool  # still working on the last message
    messages: list[ChatMessageOut]


class SpeakIn(Input):
    message_id: Annotated[int, Field(ge=1, le=2**31 - 1)]


class TranscriptOut(BaseModel):
    text: str


# --- group orders ---

# Written by strangers. Nothing in it may end a line or turn the text around it.
_PLAIN = r"^[^\x00-\x1f\x7f\u2028-\u202e\u2066-\u2069]*$"
PersonName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40, pattern=_PLAIN)
]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200, pattern=_PLAIN)]
LinkToken = Annotated[str, StringConstraints(min_length=1, max_length=100, pattern=_PLAIN)]


def _answered(values: list[str]) -> list[str]:
    """["none"] is an answer, and an empty list is not."""
    if not values:
        raise ValueError('Answer the allergy question. Send ["none"] if there are none')
    if [value.strip().lower() for value in values] == ["none"]:
        return []
    return clean_allergens(values)


class GroupIn(Input):
    restaurant_id: Id
    name: PersonName  # what friends will see


class LinkIn(Input):
    token: LinkToken


class JoinIn(LinkIn):
    name: PersonName
    diet: Diet
    allergens: Annotated[list[str], Field(max_length=50), AfterValidator(_answered)]


class GroupItemIn(Input):
    quantity: int  # 0 removes it
    note: Note | None = None


class GroupRestaurantOut(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    price_band: int


class GroupLinkOut(BaseModel):
    """What the link shows before joining. group_id is set for someone who is already in."""

    group_id: UUID | None
    host_name: str
    restaurant: RestaurantBrief


class GroupItemOut(BaseModel):
    dish_id: str
    name: str
    price: int
    quantity: int
    line_total: int
    veg_type: str
    note: str | None  # only for the person it is for, and the host
    blocked: bool  # no longer allowed. Also only for those two, and never with the reason


class GroupMemberOut(BaseModel):
    id: UUID
    name: str
    is_host: bool
    is_you: bool
    items: list[GroupItemOut]
    total: int


class GroupTrackingOut(BaseModel):
    """Without the address and without the order's id."""

    status: str
    history: list[OrderEventOut]


class GroupOut(BaseModel):
    """The group as one member may see it. Every field is safe for a friend of the host."""

    id: UUID
    version: int
    status: Literal["open", "locked", "placed", "cancelled", "expired"]
    you_are_host: bool
    # Your own answers. Nobody else's are in here, not even for the host.
    your_diet: str | None
    your_allergens: list[str]
    restaurant: RestaurantBrief
    can_join: bool
    most_people: int
    expires_at: datetime
    members: list[GroupMemberOut]
    total: int
    tracking: GroupTrackingOut | None
    order_id: UUID | None  # only for the host


class NewGroupOut(BaseModel):
    token: str  # for the link. It is shown only this once
    group: GroupOut


class GroupDishOut(BaseModel):
    """No delivery time: from that, someone could work out how far away the host lives."""

    id: str
    name: str
    price: int
    spice_level: int
    allergens: list[str]
    veg_type: str
    rating: float
    allowed: bool  # for you
    blocked_reason: str | None


class GroupMenuOut(BaseModel):
    restaurant: RestaurantBrief
    dishes: list[GroupDishOut]


class GroupShareOut(BaseModel):
    member_id: UUID
    name: str
    items: list[GroupItemOut]
    total: int


class GroupPreviewOut(BaseModel):
    """Only for the host: it has the address."""

    confirmation_id: str
    expires_at: datetime
    address: str
    eta_minutes: int | None
    needs_second_confirmation: bool
    people: list[GroupShareOut]
    total: int


class GroupPlacedOut(BaseModel):
    placed: Literal[True] = True
    order_id: UUID
    total: int
