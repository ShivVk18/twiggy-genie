"""Signing in on the website. The token goes into a cookie, and never into an answer.

The cookie is HttpOnly, so no script can read it, not even one that got into our page.
"""

from fastapi import APIRouter, Depends, Request, Response

from app.api.auth import checked_login, checked_signup
from app.api.deps import COOKIE, RawToken, SessionDep, client_ip
from app.api.errors import Refused
from app.api.me import me_out
from app.api.origin import require_our_origin
from app.config import get_settings
from app.schemas import GuestIn, LoginIn, MeOut, SignupIn
from app.services import auth
from app.services.login_limit import GUEST_WINDOW, TooManyGuests

# Checked here too, where there may be no cookie yet. Otherwise another site could sign a visitor
# in to an account of its own, and read what they order there.
router = APIRouter(prefix="/api/web", dependencies=[Depends(require_our_origin)])


def _remember(response: Response, token: str, kind: str) -> None:
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(auth.TOKEN_LIFETIMES[kind].total_seconds()),
        httponly=True,
        secure=get_settings().cookie_secure,
        samesite="lax",
    )


@router.post("/signup", status_code=201)
def signup(body: SignupIn, session: SessionDep, response: Response) -> MeOut:
    token, user = checked_signup(session, body)
    _remember(response, token, "login")
    return me_out(user)


@router.post("/login")
def login(body: LoginIn, request: Request, session: SessionDep, response: Response) -> MeOut:
    token = checked_login(session, body, client_ip(request))
    _remember(response, token, "login")
    return me_out(auth.user_from_token(session, token))


@router.post("/guest", status_code=201)
def guest(body: GuestIn, request: Request, session: SessionDep, response: Response) -> MeOut:
    """Try it without an account."""
    try:
        token, user = auth.create_guest(session, body.model_dump(), client_ip(request))
    except TooManyGuests:
        raise Refused(
            429,
            "TOO_MANY_GUESTS",
            "Too many guests from your network. Please try again in an hour, or create an account",
            headers={"Retry-After": str(int(GUEST_WINDOW.total_seconds()))},
        ) from None
    _remember(response, token, "guest")
    return me_out(user)


@router.post("/logout", status_code=204)
def logout(raw: RawToken, session: SessionDep, response: Response) -> None:
    """Works with an expired session too. The token stops working, not only the cookie."""
    auth.log_out(session, raw)
    response.delete_cookie(
        COOKIE, httponly=True, secure=get_settings().cookie_secure, samesite="lax"
    )
