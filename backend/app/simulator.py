"""Moves orders along in the background, in place of a real restaurant and driver."""

import logging
from threading import Event, Thread

from sqlalchemy.exc import ProgrammingError
from sqlmodel import Session

from app.db import engine
from app.models import utcnow
from app.services.orders import advance_due_orders

logger = logging.getLogger(__name__)
CHECK_EVERY_SECONDS = 1


class Simulator:
    """A thread, because our database code is sync and would block FastAPI's event loop.

    It keeps nothing in memory: what to do next is in orders.next_step_at.
    """

    def __init__(self) -> None:
        self._stopping = Event()
        self._thread = Thread(target=self._run, name="order-simulator", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Let the current step finish, then end."""
        self._stopping.set()
        self._thread.join()

    def _run(self) -> None:
        last_problem = None
        while not self._stopping.is_set():
            try:
                with Session(engine) as session:
                    advance_due_orders(session, utcnow())
                if last_problem:
                    logger.warning("Order simulator is working again")
                last_problem = None
            except Exception as error:
                # The database may be away for a moment. Orders stay due, so try again.
                problem = type(error).__name__
                if isinstance(error, ProgrammingError):
                    problem += ". The database may be out of date. Run: uv run alembic upgrade head"
                if problem != last_problem:  # say it once, not every second
                    logger.error("Order simulator step failed: %s", problem)
                last_problem = problem
            self._stopping.wait(CHECK_EVERY_SECONDS)
