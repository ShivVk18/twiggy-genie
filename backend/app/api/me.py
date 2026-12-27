from uuid import UUID

from fastapi import APIRouter

from app.api.deps import CurrentUser, SessionDep
from app.api.errors import Refused
from app.models import User
from app.schemas import MeOut, NewTokenOut, ProfileIn, ProfileOut, TokenInfo, TokenNameIn
from app.services import auth
from app.services.profile import update_profile

router = APIRouter(prefix="/api/me")


def me_out(user: User) -> MeOut:
    return MeOut(
        email=user.email,
        name=user.name,
        is_guest=user.is_guest,
        created_at=user.created_at,
        profile=ProfileOut.model_validate(user),
    )


@router.get("")
def get_me(user: CurrentUser) -> MeOut:
    return me_out(user)


@router.patch("/profile")
def patch_profile(body: ProfileIn, user: CurrentUser, session: SessionDep) -> MeOut:
    return me_out(update_profile(session, user, body.sent_profile()))


@router.post("/tokens", status_code=201)
def create_token(body: TokenNameIn, user: CurrentUser, session: SessionDep) -> NewTokenOut:
    raw, token = auth.create_mcp_token(session, user, body.name)
    return NewTokenOut(token=raw, **TokenInfo.model_validate(token).model_dump())


@router.get("/tokens")
def list_tokens(user: CurrentUser, session: SessionDep) -> list[TokenInfo]:
    return [TokenInfo.model_validate(token) for token in auth.list_tokens(session, user)]


@router.delete("/tokens/{token_id}", status_code=204)
def delete_token(token_id: UUID, user: CurrentUser, session: SessionDep) -> None:
    if not auth.revoke_token(session, user, token_id):
        raise Refused(404, "TOKEN_NOT_FOUND", "This access token does not exist")
