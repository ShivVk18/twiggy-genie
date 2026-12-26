from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from app.db import get_session
from app.services.health import database_answers

router = APIRouter()


@router.get("/health")
def health(session: Annotated[Session, Depends(get_session)]) -> dict[str, str]:
    if not database_answers(session):
        raise HTTPException(status_code=503, detail="database unavailable")
    return {"status": "ok"}
