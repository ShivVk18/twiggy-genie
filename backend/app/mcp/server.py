"""The MCP server. Each tool gets the user from the token, calls a service and returns the result.

No business rules here: those are in app/services.
"""

from collections.abc import Callable
from typing import Annotated
from uuid import UUID

from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.tools import Tool
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field
from starlette.applications import Starlette

from app.config import get_settings
from app.mcp.auth import TokenChecker, signed_in
from app.mcp.schemas import (
    ActiveResult,
    AllergiesResult,
    CartResult,
    HistoryResult,
    MenuResult,
    OrderResult,
    PastOrderResult,
    PlaceOrderResult,
    PreviewResult,
    RestaurantsResult,
    SearchResult,
    UpcomingResult,
    UsualDishResult,
)
from app.schemas import Allergens, Id, OrderDetail, PlacedOut
from app.services import cart, orders, profile, search
from app.services.cart import MAX_QUANTITY
from app.services.profile import ALLERGENS

INSTRUCTIONS = """\
Twiggy Genie orders food for the signed-in user, in their own city.
Usual order: search_restaurants, get_menu, add_to_cart, preview_order, place_order, track_order.
To see every restaurant instead of dishes, use list_restaurants.
Show the user the preview_order bill and get a clear yes before place_order.
The user's diet and allergies are enforced by the server and cannot be overridden.
The delivery address comes from the user's profile and cannot be set here.
To deliver later, give preview_order the time as deliver_at. The server works out the date.
Prices are in Indian rupees."""

READS = ToolAnnotations(read_only_hint=True, open_world_hint=False)
ADDS = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
REPLACES = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
)
# A real effect that cannot be undone by calling again.
ACTS = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)

DELIVER_AT = Field(
    max_length=1000,
    description="When to deliver, in the user's own words, such as 'kal raat 8 baje' or "
    "'Sunday 1 pm'. Do not work out the date, and do not add am or pm that the user did not "
    "say: the server does the first and asks about the second",
)
DishId = Annotated[Id, Field(description="A dish id, such as D0001")]
Spice = Annotated[int | None, Field(ge=0, le=5)]

TOOLS: list[Tool] = []


def tool(title: str, annotations: ToolAnnotations) -> Callable[[Callable], Callable]:
    """Like the SDK's @mcp.tool(), but an input the tool does not have is an error.

    The SDK ignores those. Ignoring a misspelled "exclude_alergens" would be a safety risk.
    """

    def register(fn: Callable) -> Callable:
        made = Tool.from_function(fn, title=title, annotations=annotations)

        class Strict(made.fn_metadata.arg_model, extra="forbid"):
            pass

        made.fn_metadata.arg_model = Strict
        made.parameters["additionalProperties"] = False
        TOOLS.append(made)
        return fn

    return register


@tool("Search restaurants", READS)
def search_restaurants(
    query: Annotated[
        str | None,
        Field(
            max_length=100,
            description="Words from a dish, cuisine or restaurant name. For taste, price or time "
            "use the other filters",
        ),
    ] = None,
    cuisine: Annotated[str | None, Field(max_length=100, description="Such as Chinese")] = None,
    veg_only: Annotated[bool, Field(description="Only vegetarian dishes")] = False,
    jain_only: Annotated[bool, Field(description="Only Jain-friendly dishes")] = False,
    max_price: Annotated[
        int | None, Field(ge=0, le=1_000_000, description="Highest price of one dish, in rupees")
    ] = None,
    min_rating: Annotated[
        float | None, Field(ge=0, le=5, description="Lowest dish rating, 0 to 5")
    ] = None,
    max_eta: Annotated[
        int | None, Field(ge=0, le=1440, description="Longest delivery time, in minutes")
    ] = None,
    min_spice: Annotated[Spice, Field(description="Lowest spice level, 0 to 5")] = None,
    max_spice: Annotated[Spice, Field(description="Highest spice level, 0 to 5")] = None,
    exclude_allergens: Annotated[
        Allergens | None,
        Field(
            description=f"Leave out dishes with any of these: {', '.join(ALLERGENS)}. "
            "The user's own allergies are always left out, so do not repeat them"
        ),
    ] = None,
    limit: Annotated[int, Field(ge=1, le=50, description="Most dishes to return")] = 10,
) -> SearchResult:
    """Find dishes that open restaurants in the user's city can deliver. Start here.

    The city is already set and is not an input. Every filter is optional. Dishes the user's diet
    or allergies rule out are left out and counted.
    """
    with signed_in() as (session, user):
        filters = search.Filters(
            query=query,
            cuisine=cuisine,
            veg_only=veg_only,
            jain_only=jain_only,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            min_spice=min_spice,
            max_spice=max_spice,
            exclude_allergens=exclude_allergens or [],
            limit=limit,
        )
        result = SearchResult.model_validate(search.search(session, user, filters))
    shown = sum(len(restaurant.dishes) for restaurant in result.restaurants)
    if shown < result.total_dishes:
        result.more = (
            f"Showing {shown} of {result.total_dishes} dishes. Add filters, or raise limit (up to "
            "50), to see others."
        )
    return result


