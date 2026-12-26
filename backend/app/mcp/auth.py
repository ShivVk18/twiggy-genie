"""Who is calling. The token decides, and nothing a tool receives can change it."""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

import anyio.to_thread
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError
from sqlmodel import Session

from app.db import engine
from app.mcp.errors import tool_error
from app.models import User
from app.services.auth import user_from_token
from app.services.errors import AppError


def _check(raw: str) -> AccessToken | None:
    with Session(engine) as session:
        user = user_from_token(session, raw)
        if user is None:
            return None
        return AccessToken(token=raw, client_id="twiggy-genie", scopes=[], subject=str(user.id))


class TokenChecker:
    """The SDK calls this for every request. None becomes a 401."""

    async def verify_token(self, token: str) -> AccessToken | None:
        # Our database code blocks, so keep it off the event loop.
        return await anyio.to_thread.run_sync(_check, token)


@contextmanager
def signed_in() -> Iterator[tuple[Session, User]]:
    """A database session and the token's user, for one tool call.

    Every tool runs inside this, so every AppError reaches the AI as a readable ToolError.
    """
    access = get_access_token()
    with Session(engine) as session:
        user = session.get(User, UUID(access.subject)) if access and access.subject else None
        if user is None:
            raise ToolError("NOT_SIGNED_IN: This account no longer exists. Tell the user.")
        try:
            yield session, user
        except AppError as error:
            raise tool_error(error) from error
