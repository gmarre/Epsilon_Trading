from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from noam.core.calendar import NotASessionError, TradingCalendar, xnys


def test_holidays_and_unscheduled_closures_are_not_sessions() -> None:
    cal = xnys()
    assert cal.is_session(date(2019, 11, 29))  # day after Thanksgiving, early close
    assert not cal.is_session(date(2019, 11, 28))  # Thanksgiving
    assert not cal.is_session(date(2018, 12, 5))  # national day of mourning (G. H. W. Bush)
    assert not cal.is_session(date(2019, 11, 30))  # Saturday
    assert len(cal.sessions_in_range(date(2019, 1, 1), date(2019, 12, 31))) == 252


def test_previous_and_next_session_skip_closed_days() -> None:
    cal = xnys()
    assert cal.previous_session(date(2019, 11, 29)) == date(2019, 11, 27)
    assert cal.previous_session(date(2019, 11, 30)) == date(2019, 11, 29)  # from a Saturday
    assert cal.previous_session(date(2018, 12, 6)) == date(2018, 12, 4)
    assert cal.next_session(date(2019, 11, 27)) == date(2019, 11, 29)
    assert cal.next_session(date(2019, 11, 29)) == date(2019, 12, 2)
    assert cal.session_offset(date(2019, 12, 2), -2) == date(2019, 11, 27)


def test_early_close_session_is_210_minutes() -> None:
    cal = xnys()
    day = date(2019, 11, 29)
    assert cal.is_early_close(day)
    assert cal.session_minutes(day) == 210
    assert cal.session_close(day) == datetime(2019, 11, 29, 18, 0, tzinfo=UTC)  # 13:00 EST
    assert not cal.is_early_close(date(2019, 11, 27))
    assert cal.session_minutes(date(2019, 11, 27)) == 390
    assert cal.is_early_close(date(2019, 7, 3))


def test_minutes_since_open_follows_daylight_saving_time() -> None:
    cal = xnys()
    winter = datetime(2019, 11, 29, 14, 31, tzinfo=UTC)  # 09:31 EST: first bar complete
    summer = datetime(2019, 7, 3, 13, 31, tzinfo=UTC)  # 09:31 EDT
    assert cal.minutes_since_open(winter) == 1.0
    assert cal.minutes_since_open(summer) == 1.0
    assert cal.minutes_since_open(datetime(2019, 11, 29, 18, 0, tzinfo=UTC)) == 210.0
    assert cal.minutes_since_open(datetime(2019, 11, 29, 14, 0, tzinfo=UTC)) == -30.0


def test_queries_on_closed_days_fail_clearly() -> None:
    cal = xnys()
    with pytest.raises(NotASessionError):
        cal.session_open(date(2019, 11, 28))
    with pytest.raises(NotASessionError):
        cal.minutes_since_open(datetime(2019, 11, 28, 15, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="timezone-aware"):
        cal.minutes_since_open(datetime(2019, 11, 29, 15, 0))  # noqa: DTZ001 - naive on purpose


def test_calendar_validates_its_inputs() -> None:
    day = date(2020, 1, 2)
    opens = [datetime(2020, 1, 2, 14, 30, tzinfo=UTC)]
    closes = [datetime(2020, 1, 2, 21, 0, tzinfo=UTC)]
    cal = TradingCalendar([day], opens, closes)
    assert cal.first_session == cal.last_session == day
    with pytest.raises(LookupError):
        cal.next_session(day)
    with pytest.raises(ValueError, match="same length"):
        TradingCalendar([day], opens, [])
    with pytest.raises(ValueError, match="timezone-aware"):
        TradingCalendar([day], [datetime(2020, 1, 2, 14, 30)], closes)  # noqa: DTZ001
    with pytest.raises(ValueError, match="increasing"):
        TradingCalendar([day, day], opens * 2, closes * 2)


def test_week_end_is_thursday_when_friday_is_closed() -> None:
    cal = xnys()
    assert cal.is_week_end(date(2024, 3, 28))  # Good Friday 2024-03-29 closed
    assert not cal.is_week_end(date(2024, 3, 27))
    assert cal.is_week_end(date(2025, 7, 3))  # Independence Day on a Friday
    assert cal.is_week_end(date(2026, 12, 24))  # Christmas on a Friday
    assert cal.is_week_end(date(2024, 6, 14))  # an ordinary Friday
    assert not cal.is_week_end(date(2024, 6, 13))
    assert cal.is_week_end(date(2018, 12, 4)) is False  # closure on Wed 2018-12-05
