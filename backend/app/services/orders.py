"""Preview, place, follow and cancel orders. place_order is the only way to create one.

A scheduled order waits as SCHEDULED until release_at. release_due_orders then makes it PLACED, and
from there it is an order like any other.
"""

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from threading import Event
from typing import Literal
from uuid import UUID

from sqlmodel import Session, col, func, or_, select, update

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
    ReleasedOut,
    RestaurantBrief,
    SecondConfirmationOut,
    UsualDish,
)
from app.services.cart import (
    Line,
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
from app.services.geo import eta_minutes
from app.services.guardrails import check_dish, log_blocks
from app.services.schedule import (
    check_open_at,
    check_time,
    earliest,
    in_words,
    latest,
    read_time,
    release_time,
)

logger = logging.getLogger(__name__)

CONFIRMATION_LIFETIME = timedelta(minutes=10)

# Wakes the simulator, which sleeps without touching the database. It works inside one process.
simulator_alarm = Event()
# An order this late was missed by the simulator, not only waiting for its turn.
LATE = timedelta(seconds=2)
# Released this much after its time, an order gets an honest new delivery time.
RELEASED_LATE = timedelta(minutes=1)
# How long the user is told about a scheduled order that could not be placed.
SHOW_FAILED_FOR = timedelta(hours=24)

# Every allowed move. Anything not listed is refused.
MOVES: dict[str, tuple[str, ...]] = {
    "SCHEDULED": ("PLACED", "SCHEDULE_FAILED", "CANCELLED"),
    "SCHEDULE_FAILED": (),
    "PLACED": ("ACCEPTED", "CANCELLED"),
    "ACCEPTED": ("PREPARING", "CANCELLED"),
    "PREPARING": ("OUT_FOR_DELIVERY",),
    "OUT_FOR_DELIVERY": ("DELIVERED",),
    "DELIVERED": (),
    "CANCELLED": (),
}
TOO_LATE = {
    "PREPARING": "already being prepared",
    "OUT_FOR_DELIVERY": "already out for delivery",
    "DELIVERED": "already delivered",
    "CANCELLED": "already cancelled",
    "SCHEDULE_FAILED": "not placed, so there is nothing to cancel",
}
FINAL = {status for status, moves in MOVES.items() if not moves}


def _next_status(status: str) -> str | None:
    """Where the simulator takes an order next. It never cancels one, and never releases one."""
    if status == "SCHEDULED":
        return None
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


@dataclass(frozen=True)
class Schedule:
    """The time the user agreed to, and when the kitchen has to be told."""

    deliver_at: datetime
    release_at: datetime
    eta_minutes: int


def add_confirmation(
    session: Session,
    user: User,
    agreed_hash: str,
    total: int,
    step: int,
    group_id: UUID | None = None,
    deliver_at: datetime | None = None,
    replaces: UUID | None = None,
) -> Confirmation:
    confirmation = Confirmation(
        id="cnf_" + secrets.token_urlsafe(16),
        user_id=user.id,
        group_id=group_id,
        deliver_at=deliver_at,
        replaces_order_id=replaces,
        cart_hash=agreed_hash,
        total=total,
        step=step,
        expires_at=utcnow() + CONFIRMATION_LIFETIME,
    )
    session.add(confirmation)
    return confirmation


def _slowest(user: User, lines: list[Line]) -> int:
    """Minutes until all of it can be there."""
    return eta_minutes(user, lines[0][2], max(dish.prep_minutes for _, dish, _ in lines))


def preview_order(session: Session, user: User, deliver_at: str | None = None) -> PreviewOut:
    """Show the bill and save what the user is about to agree to. This places nothing.

    deliver_at is a time in the user's own words. Without it, the order is for right away.
    """
    now = utcnow()
    at = read_time(deliver_at, now)
    with transaction(session):
        lock_cart(session, user)
        lines = read_lines(session, user)
        if not lines:
            raise AppError("CART_EMPTY", "Your cart is empty")
        return _preview(session, user, lines, at, now)


def preview_new_time(session: Session, user: User, order_id: UUID, deliver_at: str) -> PreviewOut:
    """The bill of a scheduled order for another time. The order stays as it is until the yes."""
    now = utcnow()
    at = read_time(deliver_at, now)
    if at is None:
        raise AppError(
            "SCHEDULE_UNCLEAR",
            "A scheduled order can only move to another time. To have it now, cancel it and order "
            "again",
        )
    with transaction(session):
        order = _lock_order(session, user, order_id)
        session.refresh(user, with_for_update={"read": True})
        _require_movable(order)
        return _preview(session, user, _order_lines(session, order), at, now, replaces=order.id)


def _preview(
    session: Session,
    user: User,
    lines: list[Line],
    at: datetime | None,
    now: datetime,
    replaces: UUID | None = None,
) -> PreviewOut:
    if at is not None:
        check_time(at, now)
    for _, dish, restaurant in lines:
        check_can_order(user, dish, restaurant, "preview", at)
    if at is not None:
        release_time(at, _slowest(user, lines), now)
    # The time is part of what is agreed to: a bill for any other time is no longer worth a yes.
    session.exec(
        update(Confirmation)
        .where(
            col(Confirmation.user_id) == user.id,
            col(Confirmation.group_id).is_(None),
            col(Confirmation.replaces_order_id).is_not_distinct_from(replaces),
            col(Confirmation.deliver_at).is_distinct_from(at),
            col(Confirmation.used_at).is_(None),
        )
        .values(used_at=now)
    )
    total = lines_total(lines)
    agreed = cart_hash(user, lines, deliver_at=at)
    confirmation = add_confirmation(
        session, user, agreed, total, step=1, deliver_at=at, replaces=replaces
    )
    # The budget is a warning. It never blocks.
    over_budget_by = max(0, total - user.budget) if user.budget else 0
    return PreviewOut(
        confirmation_id=confirmation.id,
        expires_at=confirmation.expires_at,
        address=delivery_address(user),
        needs_second_confirmation=needs_second_yes(total),
        over_budget=over_budget_by > 0,
        over_budget_by=over_budget_by,
        deliver_at=at,
        deliver_at_ist=in_words(at) if at else None,
        replaces_order_id=replaces,
        schedule_from=earliest(now),
        schedule_until=latest(now),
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
    if confirmation.replaces_order_id:
        order = session.get(Order, confirmation.replaces_order_id, populate_existing=True)
        if order.status != "SCHEDULED":
            return "expired"
        lines = _order_lines(session, order)
    else:
        lines = read_lines(session, user)
    same = cart_hash(user, lines, deliver_at=confirmation.deliver_at) == confirmation.cart_hash
    return "open" if same else "changed"


def pending_bill(session: Session, confirmation_id: str) -> Confirmation | None:
    """What a yes would be for. Only for our own code: it has not checked whose it is."""
    return session.get(Confirmation, confirmation_id)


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
    """What was agreed to. A group's id works only for that group, and never for a cart."""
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
        .returning(
            col(Confirmation.cart_hash),
            col(Confirmation.step),
            col(Confirmation.deliver_at),
            col(Confirmation.replaces_order_id),
        )
    ).one_or_none()
    if used is None:
        raise AppError(
            "INVALID_CONFIRMATION",
            "This confirmation is wrong, expired or already used. Preview the order again",
        )
    return used


def second_confirmation(
    session: Session,
    user: User,
    agreed_hash: str,
    total: int,
    group_id: UUID | None = None,
    deliver_at: datetime | None = None,
    replaces: UUID | None = None,
) -> SecondConfirmationOut:
    """What the first yes to a large order earns."""
    second = add_confirmation(
        session, user, agreed_hash, total, 2, group_id, deliver_at=deliver_at, replaces=replaces
    )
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
    schedule: Schedule | None = None,
) -> Order:
    """The caller has made every check, in the same transaction. Each dish comes once."""
    status = "SCHEDULED" if schedule else "PLACED"
    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        status=status,
        total=total,
        address=delivery_address(user),
        created_at=now,
    )
    if schedule:
        order.deliver_at = schedule.deliver_at
        order.release_at = schedule.release_at
        order.eta_minutes = schedule.eta_minutes
    _set_status(session, order, status, now)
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
        old = None
        if used.replaces_order_id:
            # The order first and then the user, as in a release. Otherwise they could deadlock.
            old = _lock_order(session, user, used.replaces_order_id)
            session.refresh(user, with_for_update={"read": True})
            _require_movable(old)
            lines = _order_lines(session, old)
        else:
            lock_cart(session, user)
            lines = read_lines(session, user)
        at = used.deliver_at
        if cart_hash(user, lines, deliver_at=at) != used.cart_hash:
            raise AppError(
                "CART_CHANGED", "Your cart, a price or your address changed. Preview it again"
            )
        for _, dish, restaurant in lines:
            check_can_order(user, dish, restaurant, "place", at)
        schedule = None
        if at is not None:
            # The bill was made at least an hour ahead and may be answered for 10 minutes. All
            # that matters now is that the kitchen can still be told in time.
            minutes = _slowest(user, lines)
            schedule = Schedule(at, release_time(at, minutes, now), minutes)

        total = lines_total(lines)
        if needs_second_yes(total) and used.step != 2:
            return second_confirmation(
                session, user, used.cart_hash, total, deliver_at=at, replaces=old and old.id
            )

        dishes = [(dish, item.quantity) for item, dish, _ in lines]
        order = create_order(session, user, lines[0][2], dishes, total, now, schedule)
        if old:
            # In the same transaction, so the user never has both orders, and never none.
            old.status_reason = f"Moved to {in_words(at)}"
            move_order(session, old, "CANCELLED", now)
        else:
            empty_cart(session, user)
        session.flush()
        return PlacedOut(
            **get_order(session, user, order.id).model_dump(),
            replaced_order_id=old.id if old else None,
        )


