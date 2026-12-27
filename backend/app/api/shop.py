from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import Field

from app.api.deps import CurrentUser, SessionDep
from app.schemas import (
    AddItemIn,
    CartOut,
    Id,
    MenuOut,
    NewTimeIn,
    OrderDetail,
    OrderOut,
    PlacedOut,
    PlaceOrderIn,
    PreviewIn,
    PreviewOut,
    QuantityIn,
    SearchOut,
    SecondConfirmationOut,
)
from app.services import cart, orders, search

router = APIRouter(prefix="/api")


class SearchQuery(search.Filters):
    model_config = {"extra": "forbid"}

    limit: Annotated[int, Field(ge=1, le=100)] = 20


@router.get("/search")
def search_dishes(
    filters: Annotated[SearchQuery, Query()], user: CurrentUser, session: SessionDep
) -> SearchOut:
    return search.search(session, user, filters)


@router.get("/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: Id, user: CurrentUser, session: SessionDep) -> MenuOut:
    return search.get_menu(session, user, restaurant_id)


@router.get("/cart")
def get_cart(user: CurrentUser, session: SessionDep) -> CartOut:
    return cart.get_cart(session, user)


@router.post("/cart/items")
def add_item(body: AddItemIn, user: CurrentUser, session: SessionDep) -> CartOut:
    return cart.add_item(session, user, body.dish_id, body.quantity)


@router.patch("/cart/items/{dish_id}")
def set_quantity(dish_id: Id, body: QuantityIn, user: CurrentUser, session: SessionDep) -> CartOut:
    return cart.set_quantity(session, user, dish_id, body.quantity)


@router.delete("/cart")
def clear_cart(user: CurrentUser, session: SessionDep) -> CartOut:
    return cart.clear_cart(session, user)


@router.post("/orders/preview")
def preview_order(
    user: CurrentUser, session: SessionDep, body: PreviewIn | None = None
) -> PreviewOut:
    return orders.preview_order(session, user, body.deliver_at if body else None)


@router.post("/orders", status_code=201)
def place_order(
    body: PlaceOrderIn, user: CurrentUser, session: SessionDep, response: Response
) -> PlacedOut | SecondConfirmationOut:
    result = orders.place_order(session, user, body.confirmation_id)
    if not result.placed:
        response.status_code = 200  # 201 would say that an order was created
    return result


@router.get("/orders")
def list_orders(user: CurrentUser, session: SessionDep) -> list[OrderOut]:
    return orders.list_orders(session, user)


@router.get("/orders/{order_id}")
def get_order(order_id: UUID, user: CurrentUser, session: SessionDep) -> OrderDetail:
    return orders.get_order(session, user, order_id)


@router.post("/orders/{order_id}/new-time")
def preview_new_time(
    order_id: UUID, body: NewTimeIn, user: CurrentUser, session: SessionDep
) -> PreviewOut:
    """A bill for another time. The order moves only when its confirmation_id is placed."""
    return orders.preview_new_time(session, user, order_id, body.deliver_at)


@router.post("/orders/{order_id}/cancel")
def cancel_order(order_id: UUID, user: CurrentUser, session: SessionDep) -> OrderDetail:
    return orders.cancel_order(session, user, order_id)
