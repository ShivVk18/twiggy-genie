"""Group orders: one restaurant, one shared cart, up to 10 people.

- The host has an account, confirms the order and gets the delivery. Friends have only a name, a
  diet and their allergies.
- Every item belongs to the person who will eat it, and is checked for that person.
- `me` is always the member who is asking. The API finds them, and nothing in a request can choose
  one.
- Each change first locks the group's row, so changes happen one after the other.
"""

import hashlib
import secrets
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlmodel import Session, col, delete, select, update

from app.db import transaction
from app.models import (
    Confirmation,
    Dish,
    GroupCart,
    GroupItem,
    GroupMember,
    Order,
    OrderEvent,
    OrderItem,
    Restaurant,
    User,
    utcnow,
)
from app.schemas import (
    GroupDishOut,
    GroupItemOut,
    GroupLinkOut,
    GroupMemberOut,
    GroupMenuOut,
    GroupOut,
    GroupPlacedOut,
    GroupPreviewOut,
    GroupRestaurantOut,
    GroupShareOut,
    GroupTrackingOut,
    OrderEventOut,
    RestaurantBrief,
    SecondConfirmationOut,
)
from app.services.cart import (
    cart_hash,
    check_available,
    check_can_order,
    check_quantity,
    check_restaurant,
    delivery_address,
    lines_total,
)
from app.services.errors import AppError
from app.services.geo import eta_minutes, is_taking_orders, require_city
from app.services.guardrails import check_dish, log_blocks
from app.services.orders import (
    add_confirmation,
    create_order,
    needs_second_yes,
    second_confirmation,
    simulator_alarm,
    use_confirmation,
)
from app.services.search import get_menu

LIFETIME = timedelta(hours=2)
# How long friends can still look, for example to follow the delivery.
CAN_LOOK_FOR = timedelta(hours=24)
MOST_PEOPLE = 10  # with the host

Line = tuple[GroupItem, Dish, Restaurant, GroupMember]


def hash_token(raw: str) -> str:
    # A plain fast hash is enough: the token is 32 random bytes, so it cannot be guessed.
    return hashlib.sha256(raw.encode()).hexdigest()


def is_host(member: GroupMember) -> bool:
    return member.user_id is not None


def status_of(group: GroupCart) -> str:
    if group.status in {"open", "locked"} and group.expires_at <= utcnow():
        return "expired"
    return group.status


def _eater(member: GroupMember, host: User) -> User:
    """The person an item is for, in the form every rule expects. Delivery is to the host.

    For a friend this is not a saved user, and it must never be added to a session.
    """
    if is_host(member):
        return host
    return User(
        id=member.id,
        name=member.name,
        diet=member.diet,
        allergens=member.allergens,
        city=host.city,
        lat=host.lat,
        lng=host.lng,
    )


# --- who is asking ---


def member_from_token(session: Session, group_id: UUID, raw: str) -> GroupMember | None:
    """A friend, from the token they got when they joined."""
    return session.exec(
        select(GroupMember)
        .join(GroupCart, col(GroupMember.group_id) == GroupCart.id)
        .where(
            GroupMember.token_hash == hash_token(raw),
            GroupMember.group_id == group_id,
            GroupCart.created_at > utcnow() - CAN_LOOK_FOR,
        )
    ).first()


def member_from_user(session: Session, group_id: UUID, user: User) -> GroupMember | None:
    """The host. Friends are never known by their account."""
    return session.exec(
        select(GroupMember).where(GroupMember.user_id == user.id, GroupMember.group_id == group_id)
    ).first()


def not_found() -> AppError:
    # The same answer for a group that exists, so nobody learns that it does.
    return AppError("GROUP_NOT_FOUND", "There is no such group order, or you are not in it")


def _require_host(me: GroupMember) -> None:
    if not is_host(me):
        raise AppError("HOST_ONLY", "Only the host can do that")


# --- reading ---


