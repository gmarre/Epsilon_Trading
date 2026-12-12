from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest

from noam.core.clock import FixedClock, SystemClock


def test_system_clock_is_utc_aware() -> None:
    now = SystemClock().now()
    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


def test_fixed_clock_returns_utc() -> None:
    paris = timezone(timedelta(hours=1))
    clock = FixedClock(datetime(2026, 12, 11, 19, 30, tzinfo=paris))
    assert clock.now() == datetime(2026, 12, 11, 18, 30, tzinfo=UTC)
    assert clock.now().tzinfo is UTC


def test_fixed_clock_rejects_naive_datetime() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FixedClock(datetime(2026, 12, 11))  # noqa: DTZ001
