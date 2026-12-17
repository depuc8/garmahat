from datetime import UTC, datetime, timedelta, timezone

import pytest

from garmahat.testing.clock import FakeClock


def test_clock() -> None:
    start = datetime(2026, 12, 17, 5, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    clock = FakeClock(start)
    assert clock.now() == datetime(2026, 12, 17, tzinfo=UTC)
    clock.advance(90)
    assert clock.now() == start + timedelta(seconds=90)
    with pytest.raises(ValueError):
        clock.advance(-1)
