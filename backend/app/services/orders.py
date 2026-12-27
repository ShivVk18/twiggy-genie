"""Preview, place, follow and cancel orders. place_order is the only way to create one."""

import secrets
from datetime import datetime, timedelta
from threading import Event
from typing import Literal
from uuid import UUID

from sqlmodel import Session, col, func, select, update

from app.config import get_settings
from app.db import transaction
from app.models import (
    Confirmation,
    Dish,
    GroupCart,
    Order,
    OrderEvent,
    OrderItem,
    Restaurant,
    User,
    utcnow,
)
from app.schemas import (
    HistoryOut,
    OrderDetail,
    OrderEventOut,
    OrderLine,
    OrderOut,
    PastItem,
    PastOrder,
    PlacedOut,
    PreviewOut,
    RestaurantBrief,
    SecondConfirmationOut,
    UsualDish,
)
from app.services.cart import (
    cart_hash,
    cart_out,
    check_can_order,
    delivery_address,
    empty_cart,
    lines_total,
    lock_cart,
    read_lines,
)
from app.services.errors import AppError

CONFIRMATION_LIFETIME = timedelta(minutes=10)

# Wakes the simulator, which sleeps without touching the database. It works inside one process.
simulator_alarm = Event()
# An order this late was missed by the simulator, not only waiting for its turn.
LATE = timedelta(seconds=2)

# Every allowed move. Anything not listed is refused.
MOVES: dict[str, tuple[str, ...]] = {
    "PLACED": ("ACCEPTED", "CANCELLED"),
    "ACCEPTED": ("PREPARING", "CANCELLED"),
    "PREPARING": ("OUT_FOR_DELIVERY",),
    "OUT_FOR_DELIVERY": ("DELIVERED",),
    "DELIVERED": (),
    "CANCELLED": (),
}
FINAL = {status for status, moves in MOVES.items() if not moves}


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


def needs_second_yes(total: int) -> bool:
    return total > get_settings().second_confirmation_above


def add_confirmation(
    session: Session,
    user: User,
    agreed_hash: str,
    total: int,
    step: int,
    group_id: UUID | None = None,
) -> Confirmation:
    confirmation = Confirmation(
        id="cnf_" + secrets.token_urlsafe(16),
        user_id=user.id,
        group_id=group_id,
        cart_hash=agreed_hash,
        total=total,
        step=step,
        expires_at=utcnow() + CONFIRMATION_LIFETIME,
    )
    session.add(confirmation)
    return confirmation


def preview_order(session: Session, user: User) -> PreviewOut:
    """Show the bill and save what the user is about to agree to. This places nothing."""
    with transaction(session):
        lock_cart(session, user)
        lines = read_lines(session, user)
        if not lines:
            raise AppError("CART_EMPTY", "Your cart is empty")
        for _, dish, restaurant in lines:
            check_can_order(user, dish, restaurant, "preview")
        total = lines_total(lines)
        confirmation = add_confirmation(session, user, cart_hash(user, lines), total, step=1)
        # The budget is a warning. It never blocks.
        over_budget_by = max(0, total - user.budget) if user.budget else 0
        return PreviewOut(
            confirmation_id=confirmation.id,
            expires_at=confirmation.expires_at,
            address=delivery_address(user),
            needs_second_confirmation=needs_second_yes(total),
            over_budget=over_budget_by > 0,
            over_budget_by=over_budget_by,
            **cart_out(user, lines).model_dump(),
        )


def bill_state(
    session: Session, user: User, confirmation_id: str
) -> Literal["open", "changed", "expired"]:
    """Would a yes still place the order that this confirmation is for?"""
    confirmation = session.get(Confirmation, confirmation_id)
    if (
        confirmation is None
        or confirmation.user_id != user.id
        or confirmation.used_at is not None
        or confirmation.expires_at <= utcnow()
    ):
        return "expired"
    same = cart_hash(user, read_lines(session, user)) == confirmation.cart_hash
    return "open" if same else "changed"


def place_order(
    session: Session, user: User, confirmation_id: str
) -> PlacedOut | SecondConfirmationOut:
    """For a large order, the first yes only earns a second confirmation id."""
    result = _place(session, user, confirmation_id)
    if result.placed:
        simulator_alarm.set()  # only now: before the commit, the simulator could not see it
    return result


def use_confirmation(
    session: Session,
    user: User,
    confirmation_id: str,
    now: datetime,
    group_id: UUID | None = None,
):
    """Its cart_hash and step. A group's id works only for that group, and never for a cart."""
    # One UPDATE checks and uses it, so two requests can never both succeed.
    used = session.exec(
        update(Confirmation)
        .where(
            col(Confirmation.id) == confirmation_id,
            col(Confirmation.user_id) == user.id,
            col(Confirmation.group_id).is_not_distinct_from(group_id),
            col(Confirmation.used_at).is_(None),
            col(Confirmation.expires_at) > now,
        )
        .values(used_at=now)
        .returning(col(Confirmation.cart_hash), col(Confirmation.step))
    ).one_or_none()
    if used is None:
        raise AppError(
            "INVALID_CONFIRMATION",
            "This confirmation is wrong, expired or already used. Preview the order again",
        )
    return used