def _people(session: Session, group: GroupCart) -> list[GroupMember]:
    """The host first, then in the order they joined."""
    return list(
        session.exec(
            select(GroupMember)
            .where(GroupMember.group_id == group.id)
            .order_by(col(GroupMember.user_id).is_(None), GroupMember.created_at, GroupMember.id)
            .execution_options(populate_existing=True)
        )
    )


def _lines(session: Session, group: GroupCart) -> list[Line]:
    """Everybody's items, with today's prices."""
    return list(
        session.exec(
            select(GroupItem, Dish, Restaurant, GroupMember)
            .join(GroupMember, col(GroupItem.member_id) == GroupMember.id)
            .join(Dish, col(GroupItem.dish_id) == Dish.id)
            .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
            .where(GroupMember.group_id == group.id)
            .order_by(GroupItem.member_id, GroupItem.dish_id)
            .execution_options(populate_existing=True)
        )
    )


def _brief(restaurant: Restaurant) -> RestaurantBrief:
    return RestaurantBrief(id=restaurant.id, name=restaurant.name)


def view(session: Session, me: GroupMember) -> GroupOut:
    """The group as this member may see it. Allergies, notes and blocks are private."""
    group = session.get(GroupCart, me.group_id, populate_existing=True)
    host = session.get(User, group.host_id, populate_existing=True)
    people = _people(session, group)
    status = status_of(group)
    # After the order the menu may change, but what people paid does not.
    paid = {}
    tracking = None
    if group.order_id:
        order = session.get(Order, group.order_id, populate_existing=True)
        items = session.exec(select(OrderItem).where(OrderItem.order_id == order.id))
        paid = {item.dish_id: item for item in items}
        events = session.exec(
            select(OrderEvent).where(OrderEvent.order_id == order.id).order_by(col(OrderEvent.id))
        )
        tracking = GroupTrackingOut(
            status=order.status, history=[OrderEventOut.model_validate(e) for e in events]
        )
    items_of: dict[UUID, list[GroupItemOut]] = defaultdict(list)
    for item, dish, _, member in _lines(session, group):
        sold = paid.get(dish.id, dish)
        private = is_host(me) or member.id == me.id
        blocked = (
            private and not group.order_id and not check_dish(_eater(member, host), dish).allowed
        )
        items_of[member.id].append(_item_out(item, dish, sold.name, sold.price, private, blocked))
    members = [
        GroupMemberOut(
            id=member.id,
            name=member.name,
            is_host=is_host(member),
            is_you=member.id == me.id,
            items=items_of[member.id],
            total=sum(item.line_total for item in items_of[member.id]),
        )
        for member in people
    ]
    myself = _eater(me, host)
    return GroupOut(
        id=group.id,
        version=group.version,
        status=status,
        you_are_host=is_host(me),
        your_diet=myself.diet,
        your_allergens=myself.allergens,
        restaurant=_brief(session.get(Restaurant, group.restaurant_id)),
        can_join=status == "open" and not group.link_cancelled and len(people) < MOST_PEOPLE,
        most_people=MOST_PEOPLE,
        expires_at=group.expires_at,
        members=members,
        total=sum(member.total for member in members),
        tracking=tracking,
        order_id=group.order_id if is_host(me) else None,
    )


def _item_out(
    item: GroupItem, dish: Dish, name: str, price: int, private: bool, blocked: bool
) -> GroupItemOut:
    return GroupItemOut(
        dish_id=dish.id,
        name=name,
        price=price,
        quantity=item.quantity,
        line_total=price * item.quantity,
        veg_type=dish.veg_type,
        note=item.note if private else None,
        blocked=blocked,
    )


