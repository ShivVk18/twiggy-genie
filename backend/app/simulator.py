"""Releases scheduled orders at their time, and moves orders along in the background, in place of a
real restaurant and driver."""

import logging
from threading import Event, Thread

from sqlalchemy.exc import ProgrammingError
from sqlmodel import Session

from app.db import engine
from app.models import utcnow
from app.services.orders import (
    advance_due_orders,
    next_step_due,
    release_due_orders,
    simulator_alarm,
)

logger = logging.getLogger(__name__)
RETRY_SECONDS = 5  # after a database error
SHORTEST_WAIT = 0.2  # when an order is due but a cancel is holding it


class Simulator:
    """A thread, because our database code is sync and would block FastAPI's event loop.

    It keeps nothing in memory: what to do next is in orders.next_step_at and orders.release_at. It
    sleeps until the earliest of them and runs no queries at all, so that a serverless database can
    sleep too. The first look is at startup, which also catches what came due while we were off.
    """

    def __init__(self) -> None:
        self._stopping = Event()
        self._thread = Thread(target=self._run, name="order-simulator", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Let the current step finish, then end."""
        self._stopping.set()
        simulator_alarm.set()
        self._thread.join()

    def _run(self) -> None:
        last_problem = None
        while True:
            # Cleared before anything is read, so an alarm from here on is never lost.
            simulator_alarm.clear()
            if self._stopping.is_set():
                return
            try:
                with Session(engine) as session:
                    advance_due_orders(session, utcnow())
                    release_due_orders(session, utcnow())
                    due = next_step_due(session)
                wait = max((due - utcnow()).total_seconds(), SHORTEST_WAIT) if due else None
                if last_problem:
                    logger.warning("Order simulator is working again")
                last_problem = None
            except Exception as error:
                # The database may be away for a moment. Orders stay due, so try again.
                wait = RETRY_SECONDS
                problem = type(error).__name__
                if isinstance(error, ProgrammingError):
                    problem += ". The database may be out of date. Run: uv run alembic upgrade head"
                if problem != last_problem:  # say it once, not at every try
                    logger.error("Order simulator step failed: %s", problem)
                last_problem = problem
            simulator_alarm.wait(wait)  # None: until an order is placed
