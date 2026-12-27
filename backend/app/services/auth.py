"""Accounts and tokens, for the API, the website and the MCP server."""

import hashlib
import secrets
from datetime import timedelta
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, col, select

from app.config import get_settings
from app.models import ApiToken, User, utcnow
from app.services.login_limit import clear_failures, count_guest, eval_tokens, start_attempt
from app.services.profile import apply_profile

TOKEN_LIFETIMES = {
    "login": timedelta(days=30),
    "mcp": timedelta(days=90),
    "eval": timedelta(hours=24),
    "guest": timedelta(days=7),
}

_hasher = PasswordHasher()  # Argon2id
# Checked when an email is unknown, so that takes as long as a wrong password.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(32))


class EmailTaken(Exception):
    pass


class BadLogin(Exception):
    """Wrong email or wrong password. We never say which."""


def _password_matches(password_hash: str | None, password: str) -> bool:
    try:
        _hasher.verify(password_hash or _DUMMY_HASH, password)
    except VerificationError:
        return False
    return password_hash is not None


def _hash_token(raw: str) -> str:
    # A plain fast hash is enough: the token is 32 random bytes, so it cannot be guessed.
    return hashlib.sha256(raw.encode()).hexdigest()


def _add_token(
    session: Session, user_id: UUID, kind: str, name: str | None = None
) -> tuple[str, ApiToken]:
    """Returns the raw token, which exists only here, and the row to store. The caller commits."""
    raw = "twg_" + secrets.token_urlsafe(32)
    now = utcnow()
    token = ApiToken(
        token_hash=_hash_token(raw),
        user_id=user_id,
        kind=kind,
        name=name,
        created_at=now,
        expires_at=now + TOKEN_LIFETIMES[kind],
    )
    session.add(token)
    return raw, token


def _is_active():
    return col(ApiToken.revoked_at).is_(None), col(ApiToken.expires_at) > utcnow()


def user_from_token(session: Session, raw: str) -> User | None:
    """The one place that turns a bearer token into a user."""
    if not raw:
        return None  # a visitor who is not logged in need not wait for the database
    return session.exec(
        select(User)
        .join(ApiToken, col(ApiToken.user_id) == User.id)
        .where(ApiToken.token_hash == _hash_token(raw), *_is_active())
    ).first()


def sign_up(
    session: Session, email: str, password: str, name: str, profile: dict
) -> tuple[str, User]:
    user = User(email=email, password_hash=_hasher.hash(password), name=name)
    apply_profile(session, user, profile)
    session.add(user)
    try:
        session.flush()
    except IntegrityError as error:
        session.rollback()
        # The unique rule in the database decides, so two signups at once cannot both win.
        if error.orig.diag.constraint_name == "uq_users_email":
            raise EmailTaken from None
        raise
    raw, _ = _add_token(session, user.id, "login")
    session.commit()
    session.refresh(user)
    return raw, user


def log_in(session: Session, email: str, password: str, ip: str) -> str:
    start_attempt(session, ip, email)
    user = session.exec(select(User).where(User.email == email)).first()
    if not _password_matches(user.password_hash if user else None, password):
        raise BadLogin
    clear_failures(session, ip, email)
    raw, _ = _add_token(session, user.id, "login")
    session.commit()
    return raw


def log_out(session: Session, raw: str) -> None:
    token = session.get(ApiToken, _hash_token(raw))
    if token and token.revoked_at is None:
        token.revoked_at = utcnow()
        session.commit()


def create_mcp_token(session: Session, user: User, name: str) -> tuple[str, ApiToken]:
    raw, token = _add_token(session, user.id, "mcp", name)
    session.commit()
    session.refresh(token)
    return raw, token


def list_tokens(session: Session, user: User) -> list[ApiToken]:
    """The user's working tokens, newest first."""
    return list(
        session.exec(
            select(ApiToken)
            .where(ApiToken.user_id == user.id, *_is_active())
            .order_by(col(ApiToken.created_at).desc())
        )
    )


def revoke_token(session: Session, user: User, token_id: UUID) -> bool:
    """False when this user has no such token, including when it belongs to someone else."""
    token = session.exec(
        select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user.id)
    ).first()
    if token is None:
        return False
    if token.revoked_at is None:
        token.revoked_at = utcnow()
        session.commit()
    return True


def create_eval_user(session: Session, profile: dict, ip: str) -> str:
    """A new throwaway user for the automated tests. It has no password, so nobody can log in."""
    eval_tokens.add(ip, get_settings().eval_tokens_per_hour)
    user = User(email=f"eval-{uuid4()}@eval.invalid", name="Eval user", is_eval=True)
    apply_profile(session, user, profile)
    session.add(user)
    session.flush()
    raw, _ = _add_token(session, user.id, "eval")
    session.commit()
    return raw


def create_guest(session: Session, profile: dict, ip: str) -> tuple[str, User]:
    """Someone trying the website without an account. Like an eval user, but limited per IP."""
    count_guest(session, ip)
    user = User(email=f"guest-{uuid4()}@guest.invalid", name="Guest", is_guest=True)
    apply_profile(session, user, profile)
    session.add(user)
    session.flush()
    raw, _ = _add_token(session, user.id, "guest")
    session.commit()
    session.refresh(user)
    return raw, user
