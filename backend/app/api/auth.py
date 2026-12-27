from fastapi import APIRouter, Request
from sqlmodel import Session

from app.api.deps import CurrentUser, RawToken, SessionDep, client_ip
from app.api.errors import Refused
from app.api.me import me_out
from app.models import User
from app.schemas import EvalTokenIn, LoginIn, SignupIn, SignupOut, TokenOut
from app.services import auth
from app.services.login_limit import WINDOW, TooManyEvalTokens, TooManyLogins

router = APIRouter(prefix="/api")


def checked_signup(session: Session, body: SignupIn) -> tuple[str, User]:
    try:
        return auth.sign_up(session, body.email, body.password, body.name, body.sent_profile())
    except auth.EmailTaken:
        raise Refused(
            409, "EMAIL_TAKEN", "An account with this email already exists. Please sign in"
        ) from None


def checked_login(session: Session, body: LoginIn, ip: str) -> str:
    try:
        return auth.log_in(session, body.email, body.password, ip)
    except auth.BadLogin:
        raise Refused(401, "WRONG_LOGIN", "The email or password is incorrect") from None
    except TooManyLogins:
        raise Refused(
            429,
            "TOO_MANY_LOGINS",
            "Too many failed sign-in attempts. Please try again later",
            headers={"Retry-After": str(int(WINDOW.total_seconds()))},
        ) from None


@router.post("/auth/signup", status_code=201)
def signup(body: SignupIn, session: SessionDep) -> SignupOut:
    token, user = checked_signup(session, body)
    return SignupOut(token=token, user=me_out(user))


@router.post("/auth/login")
def login(body: LoginIn, request: Request, session: SessionDep) -> TokenOut:
    return TokenOut(token=checked_login(session, body, client_ip(request)))


@router.post("/auth/logout", status_code=204)
def logout(_: CurrentUser, raw: RawToken, session: SessionDep) -> None:
    auth.log_out(session, raw)


@router.post("/eval/token")
def eval_token(body: EvalTokenIn, request: Request, session: SessionDep) -> TokenOut:
    """Public, because automated tests start here. It can only make a new user of its own."""
    try:
        return TokenOut(token=auth.create_eval_user(session, body.model_dump(), client_ip(request)))
    except TooManyEvalTokens as error:
        raise Refused(
            429,
            "TOO_MANY_REQUESTS",
            "Too many test tokens from your network. Please try again later",
            headers={"Retry-After": str(error.retry_after)},
        ) from None
