"""A clock that the tests move by hand."""

from datetime import UTC, datetime, timedelta

from app import models


class Clock:
    """Every utcnow() in the app reads `datetime` in app/models.py, so it is replaced there."""

    def __init__(self, monkeypatch, now: datetime):
        self.now = now.astimezone(UTC)
        clock = self

        class FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.now.astimezone(tz)

        monkeypatch.setattr(models, "datetime", FakeDatetime)

    def forward(self, **time) -> datetime:
        self.now += timedelta(**time)
        return self.now

    def to(self, moment: datetime | str) -> datetime:
        self.now = datetime.fromisoformat(moment) if isinstance(moment, str) else moment
        return self.now