def signature(session: Session, me_id: UUID) -> tuple | None:
    """Changes when the view does. One small query, made every second for each open page.

    None when this person is no longer in the group.
    """
    row = session.exec(
        select(GroupCart, Order.status)
        .join(GroupMember, col(GroupMember.group_id) == GroupCart.id)
        .join(Order, col(GroupCart.order_id) == Order.id, isouter=True)
        .where(GroupMember.id == me_id)
        .execution_options(populate_existing=True)
    ).first()
    return (row[0].version, status_of(row[0]), row[1]) if row else None


def menu(session: Session, me: GroupMember) -> GroupMenuOut:
    """The restaurant's dishes, marked for this member's own diet and allergies."""
    group = session.get(GroupCart, me.group_id)
    host = session.get(User, group.host_id)
    found = get_menu(session, _eater(me, host), group.restaurant_id).restaurant
    return GroupMenuOut(
        restaurant=RestaurantBrief(id=found.id, name=found.name),
        dishes=[
            GroupDishOut(**dish.model_dump(include=set(GroupDishOut.model_fields)))
            for dish in found.dishes
        ],
    )


def restaurants(session: Session, user: User) -> list[GroupRestaurantOut]:
    """Those a host can choose from: open, and in their city."""
    rows = session.exec(
        select(Restaurant)
        .where(Restaurant.city == require_city(user))
        .order_by(col(Restaurant.rating).desc(), Restaurant.id)
    )
    return [
        GroupRestaurantOut(
            id=row.id,
            name=row.name,
            cuisine=row.cuisine,
            rating=row.rating,
            price_band=row.price_band,
        )
        for row in rows
        if is_taking_orders(row)
    ]


# --- starting, joining and leaving ---


def _unfinished(user: User):
    return (
        select(GroupMember)
        .join(GroupCart, col(GroupMember.group_id) == GroupCart.id)
        .where(
            GroupMember.user_id == user.id,
            col(GroupCart.status).in_(("open", "locked")),
            GroupCart.expires_at > utcnow(),
        )
    )


def hosting(session: Session, user: User) -> GroupMember | None:
    """The host's own row in the group they have not finished yet."""
    return session.exec(_unfinished(user)).first()


def create(session: Session, user: User, restaurant_id: str, name: str) -> tuple[str, GroupMember]:
    """Returns the link's token, which exists only here, and the host's row."""
    raw = secrets.token_urlsafe(32)
    with transaction(session):
        # Two requests at once must not both find that there is no group yet.
        session.refresh(user, with_for_update=True)
        if user.diet is None:
            raise AppError("PROFILE_INCOMPLETE", "Add your diet to your profile first")
        restaurant = session.get(Restaurant, restaurant_id)
        if restaurant is None:
            raise AppError("RESTAURANT_NOT_FOUND", f"There is no restaurant {restaurant_id}")
        check_restaurant(user, restaurant)
        if hosting(session, user):
            raise AppError("GROUP_EXISTS", "You already have a group order. Finish or cancel it")
        group = GroupCart(
            host_id=user.id,
            restaurant_id=restaurant.id,
            link_hash=hash_token(raw),
            expires_at=utcnow() + LIFETIME,
        )
        session.add(group)
        session.flush()
        me = GroupMember(group_id=group.id, user_id=user.id, name=name)
        session.add(me)
    session.refresh(me)
    return raw, me


def _by_link(session: Session, raw: str) -> GroupCart | None:
    return session.exec(select(GroupCart).where(GroupCart.link_hash == hash_token(raw))).first()


def _link_works(group: GroupCart | None) -> bool:
    return (
        group is not None
        and not group.link_cancelled
        and status_of(group) not in {"placed", "cancelled", "expired"}
    )


def _dead_link() -> AppError:
    return AppError("LINK_NOT_VALID", "This link does not work any more. Ask for a new one")


def group_of_link(session: Session, raw: str) -> UUID | None:
    group = _by_link(session, raw)
    return group.id if group else None