# --- a new time for a scheduled order ---


def _lock_order(session: Session, user: User, order_id: UUID) -> Order:
    """Wait for the simulator if it holds this order, then read the status it left."""
    order = session.exec(
        select(Order)
        .where(Order.id == order_id, Order.user_id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).first()
    if order is None:
        raise _not_found(order_id)
    return order


def _require_movable(order: Order) -> None:
    if order.status == "SCHEDULED":
        return
    if order.status in FINAL:
        what = f"This order is {order.status}, so its time cannot change. Make a new order"
    elif "CANCELLED" in MOVES[order.status]:
        what = (
            f"This order is already {order.status}, so its time cannot change. It can still be "
            "cancelled, and a new one scheduled"
        )
    else:
        what = (
            f"This order is already {order.status}, so its time cannot change, and it is too late "
            "to cancel it"
        )
    raise AppError("CANNOT_RESCHEDULE", what)


def _order_lines(session: Session, order: Order) -> list[Line]:
    """What was ordered, with the dishes and prices as they are right now."""
    return list(
        session.exec(
            select(OrderItem, Dish, Restaurant)
            .join(Dish, col(OrderItem.dish_id) == Dish.id)
            .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.dish_id)
            .execution_options(populate_existing=True)
        )
    )


def _expected_at(order: Order) -> datetime | None:
    """When a scheduled order should arrive. Later than agreed only if it was released late."""
    if order.released_at and order.released_at - order.release_at >= RELEASED_LATE:
        return order.released_at + timedelta(minutes=order.eta_minutes)
    return order.deliver_at


