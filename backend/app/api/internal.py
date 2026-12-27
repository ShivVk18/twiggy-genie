"""For a timer outside the app. A host that is asleep cannot wake itself at release_at."""

import hmac
import logging
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.api.deps import SessionDep
from app.api.errors import Refused
from app.config import get_settings
from app.models import utcnow
from app.schemas import ReleasedOut
from app.services import orders

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/internal")


def require_secret(
    header: Annotated[HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))],
) -> None:
    secret = get_settings().release_secret
    if secret is None:
        logger.warning("/internal/release-due was called, but RELEASE_SECRET is not set")
        raise Refused(503, "NOT_ENABLED", "This service is not enabled")
    given = header.credentials if header else ""
    # Takes the same time however much of it is right, so it cannot be guessed bit by bit.
    if not hmac.compare_digest(given.encode(), secret.get_secret_value().encode()):
        raise Refused(
            401,
            "WRONG_SECRET",
            "The secret is missing or incorrect",
            {"WWW-Authenticate": "Bearer"},
        )


@router.post("/release-due", dependencies=[Depends(require_secret)])
def release_due(session: SessionDep) -> ReleasedOut:
    """Release the scheduled orders that are due. Calling it more often changes nothing."""
    result = orders.release_due_orders(session, utcnow())
    orders.simulator_alarm.set()  # it may have slept past its time together with the host
    return result