def open_link(session: Session, raw: str, me: GroupMember | None) -> GroupLinkOut:
    """Who is already in may come back with an old link. Nobody else learns anything from it."""
    group = _by_link(session, raw)
    if group is None or (me is None and not _link_works(group)):
        raise _dead_link()
    host = session.exec(
        select(GroupMember).where(
            GroupMember.group_id == group.id, col(GroupMember.user_id).is_not(None)
        )
    ).one()
    return GroupLinkOut(
        group_id=group.id if me else None,
        host_name=host.name,
        restaurant=_brief(session.get(Restaurant, group.restaurant_id)),
    )


def join(
    session: Session, raw: str, name: str, diet: str, allergens: list[str]
) -> tuple[str, GroupMember]:
    """Returns the friend's own token, which exists only here, and their row."""
    group_id = group_of_link(session, raw)
    if group_id is None:
        raise _dead_link()
    own = "grp_" + secrets.token_urlsafe(32)
    with transaction(session):
        group = _lock_row(session, group_id)
        if not _link_works(group):
            raise _dead_link()
        _require_open(group)
        people = _people(session, group)
        if len(people) >= MOST_PEOPLE:
            raise AppError("GROUP_FULL", f"This group is full: {MOST_PEOPLE} people is the most")
        if name.casefold() in {person.name.casefold() for person in people}:
            # Otherwise nobody could tell whose food it is.
            raise AppError("NAME_TAKEN", "Someone here already has that name. Add a letter to it")
        me = GroupMember(
            group_id=group.id, token_hash=hash_token(own), name=name, diet=diet, allergens=allergens
        )
        session.add(me)
        group.version += 1
    session.refresh(me)
    return own, me


# --- changing ---


