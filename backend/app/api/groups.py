"""Group orders. The rules are in app/services/groups.py.

The host is known by their login. A friend has no account, only a cookie for this one group.
"""

from typing import Annotated
from uuid import UUID

import anyio
import anyio.to_thread
from fastapi import APIRouter, Depends, Request, Response
from sqlmodel import Session

from app.api.deps import ONLY_READS, CurrentUser, SessionDep, get_raw_token
from app.api.origin import require_our_origin
from app.api.sse import Emit, EventStream
from app.config import get_settings
from app.db import engine
from app.models import GroupMember, User
from app.schemas import (
    GroupIn,
    GroupItemIn,
    GroupLinkOut,
    GroupMenuOut,
    GroupOut,
    GroupPlacedOut,
    GroupPreviewOut,
    GroupRestaurantOut,
    Id,
    JoinIn,
    LinkIn,
    NewGroupOut,
    PlaceOrderIn,
    SecondConfirmationOut,
)
from app.services import groups
from app.services.auth import user_from_token
from app.services.orders import FINAL

router = APIRouter(prefix="/api/groups")

CHECK_SECONDS = 1


def _cookie(group_id: UUID) -> str:
    """One for each group, so that joining a second one does not end the first."""
    return f"genie_group_{group_id.hex}"


def _maybe_user(request: Request, session: SessionDep) -> User | None:
    """Whoever is logged in here. Nobody is fine too."""
    scheme, _, raw = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer":
        raw = get_raw_token(request, None)
    return user_from_token(session, raw) if raw else None


MaybeUser = Annotated[User | None, Depends(_maybe_user)]


def _find_me(
    request: Request, session: Session, group_id: UUID, user: User | None
) -> GroupMember | None:
    if user and (me := groups.member_from_user(session, group_id, user)):
        return me
    raw = request.cookies.get(_cookie(group_id), "")
    if not raw:
        return None
    if request.method not in ONLY_READS:
        require_our_origin(request)  # a browser adds a cookie by itself
    return groups.member_from_token(session, group_id, raw)


def get_me(group_id: UUID, request: Request, session: SessionDep, user: MaybeUser) -> GroupMember:
    """The only source of the member. Nothing in a body, query or URL can choose one."""
    me = _find_me(request, session, group_id, user)
    if me is None:
        raise groups.not_found()
    return me


Me = Annotated[GroupMember, Depends(get_me)]


# --- before there is a group ---


@router.get("/restaurants")
def restaurants(user: CurrentUser, session: SessionDep) -> list[GroupRestaurantOut]:
    return groups.restaurants(session, user)


@router.get("/mine")
def mine(user: CurrentUser, session: SessionDep) -> GroupOut | None:
    """The group this user hosts and has not finished."""
    me = groups.hosting(session, user)
    return groups.view(session, me) if me else None


@router.post("", status_code=201)
def create(body: GroupIn, user: CurrentUser, session: SessionDep) -> NewGroupOut:
    token, me = groups.create(session, user, body.restaurant_id, body.name)
    return NewGroupOut(token=token, group=groups.view(session, me))


@router.post("/open")
def open_link(body: LinkIn, request: Request, session: SessionDep, user: MaybeUser) -> GroupLinkOut:
    """Look at a link. The token is in the body, so that it is in no log of addresses."""
    group_id = groups.group_of_link(session, body.token)
    me = _find_me(request, session, group_id, user) if group_id else None
    return groups.open_link(session, body.token, me)


@router.post("/join", status_code=201)
def join(body: JoinIn, request: Request, session: SessionDep, response: Response) -> GroupOut:
    """No account needed. The answer sets a cookie that is good for this group only."""
    require_our_origin(request)
    token, me = groups.join(session, body.token, body.name, body.diet, body.allergens)
    response.set_cookie(
        _cookie(me.group_id),
        token,
        max_age=int(groups.CAN_LOOK_FOR.total_seconds()),
        path="/api/groups",
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",
    )
    return groups.view(session, me)


# --- in the group ---


@router.get("/{group_id}")
def get_group(me: Me, session: SessionDep) -> GroupOut:
    return groups.view(session, me)


@router.get("/{group_id}/menu")
def menu(me: Me, session: SessionDep) -> GroupMenuOut:
    return groups.menu(session, me)


@router.put("/{group_id}/members/{member_id}/items/{dish_id}")
def set_item(
    member_id: UUID, dish_id: Id, body: GroupItemIn, me: Me, session: SessionDep
) -> GroupOut:
    return groups.set_item(session, me, member_id, dish_id, body.quantity, body.note)


@router.delete("/{group_id}/members/{member_id}", status_code=204)
def remove_member(member_id: UUID, me: Me, session: SessionDep) -> None:
    groups.remove_member(session, me, member_id)


@router.get("/{group_id}/events", response_class=EventStream)
def events(me: Me, session: SessionDep) -> EventStream:
    """The whole group now, and again after each change, until there is nothing more to follow.

    `gone` means that this person is no longer in the group.
    """
    me_id = me.id
    session.expunge_all()
    session.close()

    def read(last: tuple | None) -> tuple[tuple | None, GroupOut | None]:
        with Session(engine) as fresh:
            now = groups.signature(fresh, me_id)
            if now is None or now == last:
                return now, None
            member = fresh.get(GroupMember, me_id)
            return (now, groups.view(fresh, member)) if member else (None, None)

    async def work(emit: Emit) -> None:
        last = None
        while True:
            last, group = await anyio.to_thread.run_sync(read, last)
            if last is None:
                await emit("gone", {})
                return
            if group:
                await emit("group", group.model_dump(mode="json"))
            _, status, order_status = last
            if status in {"cancelled", "expired"} or order_status in FINAL:
                return
            await anyio.sleep(CHECK_SECONDS)

    return EventStream(work)


# --- only for the host ---


@router.post("/{group_id}/link/cancel")
def cancel_link(me: Me, session: SessionDep) -> GroupOut:
    return groups.cancel_link(session, me)


@router.post("/{group_id}/cancel")
def cancel(me: Me, session: SessionDep) -> GroupOut:
    return groups.cancel(session, me)


@router.post("/{group_id}/lock")
def lock(me: Me, session: SessionDep) -> GroupOut:
    return groups.lock(session, me)


@router.post("/{group_id}/unlock")
def unlock(me: Me, session: SessionDep) -> GroupOut:
    return groups.unlock(session, me)


@router.post("/{group_id}/preview")
def preview(me: Me, session: SessionDep) -> GroupPreviewOut:
    return groups.preview(session, me)


@router.post("/{group_id}/order", status_code=201)
def place(
    body: PlaceOrderIn, me: Me, session: SessionDep, response: Response
) -> GroupPlacedOut | SecondConfirmationOut:
    result = groups.place(session, me, body.confirmation_id)
    if not result.placed:
        response.status_code = 200  # 201 would say that an order was created
    return result
