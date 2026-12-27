"""Counts what voice uses, in Postgres, so that a restart forgets nothing."""

import logging
from datetime import datetime, time, timedelta
from uuid import UUID

from sqlalchemy import text
from sqlmodel import Session, col, func, or_, select, update

from app.config import get_settings
from app.db import transaction
from app.models import VoiceUse, utcnow
from app.services.errors import AppError
from app.services.geo import INDIA

logger = logging.getLogger(__name__)

USED = or_(col(VoiceUse.ok).is_(None), col(VoiceUse.ok))  # running or done, but not failed


def day_start(now: datetime | None = None) -> datetime:
    today = (now or utcnow()).astimezone(INDIA).date()
    return datetime.combine(today, time(), INDIA)


def _check_limits(session: Session, user_id: UUID, kind: str, amount: float) -> None:
    settings = get_settings()
    seconds, replies = session.exec(
        select(func.coalesce(func.sum(VoiceUse.amount), 0), func.count()).where(
            VoiceUse.kind == kind, VoiceUse.created_at >= day_start(), USED
        )
    ).one()
    if kind == "stt":
        full = seconds + amount > settings.voice_stt_minutes_per_day * 60
        most_for_user = settings.voice_stt_per_user_hour
    else:
        full = replies >= settings.voice_tts_replies_per_day
        most_for_user = settings.voice_tts_per_user_hour
    if full:
        raise AppError("VOICE_LIMIT", "Voice has reached its limit for today. Please type instead")
    # Failed ones count here too, so that nobody can keep knocking on a broken provider.
    by_user = session.exec(
        select(func.count()).where(
            VoiceUse.kind == kind,
            VoiceUse.user_id == user_id,
            VoiceUse.created_at > utcnow() - timedelta(hours=1),
            col(VoiceUse.is_fallback).is_(False),
        )
    ).one()
    if by_user >= most_for_user:
        raise AppError("VOICE_LIMIT", "You have used voice a lot in this hour. Please type instead")


def start(
    session: Session,
    user_id: UUID,
    kind: str,
    provider: str,
    amount: float,
    cost: float,
    is_fallback: bool = False,
) -> int:
    """Count it before it is sent, so that many requests at once cannot pass the limit together."""
    with transaction(session):
        session.execute(text("SELECT pg_advisory_xact_lock(hashtext('voice'))"))
        if not is_fallback:
            _check_limits(session, user_id, kind, amount)
        use = VoiceUse(
            user_id=user_id,
            kind=kind,
            provider=provider,
            amount=amount,
            cost_rupees=cost,
            is_fallback=is_fallback,
        )
        session.add(use)
        session.flush()
        return use.id


def finish(session: Session, use_id: int, ok: bool) -> None:
    with transaction(session):
        values = {"ok": True} if ok else {"ok": False, "cost_rupees": 0}
        session.exec(update(VoiceUse).where(col(VoiceUse.id) == use_id).values(**values))
        use = session.exec(select(VoiceUse).where(VoiceUse.id == use_id)).one()
        unit = "s" if use.kind == "stt" else "characters"
        logger.info(
            "%s %s: %.1f %s, ₹%.3f, %s",
            *(use.kind, use.provider, use.amount, unit, use.cost_rupees),
            "ok" if ok else "failed",
        )


def today(session: Session) -> list[tuple]:
    """(kind, provider, done, failed, amount, rupees) for each provider used today."""
    return session.exec(
        select(
            VoiceUse.kind,
            VoiceUse.provider,
            func.count().filter(USED),
            func.count().filter(col(VoiceUse.ok).is_(False)),
            func.coalesce(func.sum(VoiceUse.amount).filter(USED), 0),
            func.sum(VoiceUse.cost_rupees),
        )
        .where(VoiceUse.created_at >= day_start())
        .group_by(VoiceUse.kind, VoiceUse.provider)
        .order_by(VoiceUse.kind, VoiceUse.provider)
    ).all()