def _lock_row(session: Session, group_id: UUID) -> GroupCart:
    return session.exec(
        select(GroupCart)
        .where(GroupCart.id == group_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).one()


def _require_unfinished(group: GroupCart) -> None:
    status = status_of(group)
    if status not in {"open", "locked"}:
        why = {
            "placed": "This order is already placed",
            "cancelled": "The host cancelled this group order",
            "expired": "This group order ran out after 2 hours",
        }
        raise AppError("GROUP_CLOSED", why[status])


def _require_open(group: GroupCart) -> None:
    _require_unfinished(group)
    if group.status == "locked":
        raise AppError("GROUP_LOCKED", "The host has locked the cart, so nothing can change now")


@contextmanager
def _changing(session: Session, me: GroupMember) -> Iterator[tuple[GroupCart, User]]:
    """The group's locked row and its host. Pages are told about the change when it is saved."""
    group_id, me_id = me.group_id, me.id
    with transaction(session):
        group = _lock_row(session, group_id)
        _require_unfinished(group)
        # The host may have removed this person while we waited for the lock.
        still = session.exec(
            select(GroupMember.id).where(GroupMember.id == me_id, GroupMember.group_id == group_id)
        ).first()
        if still is None:
            raise not_found()
        host = session.get(User, group.host_id)
        # Their address, diet or allergies must not change in the middle of this either.
        session.refresh(host, with_for_update={"read": True})
        yield group, host
        group.version += 1
        session.add(group)


def set_item(
    session: Session,
    me: GroupMember,
    member_id: UUID,
    dish_id: str,
    quantity: int,
    note: str | None = None,
) -> GroupOut:
    """Set one of your own items. 0 removes it, which the host may also do to anybody's."""
    check_quantity(quantity, lowest=0)
    with _changing(session, me) as (group, host):
        if member_id != me.id and not (is_host(me) and quantity == 0):
            raise AppError("NOT_YOUR_ITEM", "You can change only your own items")
        _require_open(group)
        if quantity == 0:
            _require_member(session, group, member_id)
            session.exec(
                delete(GroupItem).where(
                    col(GroupItem.member_id) == member_id, col(GroupItem.dish_id) == dish_id
                )
            )
        else:
            found = session.exec(
                select(Dish, Restaurant)
                .join(Restaurant, col(Dish.restaurant_id) == Restaurant.id)
                .where(Dish.id == dish_id, Dish.restaurant_id == group.restaurant_id)
                .execution_options(populate_existing=True)
            ).first()
            if found is None:
                raise AppError("DISH_NOT_FOUND", f"There is no dish {dish_id} on this menu")
            # The reason may be named here, because the person asking is the one it is about.
            check_can_order(_eater(me, host), *found, "group add")
            values = {"quantity": quantity, "note": note or None}
            session.execute(
                insert(GroupItem)
                .values(member_id=me.id, dish_id=dish_id, **values)
                .on_conflict_do_update(index_elements=["member_id", "dish_id"], set_=values)
            )
    return view(session, me)


def _require_member(session: Session, group: GroupCart, member_id: UUID) -> GroupMember:
    member = session.exec(
        select(GroupMember).where(GroupMember.id == member_id, GroupMember.group_id == group.id)
    ).first()
    if member is None:
        raise AppError("MEMBER_NOT_FOUND", "That person is not in this group")
    return member


def remove_member(session: Session, me: GroupMember, member_id: UUID) -> None:
    """A friend can leave, and the host can remove a friend. Their items go with them."""
    with _changing(session, me) as (group, _):
        if member_id != me.id:
            _require_host(me)
        _require_open(group)
        member = _require_member(session, group, member_id)
        if is_host(member):
            raise AppError("HOST_ONLY", "The host cannot leave. Cancel the group order instead")
        session.exec(delete(GroupMember).where(col(GroupMember.id) == member_id))


def cancel_link(session: Session, me: GroupMember) -> GroupOut:
    """Nobody new can join. Those who are in stay."""
    _require_host(me)
    with _changing(session, me) as (group, _):
        group.link_cancelled = True
    return view(session, me)


def cancel(session: Session, me: GroupMember) -> GroupOut:
    _require_host(me)
    with _changing(session, me) as (group, _):
        group.status = "cancelled"
        _void_confirmations(session, group)
    return view(session, me)


# --- the host's order ---


def _void_confirmations(session: Session, group: GroupCart) -> None:
    session.exec(
        update(Confirmation)
        .where(col(Confirmation.group_id) == group.id, col(Confirmation.used_at).is_(None))
        .values(used_at=utcnow())
    )


def _checked_lines(session: Session, group: GroupCart, host: User, where: str) -> list[Line]:
    """Every item, checked again for the person it is for."""
    lines = _lines(session, group)
    if not lines:
        raise AppError("GROUP_EMPTY", "Nobody has added anything yet")
    for _, dish, _, member in lines:
        check_available(dish)
        eater = _eater(member, host)
        verdict = check_dish(eater, dish)
        if not verdict.allowed:
            log_blocks(eater, where, [(dish, verdict)])
            # Not the reason, and not the code either: that would say whether it is an allergy.
            raise AppError("GROUP_ITEM_BLOCKED", f"{dish.name} is blocked for {member.name}")
    check_restaurant(host, lines[0][2])
    return lines


def _agreed_hash(host: User, lines: list[Line]) -> str:
    people = [[str(member.id), member.name, item.note] for item, _, _, member in lines]
    return cart_hash(host, [line[:3] for line in lines], people)


def lock(session: Session, me: GroupMember) -> GroupOut:
    _require_host(me)
    with _changing(session, me) as (group, host):
        _require_open(group)
        _checked_lines(session, group, host, "group lock")
        group.status = "locked"
    return view(session, me)


def unlock(session: Session, me: GroupMember) -> GroupOut:
    """People can change things again, so any bill the host has seen is no longer worth a yes."""
    _require_host(me)
    with _changing(session, me) as (group, _):
        group.status = "open"
        _void_confirmations(session, group)
    return view(session, me)


def _require_locked(group: GroupCart) -> None:
    if group.status != "locked":
        raise AppError("GROUP_NOT_LOCKED", "Lock the cart first, so that nobody can change it")


def preview(session: Session, me: GroupMember) -> GroupPreviewOut:
    """The bill, split by person. This places nothing."""
    _require_host(me)
    with _changing(session, me) as (group, host):
        _require_locked(group)
        lines = _checked_lines(session, group, host, "group preview")
        _void_confirmations(session, group)
        total = lines_total([line[:3] for line in lines])
        confirmation = add_confirmation(
            session, host, _agreed_hash(host, lines), total, step=1, group_id=group.id
        )
        items_of: dict[UUID, list[GroupItemOut]] = defaultdict(list)
        for item, dish, _, member in lines:
            items_of[member.id].append(
                _item_out(item, dish, dish.name, dish.price, private=True, blocked=False)
            )
        return GroupPreviewOut(
            confirmation_id=confirmation.id,
            expires_at=confirmation.expires_at,
            address=delivery_address(host),
            eta_minutes=eta_minutes(
                host, lines[0][2], max(dish.prep_minutes for _, dish, _, _ in lines)
            ),
            needs_second_confirmation=needs_second_yes(total),
            people=[
                GroupShareOut(
                    member_id=person.id,
                    name=person.name,
                    items=items_of[person.id],
                    total=sum(item.line_total for item in items_of[person.id]),
                )
                for person in _people(session, group)
                if items_of[person.id]
            ],
            total=total,
        )


def place(
    session: Session, me: GroupMember, confirmation_id: str
) -> GroupPlacedOut | SecondConfirmationOut:
    """For a large order, the first yes only earns a second confirmation id."""
    result = _place(session, me, confirmation_id)
    if result.placed:
        simulator_alarm.set()  # only now: before the commit, the simulator could not see it
    return result


def _place(
    session: Session, me: GroupMember, confirmation_id: str
) -> GroupPlacedOut | SecondConfirmationOut:
    """One transaction: if any step fails, nothing changes, not even the confirmation."""
    _require_host(me)
    now = utcnow()
    with _changing(session, me) as (group, host):
        used = use_confirmation(session, host, confirmation_id, now, group.id)
        _require_locked(group)
        lines = _checked_lines(session, group, host, "group place")
        if _agreed_hash(host, lines) != used.cart_hash:
            raise AppError(
                "CART_CHANGED", "The cart, a price or your address changed. See the new bill"
            )
        total = lines_total([line[:3] for line in lines])
        if needs_second_yes(total) and used.step != 2:
            return second_confirmation(session, host, used.cart_hash, total, group.id)

        # An order has each dish once, however many people want it.
        dishes: dict[str, tuple[Dish, int]] = {}
        for item, dish, _, _ in lines:
            before = dishes[dish.id][1] if dish.id in dishes else 0
            dishes[dish.id] = (dish, before + item.quantity)
        order = create_order(session, host, lines[0][2], list(dishes.values()), total, now)
        session.flush()
        group.status = "placed"
        group.order_id = order.id
        return GroupPlacedOut(order_id=order.id, total=total)


# --- for Genie ---


def spoken_status(session: Session, user: User, only_missing: bool) -> str:
    """The answer to "what has everyone added?" and "who has not ordered yet?".

    It is written here and shown to the host. It has names that strangers chose, so it must never
    reach the model.
    """
    me = hosting(session, user)
    if me is None:
        return "You have no group order at the moment. You can start one under Group order."
    group = view(session, me)
    waiting = [member.name for member in group.members if not member.items]
    if waiting:
        missing = f"Nothing added yet: {', '.join(waiting)}."
    else:
        missing = "Everyone has added something."
    if only_missing:
        return missing
    lines = [f"Your group order from {group.restaurant.name} is ₹{group.total:,} so far."]
    for member in group.members:
        if member.items:
            items = ", ".join(f"{item.quantity} × {item.name}" for item in member.items)
            lines.append(f"{member.name}: {items}. ₹{member.total:,}.")
    return "\n".join([*lines, missing])