@tool("List restaurants", READS)
def list_restaurants(
    cuisine: Annotated[
        str | None, Field(max_length=100, description="Only this cuisine, such as Chinese")
    ] = None,
) -> RestaurantsResult:
    """List every restaurant in the user's city, open or closed, without dishes.

    Use it when the user asks which restaurants there are. To find food, use search_restaurants.
    """
    with signed_in() as (session, user):
        return RestaurantsResult.model_validate(search.list_restaurants(session, user, cuisine))


@tool("Get a menu", READS)
def get_menu(
    restaurant_id: Annotated[Id, Field(description="A restaurant id, such as R001")],
) -> MenuResult:
    """Get every dish of one restaurant. Use it after search_restaurants, or with a known id.

    Dishes marked allowed: false cannot be ordered by this user.
    """
    with signed_in() as (session, user):
        return MenuResult.model_validate(search.get_menu(session, user, restaurant_id).restaurant)


@tool("Add to cart", ADDS)
def add_to_cart(
    dish_id: DishId,
    quantity: Annotated[
        int, Field(ge=1, le=MAX_QUANTITY, description="How many to add to those already there")
    ] = 1,
    exclude_allergens: Annotated[
        Allergens | None,
        Field(description="Refuse the dish if it has one of these, besides the user's allergies"),
    ] = None,
) -> CartResult:
    """Add a dish to the cart. Get its id from search_restaurants or get_menu first.

    A cart holds dishes from one restaurant. To change a quantity, use update_cart_item.
    """
    with signed_in() as (session, user):
        return CartResult.model_validate(
            cart.add_item(session, user, dish_id, quantity, exclude_allergens or [])
        )


@tool("View cart", READS)
def view_cart() -> CartResult:
    """See what is in the cart and the total. To order it, call preview_order next."""
    with signed_in() as (session, user):
        return CartResult.model_validate(cart.get_cart(session, user))


@tool("Change a cart item", REPLACES)
def update_cart_item(
    dish_id: DishId,
    quantity: Annotated[
        int, Field(ge=0, le=MAX_QUANTITY, description="The new quantity. 0 removes the dish")
    ],
) -> CartResult:
    """Set the quantity of a dish that is already in the cart, for example "make it two".

    To swap a dish, set the old one to 0, then call add_to_cart with the new one.
    """
    with signed_in() as (session, user):
        return CartResult.model_validate(cart.set_quantity(session, user, dish_id, quantity))


@tool("Empty the cart", REPLACES)
def clear_cart() -> CartResult:
    """Remove everything from the cart. Only after the user has agreed to lose what is in it."""
    with signed_in() as (session, user):
        return CartResult.model_validate(cart.clear_cart(session, user))


@tool("Preview the order", ADDS)
def preview_order(
    deliver_at: Annotated[str | None, DELIVER_AT] = None,
) -> PreviewResult:
    """Get the final bill, the address and a confirmation_id. This does not place an order.

    Call it when the cart is ready. Show the user the items, total and address, and ask for a yes.
    After any change to the cart, call it again. Without deliver_at the order is for right away.
    With it, show the user the full date and time too. A new time needs a new preview and yes.
    """
    with signed_in() as (session, user):
        return PreviewResult.model_validate(orders.preview_order(session, user, deliver_at))


@tool("Preview a new time", ADDS)
def preview_new_time(
    order_id: Annotated[UUID, Field(description="A SCHEDULED order, from get_order_history")],
    deliver_at: Annotated[str, DELIVER_AT],
) -> PreviewResult:
    """Get the bill for moving a scheduled order to another time. This changes nothing yet.

    Show the bill and the new time, and ask for a yes. place_order then saves the new order and
    cancels the old one together. Only a SCHEDULED order can move, not one already PLACED.
    """
    with signed_in() as (session, user):
        return PreviewResult.model_validate(
            orders.preview_new_time(session, user, order_id, deliver_at)
        )


