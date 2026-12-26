"""Slows down password guessing."""

from datetime import timedelta

from sqlalchemy import delete, func, text
from sqlmodel import Session, col, select

from app.models import LoginFailure, utcnow

WINDOW = timedelta(minutes=15)
MAX_PER_EMAIL = 5  # from one IP, for one email
MAX_PER_IP = 30  # from one IP, for all emails together


class TooManyLogins(Exception):
    """This IP must wait before trying again."""


def start_attempt(session: Session, ip: str, email: str) -> None:
    """Count this login as failed before checking it, so a burst of requests cannot slip through.

    A correct password clears it again.
    """
    # One attempt per IP at a time while counting. The lock ends at commit or rollback.
    session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:ip))"), {"ip": ip})
    session.execute(delete(LoginFailure).where(col(LoginFailure.created_at) < utcnow() - WINDOW))
    for_email, for_ip = session.exec(
        select(
            func.count().filter(col(LoginFailure.email) == email),
            func.count(),
        ).where(LoginFailure.ip == ip)
    ).one()
    if for_email >= MAX_PER_EMAIL or for_ip >= MAX_PER_IP:
        session.rollback()
        raise TooManyLogins
    session.add(LoginFailure(ip=ip, email=email))
    session.commit()


def clear_failures(session: Session, ip: str, email: str) -> None:
    session.execute(
        delete(LoginFailure).where(col(LoginFailure.ip) == ip, col(LoginFailure.email) == email)
    )
