"""The database engine and the session each request uses."""

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine
from sqlmodel import Session, create_engine

from app.config import get_settings


def make_engine(url: str) -> Engine:
    return create_engine(
        url,
        # Check a connection before using it: Neon closes idle ones.
        pool_pre_ping=True,
        # A logged database error must not include values such as password hashes.
        hide_parameters=True,
        connect_args={
            # Poolers (PgBouncer) share connections, so prepared statements would go missing.
            "prepare_threshold": None,
            "connect_timeout": 10,
        },
    )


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
