"""The database engine and the session each request uses."""

import time
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, event
from sqlalchemy.exc import InvalidatePoolError
from sqlmodel import Session, create_engine

from app.config import get_settings

# Neon closes a connection only after minutes without use.
IDLE_SECONDS = 60


def make_engine(url: str) -> Engine:
    engine = create_engine(
        url,
        # A logged database error must not include values such as password hashes.
        hide_parameters=True,
        connect_args={
            # Poolers (PgBouncer) share connections, so prepared statements would go missing.
            "prepare_threshold": None,
            "connect_timeout": 10,
        },
    )
    _check_idle_connections(engine)
    return engine


def _check_idle_connections(engine: Engine) -> None:
    """Like pool_pre_ping, but only for a connection that has been idle for a while.

    A check is one more trip to the database, and pool_pre_ping makes it for every request.
    """

    @event.listens_for(engine, "checkin")
    def note_time(_connection, record) -> None:
        record.info["idle_since"] = time.monotonic()

    @event.listens_for(engine, "checkout")
    def check(connection, record, _fairy) -> None:
        since = record.info.get("idle_since")  # a new connection has none
        if since is None or time.monotonic() - since < IDLE_SECONDS:
            return
        try:
            engine.dialect.do_ping(connection)
        except engine.dialect.loaded_dbapi.Error as error:
            raise InvalidatePoolError from error  # the pool opens a new one


engine = make_engine(get_settings().database_url)


def get_session() -> Iterator[Session]:
    with Session(engine) as session:
        yield session


@contextmanager
def transaction(session: Session) -> Iterator[None]:
    """Save everything done inside, or nothing at all. Also releases any row locks."""
    try:
        yield
        session.commit()
    except BaseException:
        session.rollback()
        raise
