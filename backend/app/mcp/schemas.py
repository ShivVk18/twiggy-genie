"""What the tools return. Fields are listed one by one, so nothing else can get out.

Each model is filled from a service's answer, which it copies only the listed fields from.
"""

from datetime import datetime, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema

Rupees = Annotated[int, Field(description="Indian rupees")]
Minutes = Annotated[int | None, Field(description="Estimated delivery time in minutes")]
# JSON Schema's "time" format needs a UTC offset, which these do not have. Clients that check it
# refuse the whole answer, so the schema says only that this is a string.
LocalTime = Annotated[
    time, WithJsonSchema({"type": "string", "description": "Local time in India, as HH:MM:SS"})
]


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class DishResult(Output):
    id: str = Field(description="Use this as dish_id. Names can repeat inside one menu")
    name: str
    price: Rupees
    spice_level: int = Field(description="0 (not spicy) to 5 (very spicy)")
    allergens: list[str]
    veg_type: str = Field(description="veg, egg or nonveg")
    jain_friendly: bool
    rating: float = Field(description="Out of 5")
    eta_minutes: Minutes


class MenuDish(DishResult):
    allowed: bool = Field(description="False: this user's diet or allergies rule it out")
    blocked_reason: str | None


class RestaurantResult(Output):
    id: str = Field(description="Use this as restaurant_id")
    name: str
    city: str
    cuisine: str
    rating: float = Field(description="Out of 5")
    price_band: int = Field(description="1 (cheapest) to 4 (most expensive)")
    is_open: bool


class FoundRestaurant(RestaurantResult):
    dishes: list[DishResult] = Field(description="Only the dishes that matched")


class SearchResult(Output):
    city: str = Field(description="The user's city. Only its restaurants are searched")
    total_dishes: int = Field(description="Every match, including those over the limit")
    blocked_dishes: int = Field(description="Matches left out for the user's diet or allergies")
    restaurants: list[FoundRestaurant]
    reason: str | None = Field(description="Why nothing was found")
    more: str | None = Field(default=None, description="Set when there are more matches than shown")


class ListedRestaurant(RestaurantResult):
    opens_at: LocalTime
    closes_at: LocalTime


class RestaurantsResult(Output):
    city: str = Field(description="The user's city. Only its restaurants are listed")
    restaurants: list[ListedRestaurant] = Field(description="Open ones first, then best rated")
    reason: str | None = Field(description="Why nothing was found")


class MenuResult(RestaurantResult):
    opens_at: LocalTime
    closes_at: LocalTime
    delivers_to_you: bool = Field(description="False: it is in another city")
    dishes: list[MenuDish]


class RestaurantName(Output):
    id: str
    name: str


class CartItemResult(Output):
    dish_id: str
    name: str
    price: Rupees
    quantity: int
    line_total: Rupees
    allergens: list[str]
    veg_type: str = Field(description="veg, egg or nonveg")


class CartResult(Output):
    restaurant: RestaurantName | None = Field(description="Null when the cart is empty")
    items: list[CartItemResult]
    total: Rupees
    eta_minutes: Minutes


class PreviewResult(CartResult):
    confirmation_id: str = Field(
        description="For place_order, after the user says yes. Works once, until expires_at"
    )
    expires_at: datetime
    address: str = Field(description="Where it will be delivered, from the user's profile")
    needs_second_confirmation: bool = Field(
        description="True: the order is large, so place_order will ask for a second yes"
    )
    over_budget: bool = Field(description="A warning to pass on. It does not block the order")
    over_budget_by: Rupees
    deliver_at: datetime | None = Field(
        description="When a scheduled order is delivered, in UTC. Null means right away"
    )
    deliver_at_ist: str | None = Field(
        description="The same time in India. Show the user this full date and time with the bill"
    )
    replaces_order_id: UUID | None = Field(
        description="Set for a new time: the order that is cancelled when this one is placed"
    )
    schedule_from: datetime = Field(description="The earliest time that can be scheduled now")
    schedule_until: datetime = Field(description="The latest time that can be scheduled now")


class PlaceOrderResult(Output):
    placed: bool = Field(description="True only if an order now exists")
    status: Literal["PLACED", "SCHEDULED", "NEEDS_SECOND_CONFIRMATION"]
    deliver_at_ist: str | None = Field(description="Set when status is SCHEDULED")
    replaced_order_id: UUID | None = Field(description="The order this one was a new time for")
    order_id: UUID | None = Field(description="Null if not placed")
    total: Rupees
    next_confirmation_id: str | None = Field(
        description="Null if placed. Otherwise, for place_order after the user says yes again"
    )
    message: str


class OrderItemResult(Output):
    dish_id: str
    name: str
    price: Rupees
    quantity: int


class OrderEventResult(Output):
    status: str
    created_at: datetime


class OrderResult(Output):
    order_id: UUID
    status: str = Field(
        description="SCHEDULED, PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED, "
        "CANCELLED or SCHEDULE_FAILED (its time came, but it could not be placed: see reason)"
    )
    restaurant: RestaurantName
    total: Rupees
    address: str
    created_at: datetime
    deliver_at: datetime | None = Field(description="In UTC. Null unless it was scheduled")
    deliver_at_ist: str | None = Field(description="What the user agreed to, in India's time")
    expected_at_ist: str | None = Field(description="When it should arrive now")
    is_late: bool = Field(description="True: it will arrive later than agreed. Tell the user")
    reason: str | None = Field(description="Why it was not placed, or was cancelled for the user")
    items: list[OrderItemResult]
    history: list[OrderEventResult] = Field(description="Every status so far, oldest first")


class PastItemResult(Output):
    dish_id: str
    name: str
    quantity: int


class PastOrderResult(Output):
    order_id: UUID
    restaurant: RestaurantName
    total: Rupees
    created_at: datetime
    items: list[PastItemResult]


class UsualDishResult(Output):
    dish_id: str
    name: str
    restaurant: RestaurantName
    times_ordered: int
    last_quantity: int = Field(description="How many the user took the last time")
    price: int = Field(description="Today's price in Indian rupees")
    can_order: bool = Field(description="False: closed, or not allowed for this user. See problem")
    problem: str | None


class UpcomingResult(Output):
    order_id: UUID
    status: str = Field(description="SCHEDULED, or SCHEDULE_FAILED: not placed, see reason")
    restaurant: RestaurantName
    total: Rupees
    deliver_at_ist: str
    reason: str | None


class ActiveResult(Output):
    order_id: UUID
    status: str = Field(description="It can be cancelled while it is PLACED or ACCEPTED")
    restaurant: RestaurantName
    total: Rupees


class HistoryResult(Output):
    active: list[ActiveResult] = Field(description="On their way now, newest first")
    upcoming: list[UpcomingResult] = Field(description="Scheduled orders, the next one first")
    orders: list[PastOrderResult] = Field(description="Up to 5 delivered orders, newest first")
    usual: list[UsualDishResult] = Field(description="Up to 3 dishes, the most ordered first")


class AllergiesResult(Output):
    allergens: list[str] = Field(description="Every allergy now in the profile")
