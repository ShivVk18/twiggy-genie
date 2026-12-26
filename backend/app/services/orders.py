"""Preview, place, follow and cancel orders. place_order is the only way to create one."""

import secrets
from datetime import datetime, timedelta
from uuid import UUID

from sqlmodel import Session, col, select, update

from app.config import get_settings
from app.db import transaction
from app.models import Confirmation, Order, OrderEvent, OrderItem, Restaurant, User, utcnow
from app.schemas import OrderDetail, OrderEventOut, OrderLine, OrderOut, PreviewOut, RestaurantBrief
from app.services.cart import (
    cart_hash,
    cart_out,
    check_dish,
    delivery_address,
    empty_cart,
    lines_total,
    lock_cart,
    read_lines,
)
from app.services.errors import AppError

CONFIRMATION_LIFETIME = timedelta(minutes=10)

# Every allowed move. Anything not listed is refused.
MOVES: dict[str, tuple[str, ...]] = {
    "PLACED": ("ACCEPTED", "CANCELLED"),
    "ACCEPTED": ("PREPARING", "CANCELLED"),
    "PREPARING": ("OUT_FOR_DELIVERY",),
    "OUT_FOR_DELIVERY": ("DELIVERED",),
    "DELIVERED": (),
    "CANCELLED": (),
}


def _next_status(status: str) -> str | None:
    """Where the simulator takes an order next. It never cancels one."""
    return next((move for move in MOVES[status] if move != "CANCELLED"), None)


def _set_status(session: Session, order: Order, status: str, now: datetime) -> None:
    """Record a status, and when the next one is due."""
    order.status = status
    order.next_step_at = (
        now + timedelta(seconds=get_settings().sim_step_seconds) if _next_status(status) else None
    )
    session.add(order)
    session.add(OrderEvent(order_id=order.id, status=status, created_at=now))


def move_order(session: Session, order: Order, status: str, now: datetime) -> None:
    """The caller must hold a lock on the order's row."""
    if status not in MOVES[order.status]:
        raise AppError("INVALID_MOVE", f"An order cannot go from {order.status} to {status}")
    _set_status(session, order, status, now)


def preview_order(session: Session, user: User) -> PreviewOut:
    """Show the bill and save what the user is about to agree to. This places nothing."""
    with transaction(session):
        lock_cart(session, user)
        lines = read_lines(session, user)
        if not lines:
            raise AppError("CART_EMPTY", "Your cart is empty")
        for _, dish, restaurant in lines:
            check_dish(user, dish, restaurant)
        confirmation = Confirmation(
            id="cnf_" + secrets.token_urlsafe(16),
            user_id=user.id,
            cart_hash=cart_hash(user, lines),
            total=lines_total(lines),
            expires_at=utcnow() + CONFIRMATION_LIFETIME,
        )
        session.add(confirmation)
        return PreviewOut(
            confirmation_id=confirmation.id,
            expires_at=confirmation.expires_at,
            address=delivery_address(user),
            **cart_out(user, lines).model_dump(),
        )


def place_order(session: Session, user: User, confirmation_id: str) -> OrderDetail:
    """One transaction: if any step fails, nothing changes, not even the confirmation."""
    now = utcnow()
    with transaction(session):
        # One UPDATE checks and uses it, so two requests can never both succeed.
        agreed_hash = session.exec(
            update(Confirmation)
            .where(
                col(Confirmation.id) == confirmation_id,
                col(Confirmation.user_id) == user.id,
                col(Confirmation.used_at).is_(None),
                col(Confirmation.expires_at) > now,
            )
            .values(used_at=now)
            .returning(col(Confirmation.cart_hash))
        ).scalar_one_or_none()
        if agreed_hash is None:
            raise AppError(
                "INVALID_CONFIRMATION",
                "This confirmation is wrong, expired or already used. Preview the order again",
            )

        lock_cart(session, user)
        session.refresh(user)  # the address may have changed since this request began
        lines = read_lines(session, user)
        if cart_hash(user, lines) != agreed_hash:
            raise AppError(
                "CART_CHANGED", "Your cart, a price or your address changed. Preview it again"
            )
        for _, dish, restaurant in lines:
            check_dish(user, dish, restaurant)

        order = Order(
            user_id=user.id,
            restaurant_id=lines[0][2].id,
            status="PLACED",
            total=lines_total(lines),
            address=delivery_address(user),
            created_at=now,
        )
        _set_status(session, order, "PLACED", now)
        session.add_all(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                quantity=item.quantity,
            )
            for item, dish, _ in lines
        )
        empty_cart(session, user)
        session.flush()
        return get_order(session, user, order.id)


def _order_out(order: Order, restaurant: Restaurant) -> OrderOut:
    return OrderOut(
        id=order.id,
        status=order.status,
        restaurant=RestaurantBrief(id=restaurant.id, name=restaurant.name),
        total=order.total,
        address=order.address,
        created_at=order.created_at,
    )


def _orders_of(user: User):
    return (
        select(Order, Restaurant)
        .join(Restaurant, col(Order.restaurant_id) == Restaurant.id)
        .where(Order.user_id == user.id)
        .execution_options(populate_existing=True)
    )


def list_orders(session: Session, user: User) -> list[OrderOut]:
    """Newest first."""
    rows = session.exec(_orders_of(user).order_by(col(Order.created_at).desc()))
    return [_order_out(order, restaurant) for order, restaurant in rows]


def _not_found(order_id: UUID) -> AppError:
    # The same answer for another user's order, so nobody learns that it exists.
    return AppError("ORDER_NOT_FOUND", f"You have no order {order_id}")


def get_order(session: Session, user: User, order_id: UUID) -> OrderDetail:
    row = session.exec(_orders_of(user).where(Order.id == order_id)).first()
    if row is None:
        raise _not_found(order_id)
    items = session.exec(
        select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.dish_id)
    )
    events = session.exec(
        select(OrderEvent).where(OrderEvent.order_id == order_id).order_by(col(OrderEvent.id))
    )
    return OrderDetail(
        **_order_out(*row).model_dump(),
        items=[OrderLine.model_validate(item) for item in items],
        history=[OrderEventOut.model_validate(event) for event in events],
    )


def cancel_order(session: Session, user: User, order_id: UUID) -> OrderDetail:
    with transaction(session):
        # Wait for the simulator if it holds this order, then read the status it left.
        order = session.exec(
            select(Order)
            .where(Order.id == order_id, Order.user_id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).first()
        if order is None:
            raise _not_found(order_id)
        if "CANCELLED" not in MOVES[order.status]:
            raise AppError("CANNOT_CANCEL", f"The order is already {order.status}")
        move_order(session, order, "CANCELLED", utcnow())
        session.flush()
        return get_order(session, user, order_id)


def advance_due_orders(session: Session, now: datetime) -> int:
    """Move every order whose time has come by one step. Returns how many moved."""
    with transaction(session):
        # Skip rows another worker, or a cancel, is holding. Skipped orders are due again next time.
        orders = session.exec(
            select(Order)
            .where(col(Order.next_step_at) <= now)
            .order_by(col(Order.next_step_at))
            .limit(100)
            .with_for_update(skip_locked=True)
            .execution_options(populate_existing=True)
        ).all()
        for order in orders:
            move_order(session, order, _next_status(order.status), now)
        return len(orders)
