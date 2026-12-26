"""What the tools return. Fields are listed one by one, so nothing else can get out.

Each model is filled from a service's answer, which it copies only the listed fields from.
"""

from datetime import datetime, time
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

Rupees = Annotated[int, Field(description="Indian rupees")]
Minutes = Annotated[int | None, Field(description="Estimated delivery time in minutes")]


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


class MenuResult(RestaurantResult):
    opens_at: time
    closes_at: time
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


class PlaceOrderResult(Output):
    placed: bool = Field(description="True only if an order now exists")
    status: Literal["PLACED", "NEEDS_SECOND_CONFIRMATION"]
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
        description="PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED or CANCELLED"
    )
    restaurant: RestaurantName
    total: Rupees
    address: str
    created_at: datetime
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


class HistoryResult(Output):
    orders: list[PastOrderResult] = Field(description="Up to 5 delivered orders, newest first")
    usual: list[UsualDishResult] = Field(description="Up to 3 dishes, the most ordered first")


class AllergiesResult(Output):
    allergens: list[str] = Field(description="Every allergy now in the profile")
