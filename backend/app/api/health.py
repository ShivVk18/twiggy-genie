from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlmodel import Session

from app.api.errors import Refused
from app.db import get_session
from app.services.health import database_answers

router = APIRouter()


@router.get("/health")
def health(request: Request, session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
    """Ready once the database has answered. After that, only whether the app is running.

    A host asks this every few seconds, day and night. A query each time would never let a
    serverless database sleep, and restarting the app would not repair a database anyway.
    """
    state = request.app.state
    if not getattr(state, "database_answered", False):
        if not database_answers(session):
            raise Refused(503, "DATABASE_UNAVAILABLE", "The database is not available")
        state.database_answered = True
    return {"status": "ok"}
