"""The cart: one per user, from one restaurant."""

import hashlib
import json
from collections.abc import Collection
from datetime import UTC, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, delete, select

from app.db import transaction
from app.models import Cart, CartItem, Dish, OrderItem, Restaurant, User
from app.schemas import CartLine, CartOut, RestaurantBrief
from app.services.errors import AppError
from app.services.geo import eta_minutes, is_taking_orders, require_city
from app.services.guardrails import require_allowed, require_without
from app.services.schedule import check_open_at

MAX_QUANTITY = 50

# An OrderItem when it is a scheduled order that gets a new time.
Line = tuple[CartItem | OrderItem, Dish, Restaurant]


def check_restaurant(user: User, restaurant: Restaurant, at: datetime | None = None) -> None:
    """Does it deliver to this user, and is it taking orders? `at` is the time of a scheduled
    delivery, and the opening hours that count are then the ones at that time.
    """
    if restaurant.city != require_city(user):
        raise AppError(
            "OUT_OF_AREA", f"{restaurant.name} is in {restaurant.city}, and you are in {user.city}"
        )
    if at is not None:
        check_open_at(restaurant, at)
    elif not is_taking_orders(restaurant):
        raise AppError("RESTAURANT_CLOSED", f"{restaurant.name} is closed")


def check_available(dish: Dish) -> None:
    if not dish.is_available:
        raise AppError("DISH_UNAVAILABLE", f"{dish.name} is not available right now")


def check_can_order(
    user: User, dish: Dish, restaurant: Restaurant, where: str, at: datetime | None = None
) -> None:
    """Every rule about whether this user may order this dish. It runs at add, preview and place."""
    require_allowed(user, dish, where)
    check_available(dish)
    check_restaurant(user, restaurant, at)


def check_quantity(quantity: int, lowest: int = 1) -> None:
    if not lowest <= quantity <= MAX_QUANTITY:
        raise AppError("INVALID_QUANTITY", f"Quantity must be {lowest} to {MAX_QUANTITY}")


def lock_cart(session: Session, user: User) -> None:
    """Make other changes to this cart, and to the user's profile, wait until we finish."""
    session.execute(insert(Cart).values(user_id=user.id).on_conflict_do_nothing())
    session.exec(select(Cart).where(Cart.user_id == user.id).with_for_update()).one()
    # Read the profile again: a new allergy or address may have been saved since the request began.
    session.refresh(user, with_for_update={"read": True})


def read_lines(session: Session, user: User) -> list[Line]:
    """What is in the cart, with prices as they are in the database right now."""
    return list(
        session.exec(
            select(CartItem, Dish, Restaurant)
            .join(Dish, col(CartItem.dish_id) == Dish.id)
            .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
            .where(CartItem.user_id == user.id)
            .order_by(CartItem.dish_id)
            # Do not reuse rows this session read earlier: a price may have changed.
            .execution_options(populate_existing=True)
        )
    )


def lines_total(lines: list[Line]) -> int:
    """In whole rupees. There is no delivery fee or tax."""
    return sum(dish.price * item.quantity for item, dish, _ in lines)


def delivery_address(user: User) -> str:
    """Only ever from the profile. Without one, the user's position is the city centre: say so."""
    return user.address or f"{require_city(user)} city centre"


def cart_hash(
    user: User,
    lines: list[Line],
    people: list | None = None,
    deliver_at: datetime | None = None,
) -> str:
    """Changes when anything the user agreed to changes. `people` says whose each line is, in a
    group order. `deliver_at` is the time of a scheduled order.
    """
    content = [
        delivery_address(user),
        [[dish.id, item.quantity, dish.price] for item, dish, _ in lines],
    ]
    if people is not None:
        content.append(people)
    if deliver_at is not None:
        content.append({"deliver_at": deliver_at.astimezone(UTC).isoformat()})
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()


def cart_out(user: User, lines: list[Line]) -> CartOut:
    restaurant = lines[0][2] if lines else None
    return CartOut(
        restaurant=RestaurantBrief(id=restaurant.id, name=restaurant.name) if restaurant else None,
        items=[
            CartLine(
                dish_id=dish.id,
                name=dish.name,
                price=dish.price,
                quantity=item.quantity,
                line_total=dish.price * item.quantity,
                allergens=dish.allergens,
                veg_type=dish.veg_type,
            )
            for item, dish, _ in lines
        ],
        total=lines_total(lines),
        eta_minutes=eta_minutes(user, restaurant, max(dish.prep_minutes for _, dish, _ in lines))
        if restaurant
        else None,
    )


def get_cart(session: Session, user: User) -> CartOut:
    return cart_out(user, read_lines(session, user))


def add_item(
    session: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    exclude_allergens: Collection[str] = (),
) -> CartOut:
    """exclude_allergens adds to the user's own allergies for this call. It never replaces them."""
    check_quantity(quantity)
    with transaction(session):
        lock_cart(session, user)
        found = session.exec(
            select(Dish, Restaurant)
            .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
            .where(Dish.id == dish_id)
            .execution_options(populate_existing=True)
        ).first()
        if found is None:
            raise AppError("DISH_NOT_FOUND", f"There is no dish {dish_id}")
        dish, restaurant = found
        check_can_order(user, dish, restaurant, "add")
        require_without(user, dish, exclude_allergens, "add")

        lines = read_lines(session, user)
        if lines and lines[0][2].id != restaurant.id:
            raise AppError(
                "DIFFERENT_RESTAURANT",
                f"Your cart is from {lines[0][2].name}. Empty it to order from {restaurant.name}",
            )
        existing = next((item for item, _, _ in lines if item.dish_id == dish_id), None)
        if existing:
            check_quantity(existing.quantity + quantity)
            existing.quantity += quantity
        else:
            session.add(CartItem(user_id=user.id, dish_id=dish_id, quantity=quantity))
        session.flush()
        return get_cart(session, user)


def set_quantity(session: Session, user: User, dish_id: str, quantity: int) -> CartOut:
    """0 removes the dish."""
    check_quantity(quantity, lowest=0)
    with transaction(session):
        lock_cart(session, user)
        line = next((x for x in read_lines(session, user) if x[1].id == dish_id), None)
        if line is None:
            raise AppError("DISH_NOT_IN_CART", f"Dish {dish_id} is not in your cart")
        item, dish, restaurant = line
        if quantity:  # removing a dish is always allowed
            require_allowed(user, dish, "change quantity")
        if quantity > item.quantity:
            check_available(dish)
            check_restaurant(user, restaurant)
        if quantity:
            item.quantity = quantity
        else:
            session.delete(item)
        session.flush()
        return get_cart(session, user)


def empty_cart(session: Session, user: User) -> None:
    """Part of a larger change. The caller has the lock and commits."""
    session.exec(delete(CartItem).where(col(CartItem.user_id) == user.id))


def clear_cart(session: Session, user: User) -> CartOut:
    with transaction(session):
        lock_cart(session, user)
        empty_cart(session, user)
        return get_cart(session, user)
