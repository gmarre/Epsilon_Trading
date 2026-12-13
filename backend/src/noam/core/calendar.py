"""NYSE trading calendar (XNYS), shared by the data builds, the engine and the live runtime.

Sessions, opens and closes come from `exchange_calendars` (holidays, unscheduled closures
such as 2018-12-05, early closes at 13:00 New York time). They are loaded once into plain
Python lists: every query is a dictionary lookup or a binary search, without pandas.

Times are tz-aware UTC; a session is identified by its New York date.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Sequence
from datetime import UTC, date, datetime, time
from functools import lru_cache
from itertools import pairwise
from zoneinfo import ZoneInfo

NEW_YORK = ZoneInfo("America/New_York")
REGULAR_CLOSE = time(16, 0)
CALENDAR_START = date(2003, 1, 1)
CALENDAR_END = date(2030, 12, 31)


class NotASessionError(ValueError):
    """The date is not an XNYS session."""


class TradingCalendar:
    """Sessions of one exchange with their open and close instants (UTC)."""

    def __init__(
        self, sessions: Sequence[date], opens: Sequence[datetime], closes: Sequence[datetime]
    ) -> None:
        if not (len(sessions) == len(opens) == len(closes)):
            raise ValueError("sessions, opens and closes must have the same length")
        if any(a >= b for a, b in pairwise(sessions)):
            raise ValueError("sessions must be strictly increasing")
        for instant in (*opens, *closes):
            if instant.tzinfo is None:
                raise ValueError("open and close instants must be timezone-aware")
        self._sessions = list(sessions)
        self._opens = [o.astimezone(UTC) for o in opens]
        self._closes = [c.astimezone(UTC) for c in closes]
        self._index = {s: i for i, s in enumerate(self._sessions)}

    @property
    def first_session(self) -> date:
        return self._sessions[0]

    @property
    def last_session(self) -> date:
        return self._sessions[-1]

    def is_session(self, day: date) -> bool:
        return day in self._index

    def _position(self, day: date) -> int:
        try:
            return self._index[day]
        except KeyError:
            raise NotASessionError(f"{day.isoformat()} n'est pas une séance XNYS") from None

    def previous_session(self, day: date) -> date:
        """Last session strictly before `day` (which need not be a session)."""
        i = bisect_left(self._sessions, day) - 1
        if i < 0:
            raise LookupError(f"aucune séance avant le {day.isoformat()} dans le calendrier")
        return self._sessions[i]

    def next_session(self, day: date) -> date:
        """First session strictly after `day` (which need not be a session)."""
        i = bisect_right(self._sessions, day)
        if i >= len(self._sessions):
            raise LookupError(f"aucune séance après le {day.isoformat()} dans le calendrier")
        return self._sessions[i]

    def sessions_in_range(self, start: date, end: date) -> list[date]:
        """Sessions s with start <= s <= end."""
        return self._sessions[
            bisect_left(self._sessions, start) : bisect_right(self._sessions, end)
        ]

    def session_offset(self, day: date, count: int) -> date:
        """The session `count` sessions after (or before, if negative) the session `day`."""
        i = self._position(day) + count
        if not 0 <= i < len(self._sessions):
            raise LookupError(f"décalage de {count} séances hors du calendrier")
        return self._sessions[i]

    def is_week_end(self, day: date) -> bool:
        """True for the last session of its calendar week (Monday to Sunday): the Friday, or
        the Thursday when the Friday is closed (Good Friday, Independence Day…). Weekly scans
        run after this session (SCN-001, SCN-006)."""
        i = self._position(day)
        if i + 1 >= len(self._sessions):
            raise LookupError(f"fin de semaine du {day.isoformat()} hors du calendrier")
        return self._sessions[i + 1].isocalendar()[:2] != day.isocalendar()[:2]

    def session_open(self, day: date) -> datetime:
        return self._opens[self._position(day)]

    def session_close(self, day: date) -> datetime:
        return self._closes[self._position(day)]

    def is_early_close(self, day: date) -> bool:
        """True when the session closes before 16:00 New York time (13:00 in practice)."""
        return self.session_close(day).astimezone(NEW_YORK).time() < REGULAR_CLOSE

    def session_minutes(self, day: date) -> int:
        """Length of the regular session in minutes (390, or 210 on an early close)."""
        span = self.session_close(day) - self.session_open(day)
        return int(span.total_seconds() // 60)

    def session_of(self, instant: datetime) -> date:
        """New York date of an instant (the session it belongs to, if any)."""
        if instant.tzinfo is None:
            raise ValueError("instant must be timezone-aware")
        return instant.astimezone(NEW_YORK).date()

    def minutes_since_open(self, instant: datetime) -> float:
        """Minutes elapsed between the open of the instant's session and the instant.

        Negative before the open, above `session_minutes` after the close. A 1-minute bar
        starting at 09:30 is complete at 09:31: the decision taken on it sees 1.0.
        """
        day = self.session_of(instant)
        return (instant - self.session_open(day)).total_seconds() / 60.0


@lru_cache(maxsize=1)
def xnys() -> TradingCalendar:
    """The NYSE calendar from 2003 to 2030 (loaded once per process)."""
    import exchange_calendars as xcals  # pyright: ignore[reportMissingTypeStubs]

    cal = xcals.get_calendar(  # pyright: ignore[reportUnknownMemberType]
        "XNYS", start=CALENDAR_START.isoformat(), end=CALENDAR_END.isoformat()
    )
    labels = cal.sessions  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    sessions: list[date] = [ts.date() for ts in labels]  # pyright: ignore[reportUnknownVariableType, reportUnknownMemberType]
    opens: list[datetime] = [
        ts.to_pydatetime()  # pyright: ignore[reportUnknownMemberType]
        for ts in cal.opens  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    ]
    closes: list[datetime] = [
        ts.to_pydatetime()  # pyright: ignore[reportUnknownMemberType]
        for ts in cal.closes  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    ]
    return TradingCalendar(sessions, opens, closes)
