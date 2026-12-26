"""Points the whole app at the test database BEFORE any app module opens a connection."""

import os

import psycopg
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import text
from sqlalchemy.engine import make_url

from alembic import command
from app.config import BACKEND_DIR, get_settings


def require_test_database(url: str | None) -> str:
    """The tests drop every table, so refuse any database not clearly meant for that."""
    if not url:
        raise pytest.UsageError("Set TEST_DATABASE_URL in .env. See .env.example.")
    name = make_url(url).database or ""
    if not name.endswith("_test"):
        raise pytest.UsageError(f'Refusing to run: database "{name}" does not end in _test.')
    return url


TEST_URL = require_test_database(get_settings().test_database_url)
os.environ["DATABASE_URL"] = TEST_URL
os.environ["PUBLIC_HOST"] = "genie.example.com"
os.environ["PUBLIC_URL"] = "https://genie.example.com"
get_settings.cache_clear()

from sqlmodel import Session  # noqa: E402

from app.db import engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


def create_test_database() -> None:
    url = make_url(TEST_URL).set(drivername="postgresql")
    admin = url.set(database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True) as connection:
        found = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", [url.database]
        ).fetchone()
        if not found:
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(url.database)))


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    return Config(BACKEND_DIR / "alembic.ini")


@pytest.fixture(scope="session")
def migrated(alembic_config: Config) -> None:
    create_test_database()
    command.downgrade(alembic_config, "base")
    command.upgrade(alembic_config, "head")


@pytest.fixture
def session(migrated: None):
    """A freshly seeded database. Anything a test adds without committing is rolled back."""
    with Session(engine) as session:
        seed(session)
        yield session
        session.rollback()


@pytest.fixture
def client(session: Session) -> TestClient:
    """The API, with no accounts and no failed logins left over from another test."""
    session.execute(text("DELETE FROM orders"))
    session.execute(text("DELETE FROM users"))
    session.execute(text("DELETE FROM login_failures"))
    session.commit()
    return TestClient(app)