def _order_out(order: Order, restaurant: Restaurant) -> OrderOut:
    due = order.release_at if order.status == "SCHEDULED" else order.next_step_at
    if due and due < utcnow() - LATE:
        # Placed in another process, such as the old version during a redeploy, or the host slept.
        simulator_alarm.set()
    expected_at = _expected_at(order)
    return OrderOut(
        id=order.id,
        status=order.status,
        restaurant=RestaurantBrief(id=restaurant.id, name=restaurant.name),
        total=order.total,
        address=order.address,
        created_at=order.created_at,
        deliver_at=order.deliver_at,
        deliver_at_ist=in_words(order.deliver_at) if order.deliver_at else None,
        release_at=order.release_at,
        expected_at=expected_at,
        expected_at_ist=in_words(expected_at) if expected_at else None,
        is_late=expected_at != order.deliver_at,
        reason=order.status_reason,
    )


def _orders_of(user: User):
    return (
        select(Order, Restaurant)
        .join(Restaurant, col(Order.restaurant_id) == Restaurant.id)
        .where(Order.user_id == user.id)
        .execution_options(populate_existing=True)
    )


def list_orders(session: Session, user: User) -> list[OrderOut]:
    """Newest first. A scheduled order counts from the moment the restaurant got it."""
    newest = func.coalesce(col(Order.released_at), col(Order.created_at))
    rows = session.exec(_orders_of(user).order_by(newest.desc()))
    return [_order_out(order, restaurant) for order, restaurant in rows]


