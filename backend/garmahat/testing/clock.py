from datetime import UTC, datetime, timedelta


class FakeClock:
    """A deterministic UTC clock that advances only when instructed."""

    def __init__(self, start: datetime = datetime(2026, 12, 17, tzinfo=UTC)) -> None:
        if start.utcoffset() is None:
            raise ValueError("start must include a timezone")
        self._now = start.astimezone(UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("cannot move backwards")
        self._now += timedelta(seconds=seconds)