@tool("Place the order", ACTS)
def place_order(
    confirmation_id: Annotated[
        Id, Field(description="From preview_order, or next_confirmation_id from place_order")
    ],
) -> PlaceOrderResult:
    """Place the order. Only after the user has seen preview_order and clearly said yes.

    Check "placed" in the result. If it is false, no order exists: the total is large, so ask the
    user again, and only after a second yes call this with next_confirmation_id.
    """
    with signed_in() as (session, user):
        result = orders.place_order(session, user, confirmation_id)
    if isinstance(result, PlacedOut) and result.status == "SCHEDULED":
        moved = " The order it replaces is cancelled." if result.replaced_order_id else ""
        return PlaceOrderResult(
            placed=True,
            status="SCHEDULED",
            order_id=result.id,
            total=result.total,
            next_confirmation_id=None,
            deliver_at_ist=result.deliver_at_ist,
            replaced_order_id=result.replaced_order_id,
            message=f"Order scheduled with {result.restaurant.name} for {result.deliver_at_ist}, "
            f"₹{result.total:,}.{moved} The restaurant gets it shortly before. Until then "
            "cancel_order cancels it, and preview_new_time moves it.",
        )
    if isinstance(result, PlacedOut):
        return PlaceOrderResult(
            placed=True,
            status="PLACED",
            order_id=result.id,
            total=result.total,
            next_confirmation_id=None,
            deliver_at_ist=None,
            replaced_order_id=None,
            message=f"Order placed with {result.restaurant.name} for ₹{result.total:,}. "
            "Use track_order to follow it.",
        )
    return PlaceOrderResult(
        placed=False,
        status="NEEDS_SECOND_CONFIRMATION",
        order_id=None,
        total=result.total,
        next_confirmation_id=result.confirmation_id,
        deliver_at_ist=None,
        replaced_order_id=None,
        message=f"NOT PLACED YET. No order exists. The total is ₹{result.total:,}, which is large "
        "enough to need a second yes. Ask the user again. Only if they say yes, call place_order "
        "with next_confirmation_id.",
    )


def order_result(order: OrderDetail) -> OrderResult:
    return OrderResult(order_id=order.id, **order.model_dump(exclude={"id"}))


@tool("Track an order", READS)
def track_order(
    order_id: Annotated[
        UUID | None, Field(description="From place_order. Leave it out for the latest order")
    ] = None,
) -> OrderResult:
    """See an order's status, items and history. Use it after place_order."""
    with signed_in() as (session, user):
        if order_id is None:
            return order_result(orders.latest_order(session, user))
        return order_result(orders.get_order(session, user, order_id))


@tool("Get past orders", READS)
def get_order_history() -> HistoryResult:
    """Get past, scheduled and active orders, and the user's usual dishes. Use it for "my usual",
    "last time" or "my order for Sunday".

    Suggest a usual dish only if can_order is true. Then add it to the cart and preview as always.
    """
    with signed_in() as (session, user):
        history = orders.order_history(session, user)
        upcoming = orders.upcoming_orders(session, user)
        active = orders.active_orders(session, user)
    return HistoryResult(
        active=[
            ActiveResult(order_id=order.id, **order.model_dump(exclude={"id"})) for order in active
        ],
        upcoming=[
            UpcomingResult(order_id=order.id, **order.model_dump(exclude={"id"}))
            for order in upcoming
        ],
        orders=[
            PastOrderResult(order_id=order.id, **order.model_dump(exclude={"id"}))
            for order in history.orders
        ],
        usual=[UsualDishResult.model_validate(dish) for dish in history.usual],
    )


@tool("Save allergies", ADDS)
def save_allergies(
    allergens: Annotated[
        Allergens, Field(min_length=1, description=f"Any of: {', '.join(ALLERGENS)}")
    ],
) -> AllergiesResult:
    """Add allergies to the user's profile. Only when the user asks. It cannot remove any."""
    with signed_in() as (session, user):
        return AllergiesResult(allergens=profile.add_allergies(session, user, allergens))


@tool("Cancel an order", ACTS)
def cancel_order(
    order_id: Annotated[UUID, Field(description="From place_order or track_order")],
) -> OrderResult:
    """Cancel an order for good. Only after the user has clearly asked for it.

    It works while the order is SCHEDULED, PLACED or ACCEPTED, not once the restaurant is preparing
    it.
    """
    with signed_in() as (session, user):
        return order_result(orders.cancel_order(session, user, order_id))


mcp = MCPServer(
    "twiggy-genie",
    title="Twiggy Genie",
    instructions=INSTRUCTIONS,
    version="0.1.0",
    tools=TOOLS,
    token_verifier=TokenChecker(),
    auth=AuthSettings(
        issuer_url=get_settings().public_url,
        # Setting this would tell clients to sign in with OAuth, which this server does not have.
        resource_server_url=None,
    ),
    log_level=None,  # app/main.py sets up the logs
)


def http_app() -> Starlette:
    """The app that serves /mcp. mcp.session_manager belongs to the last one made."""
    settings = get_settings()
    url = settings.public_url
    local = ["localhost:*", "127.0.0.1:*", "[::1]:*"]
    security = TransportSecuritySettings(
        allowed_hosts=[settings.public_host, f"{settings.public_host}:*", *local],
        # Only browsers send an Origin.
        allowed_origins=[str(url).removesuffix("/"), *(f"http://{host}" for host in local)],
    )
    return mcp.streamable_http_app(
        streamable_http_path="/mcp",
        # Each request stands alone, so a restart or a second worker loses nothing.
        stateless_http=True,
        transport_security=security,
    )