def upcoming_orders(session: Session, user: User) -> list[OrderOut]:
    """Scheduled orders, the next one first, and those that lately could not be placed."""
    failed = (Order.status == "SCHEDULE_FAILED") & (
        col(Order.deliver_at) > utcnow() - SHOW_FAILED_FOR
    )
    rows = session.exec(
        _orders_of(user)
        .where(or_(Order.status == "SCHEDULED", failed))
        .order_by(col(Order.deliver_at))
    )
    return [_order_out(order, restaurant) for order, restaurant in rows]


def active_orders(session: Session, user: User) -> list[OrderOut]:
    """Orders the restaurant has, and that are not delivered yet. Newest first."""
    done = FINAL | {"SCHEDULED"}
    return [order for order in list_orders(session, user) if order.status not in done]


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
        order = _lock_order(session, user, order_id)
        if "CANCELLED" not in MOVES[order.status]:
            why = f"It is {TOO_LATE[order.status]}"
            raise AppError("CANNOT_CANCEL", f"This order can no longer be cancelled. {why}")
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


# --- releasing scheduled orders ---


def release_due_orders(session: Session, now: datetime) -> ReleasedOut:
    """Place every scheduled order whose time has come, or say why it could not be placed.

    Each has its own transaction, so one that goes wrong does not hold up the others.
    """
    counts = {"PLACED": 0, "SCHEDULE_FAILED": 0}
    broken: list[UUID] = []
    problem: Exception | None = None
    while True:
        order_id = None
        try:
            with transaction(session):
                order_id = _claim_due_order(session, now, broken)
                if order_id is None:
                    break
                status = _finish_release(session, order_id, now)
            counts[status] += 1
        except Exception as error:
            if order_id is None:
                raise  # the database itself, so the next one would fail too
            logger.exception("Could not release order %s. It stays scheduled", order_id)
            broken.append(order_id)
            problem = error
    if problem:
        raise problem  # the caller tries again later
    return ReleasedOut(
        placed=counts["PLACED"],
        failed=counts["SCHEDULE_FAILED"],
        next_release_at=session.exec(_next_release()).one(),
    )


def _claim_due_order(session: Session, now: datetime, skip: list[UUID]) -> UUID | None:
    """One UPDATE finds a due order and takes it, so two workers can never take the same one.

    Nobody else sees the new status until the checks are done and the transaction is saved.
    """
    due = (
        select(Order.id)
        .where(
            Order.status == "SCHEDULED", col(Order.release_at) <= now, col(Order.id).not_in(skip)
        )
        .order_by(col(Order.release_at))
        .limit(1)
        # Rows that another worker, a cancel or a new time is holding are due again next time.
        .with_for_update(skip_locked=True)
        .scalar_subquery()
    )
    return session.exec(
        update(Order)
        .where(col(Order.id) == due, col(Order.status) == "SCHEDULED")
        .values(status="PLACED", released_at=now)
        .returning(col(Order.id))
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()


def _finish_release(session: Session, order_id: UUID, now: datetime) -> str:
    """Check it all again. If a check fails, nothing is placed: no swap, and not a part of it."""
    order = session.get(Order, order_id, populate_existing=True)
    # The allergies of this moment. A change being saved right now is waited for.
    user = session.get(User, order.user_id, populate_existing=True, with_for_update={"read": True})
    order.status_reason = _why_not(session, user, order)
    status = "PLACED"
    if order.status_reason:
        status = "SCHEDULE_FAILED"
        order.released_at = None
    _set_status(session, order, status, now)
    return status


def _why_not(session: Session, user: User, order: Order) -> str | None:
    """Written for the user. None when the order can be placed."""
    for item, dish, restaurant in _order_lines(session, order):
        if not dish.is_available or restaurant.id != order.restaurant_id:
            return f"{item.name} is not available any more"
        verdict = check_dish(user, dish)
        if not verdict.allowed:
            log_blocks(user, "release", [(dish, verdict)])
            return f"{item.name}: {verdict.message}"
    try:
        check_open_at(session.get(Restaurant, order.restaurant_id), _expected_at(order))
    except AppError as error:
        return error.message
    return None


def _next_release():
    return select(func.min(Order.release_at)).where(Order.status == "SCHEDULED")


def next_step_due(session: Session) -> datetime | None:
    """When the simulator is needed again. None when no order is on its way or scheduled."""
    step = session.exec(select(func.min(Order.next_step_at))).one()
    release = session.exec(_next_release()).one()
    return min((due for due in (step, release) if due), default=None)
