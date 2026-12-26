"""Shared by every route."""

from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlmodel import Session

from app.db import get_session
from app.models import User
from app.services.auth import user_from_token

SessionDep = Annotated[Session, Depends(get_session)]


def get_raw_token(
    header: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> str:
    return header.credentials if header else ""


RawToken = Annotated[str, Depends(get_raw_token)]


def get_current_user(session: SessionDep, raw: RawToken) -> User:
    """The only source of the user. Nothing in a body, query or URL can choose one."""
    user = user_from_token(session, raw)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Missing, expired or revoked token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]
