"""Shared by every route."""

from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session
from starlette.requests import HTTPConnection

from app.api.errors import Refused
from app.api.origin import require_our_origin
from app.db import get_session
from app.models import User
from app.services.auth import user_from_token

SessionDep = Annotated[Session, Depends(get_session)]

COOKIE = "genie_session"
ONLY_READS = {"GET", "HEAD", "OPTIONS"}


def client_ip(connection: HTTPConnection) -> str:
    return connection.client.host if connection.client else "unknown"


def get_raw_token(
    request: Request,
    header: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> str:
    """From the header, or else from the cookie of our own website.

    A browser adds the cookie by itself, also when another site makes the request. So a cookie
    may change something only when the request comes from our own pages. A header is never added
    by itself, so it needs no such check.
    """
    if header:
        return header.credentials
    cookie = request.cookies.get(COOKIE, "")
    if cookie and request.method not in ONLY_READS:
        require_our_origin(request)
    return cookie


RawToken = Annotated[str, Depends(get_raw_token)]


def get_current_user(session: SessionDep, raw: RawToken) -> User:
    """The only source of the user. Nothing in a body, query or URL can choose one."""
    user = user_from_token(session, raw)
    if user is None:
        raise Refused(
            401,
            "NOT_SIGNED_IN",
            "Please sign in to continue. Your session or token is missing, expired or revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