def second_confirmation(
    session: Session, user: User, agreed_hash: str, total: int, group_id: UUID | None = None
) -> SecondConfirmationOut:
    """What the first yes to a large order earns."""
    second = add_confirmation(session, user, agreed_hash, total, step=2, group_id=group_id)
    limit = get_settings().second_confirmation_above
    return SecondConfirmationOut(
        total=total,
        message=f"Not placed yet. The total is ₹{total:,}, which is above ₹{limit:,}. "
        "Ask the user again, then use the new confirmation_id",
        confirmation_id=second.id,
        expires_at=second.expires_at,
    )


def create_order(
    session: Session,
    user: User,
    restaurant: Restaurant,
    dishes: list[tuple[Dish, int]],
    total: int,
    now: datetime,
) -> Order:
    """The caller has made every check, in the same transaction. Each dish comes once."""
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total=total,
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
            quantity=quantity,
        )
        for dish, quantity in dishes
    )
    return order


def _place(session: Session, user: User, confirmation_id: str) -> PlacedOut | SecondConfirmationOut:
    """One transaction: if any step fails, nothing changes, not even the confirmation."""
    now = utcnow()
    with transaction(session):
        used = use_confirmation(session, user, confirmation_id, now)
        lock_cart(session, user)
        lines = read_lines(session, user)
        if cart_hash(user, lines) != used.cart_hash:
            raise AppError(
                "CART_CHANGED", "Your cart, a price or your address changed. Preview it again"
            )
        for _, dish, restaurant in lines:
            check_can_order(user, dish, restaurant, "place")

        total = lines_total(lines)
        if needs_second_yes(total) and used.step != 2:
            return second_confirmation(session, user, used.cart_hash, total)

        dishes = [(dish, item.quantity) for item, dish, _ in lines]
        order = create_order(session, user, lines[0][2], dishes, total, now)
        empty_cart(session, user)
        session.flush()
        return PlacedOut(**get_order(session, user, order.id).model_dump())


def _order_out(order: Order, restaurant: Restaurant) -> OrderOut:
    if order.next_step_at and order.next_step_at < utcnow() - LATE:
        # Placed in another process, such as the old version during a redeploy.
        simulator_alarm.set()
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


def latest_order(session: Session, user: User) -> OrderDetail:
    orders = list_orders(session, user)
    if not orders:
        raise AppError("NO_ORDERS", "You have not ordered anything yet")
    return get_order(session, user, orders[0].id)


def order_history(session: Session, user: User) -> HistoryOut:
    """The latest delivered orders, and the dishes ordered most often, the first being the usual.

    Without group orders: what friends ate is not this user's usual.
    """
    group_orders = select(GroupCart.order_id).where(col(GroupCart.order_id).is_not(None))
    rows = session.exec(
        select(OrderItem, Order, Dish, Restaurant)
        .join(Order, col(OrderItem.order_id) == Order.id)
        .join(Dish, col(OrderItem.dish_id) == Dish.id)
        .join(Restaurant, col(Order.restaurant_id) == Restaurant.id)
        .where(
            Order.user_id == user.id,
            Order.status == "DELIVERED",
            col(Order.id).not_in(group_orders),
        )
        .order_by(col(Order.created_at).desc(), OrderItem.dish_id)
        .execution_options(populate_existing=True)
    ).all()
    past: dict[UUID, PastOrder] = {}
    usual: dict[str, UsualDish] = {}
    for item, order, dish, restaurant in rows:
        brief = RestaurantBrief(id=restaurant.id, name=restaurant.name)
        if order.id not in past:
            past[order.id] = PastOrder(
                id=order.id,
                restaurant=brief,
                total=order.total,
                created_at=order.created_at,
                items=[],
            )
        past[order.id].items.append(
            PastItem(dish_id=item.dish_id, name=item.name, quantity=item.quantity)
        )
        if dish.id not in usual:
            problem = None
            try:
                check_can_order(user, dish, restaurant, "history")
            except AppError as error:
                problem = error.message
            usual[dish.id] = UsualDish(
                dish_id=dish.id,
                name=dish.name,
                restaurant=brief,
                times_ordered=0,
                last_quantity=item.quantity,
                price=dish.price,
                can_order=problem is None,
                problem=problem,
            )
        usual[dish.id].times_ordered += 1
    # Sorting keeps the order of equals, so of two dishes ordered as often, the later one wins.
    most = sorted(usual.values(), key=lambda dish: -dish.times_ordered)
    return HistoryOut(orders=list(past.values())[:5], usual=most[:3])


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


def next_step_due(session: Session) -> datetime | None:
    """When the simulator is needed again. None when no order is on its way."""
    return session.exec(select(func.min(Order.next_step_at))).one()
