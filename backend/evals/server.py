"""The real app on a real port, with a database of its own so that yours stays clean.

The database is `genie_evals`, next to the one in TEST_DATABASE_URL. EVAL_DATABASE_URL overrides it.
"""

import logging
import os
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
import uvicorn
from psycopg import sql
from sqlalchemy.engine import make_url

from app.config import BACKEND_DIR, get_settings, to_psycopg_url


def eval_database(name: str = "genie_evals") -> str:
    if own := os.environ.get("EVAL_DATABASE_URL"):
        url = make_url(to_psycopg_url(own))
        if name != "genie_evals":  # the golden cases empty their database, so it is never that one
            url = url.set(database=name)
    elif test := get_settings().test_database_url:
        url = make_url(test).set(database=name)
    else:
        sys.exit("Set TEST_DATABASE_URL in .env, or EVAL_DATABASE_URL. See .env.example.")
    main = make_url(get_settings().database_url)
    if (url.host, url.port, url.database) == (main.host, main.port, main.database):
        sys.exit(
            "The evals make many users and orders. Give them a database other than the main one."
        )
    return url.render_as_string(hide_password=False)


def _create(url: str) -> None:
    target = make_url(url).set(drivername="postgresql")
    admin = target.set(database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True, connect_timeout=10) as connection:
        if not connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", [target.database]
        ).fetchone():
            connection.execute(
                sql.SQL("CREATE DATABASE {}").format(sql.Identifier(target.database))
            )


def drop(url: str) -> None:
    """Only for a database that a golden run made for itself."""
    target = make_url(url).set(drivername="postgresql")
    if not (target.database or "").startswith("genie_golden_"):
        raise ValueError(f"not dropping {target.database}")
    admin = target.set(database="postgres").render_as_string(hide_password=False)
    with psycopg.connect(admin, autocommit=True, connect_timeout=10) as connection:
        name = sql.Identifier(target.database)
        connection.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(name))


@contextmanager
def running_app(name: str = "genie_evals") -> Iterator[tuple[str, str]]:
    """Gives the address of the site, and a psycopg address of its database."""
    url = eval_database(name)
    _create(url)
    # Before any app module opens a connection.
    os.environ |= {"DATABASE_URL": url, "PUBLIC_HOST": "localhost"}
    get_settings.cache_clear()

    from alembic.config import Config
    from sqlmodel import Session

    from alembic import command
    from app.db import engine
    from app.main import app
    from app.seed import seed

    command.upgrade(Config(BACKEND_DIR / "alembic.ini"), "head")
    logging.getLogger().setLevel(logging.WARNING)
    with Session(engine) as session:
        seed(session)

    server = uvicorn.Server(uvicorn.Config(app, port=0, log_config=None))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            sys.exit("The app did not start")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        database = make_url(url).set(drivername="postgresql")
        yield f"http://localhost:{port}", database.render_as_string(hide_password=False)
    finally:
        server.should_exit = True
        thread.join(15)
