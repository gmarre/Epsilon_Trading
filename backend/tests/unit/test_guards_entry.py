"""Hard rules of a new entry (guards.entry): HR-01 to HR-04 parameters, HR-03, HR-04."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest

from noam.core.calendar import xnys
from noam.data.events.macro import read_macro_calendar, repo_macro_calendar
from noam.guards.entry import EarningsBlackout, EarningsIndex, entry_rules, macro_blocked_sessions
from noam.strategy.hard_rules import load_hard_rules

RULE = EarningsBlackout(
    days=3,
    unknown_date_blocks=False,
    unknown_window_days=100,
    proxy_blackout_days=7,
    sixk_shift_sessions=1,
)


def test_parameters_of_config_hard_rules_and_their_tightening() -> None:
    hard = load_hard_rules()
    rules = entry_rules(hard)
    assert (rules.max_risky, rules.max_new) == (2, 3)
    assert rules.macro_events == ("FOMC", "CPI", "PCE", "JACKSON_HOLE")
    assert rules.earnings is not None and rules.earnings.days == 3
    tighter = entry_rules(hard, {"max_new_positions_per_session": 2, "HR-04": {"days": 5}})
    assert tighter.max_new == 2
    assert tighter.earnings is not None and tighter.earnings.days == 5


def test_hr03_blocks_the_eve_and_the_last_session_before_a_closed_day() -> None:
    cal = xnys()
    frame = read_macro_calendar(repo_macro_calendar(), cal)
    blocked = macro_blocked_sessions(frame, ("CPI", "FOMC", "PCE", "JACKSON_HOLE"), False, cal)
    # CPI of Wednesday 2024-03-12 (Tuesday): the eve, Monday 2024-03-11, is blocked
    assert "CPI 2024-03-12" in blocked[date(2024, 3, 11)]
    assert date(2024, 3, 12) not in blocked or "CPI 2024-03-12" not in blocked[date(2024, 3, 12)]
    # an event on a closed day blocks the last session before it (D55)
    closed = frame.filter(
        pl.col("date").map_elements(lambda d: not cal.is_session(d), return_dtype=pl.Boolean)
    )
    for day, eve in closed.select("date", "eve_session").iter_rows():
        assert eve < day and eve in blocked


def _earnings(rows: list[tuple[str, date, str, datetime | None, date, str, bool]]) -> pl.DataFrame:
    cal = xnys()
    out = []
    for iid, session, timing, accepted, filed, source, proxy in rows:
        reaction = cal.next_session(session) if timing == "after_close" else session
        out.append(
            {
                "instrument_id": iid,
                "cik": "1",
                "session": session,
                "reaction_session": reaction,
                "timing": timing,
                "accepted_at": accepted,
                "filing_date": filed,
                "form": "8-K",
                "accession": f"{iid}-{session}",
                "source": source,
                "proxy": proxy,
            }
        )
    return pl.DataFrame(
        out,
        schema={
            "instrument_id": pl.String,
            "cik": pl.String,
            "session": pl.Date,
            "reaction_session": pl.Date,
            "timing": pl.String,
            "accepted_at": pl.Datetime("us", "UTC"),
            "filing_date": pl.Date,
            "form": pl.String,
            "accession": pl.String,
            "source": pl.String,
            "proxy": pl.Boolean,
        },
    )


def ts(day: date, hour: int, minute: int = 0) -> datetime:
    # 2024-03: New York is UTC-5 until 03-10, UTC-4 after
    offset = 5 if day < date(2024, 3, 10) else 4
    return datetime(day.year, day.month, day.day, hour + offset, minute, tzinfo=UTC)


def test_hr04_blocks_an_announcement_within_three_days() -> None:
    thu = date(2024, 3, 7)
    frame = _earnings(
        [("A", thu, "after_close", ts(thu, 16, 5), thu, "8k_202", False)],
    )
    index = EarningsIndex(frame, RULE, xnys())
    mon = date(2024, 3, 4)
    # Monday 10:00: Thursday 16:05 is 3 days and 6 hours away
    assert not index.check("A", ts(mon, 10), mon).blocked
    tue = date(2024, 3, 5)
    check = index.check("A", ts(tue, 10), tue)
    assert check.blocked and not check.unknown
    # after the announcement, nothing blocks any more
    fri = date(2024, 3, 8)
    assert not index.check("A", ts(fri, 10), fri).blocked


def test_hr04_an_announcement_48_hours_ahead_blocks() -> None:
    wed = date(2024, 3, 13)
    frame = _earnings([("A", wed, "before_open", ts(wed, 7), wed, "8k_202", False)])
    mon = date(2024, 3, 11)
    assert EarningsIndex(frame, RULE, xnys()).check("A", ts(mon, 9, 40), mon).blocked


def test_hr04_a_6k_date_is_moved_one_session_earlier_and_taken_before_the_open() -> None:
    thu = date(2024, 3, 7)
    frame = _earnings([("A", thu, "after_close", ts(thu, 17), thu, "6k_exhibit", False)])
    index = EarningsIndex(frame, RULE, xnys())
    # reaction Friday 03-08 moved to Thursday 03-07, before the open: Thursday 10:00 is free
    assert not index.check("A", ts(thu, 10), thu).blocked
    wed = date(2024, 3, 6)
    assert index.check("A", ts(wed, 10), wed).blocked


def test_hr04_a_proxy_date_blocks_the_seven_days_before_its_filing() -> None:
    filed = date(2024, 3, 15)
    frame = _earnings([("A", filed, "before_open", None, filed, "10q_proxy", True)])
    index = EarningsIndex(frame, RULE, xnys())
    assert index.check("A", ts(date(2024, 3, 8), 10), date(2024, 3, 8)).blocked
    assert not index.check("A", ts(date(2024, 3, 7), 10), date(2024, 3, 7)).blocked


@pytest.mark.parametrize("blocks", [False, True])
def test_hr04_an_unknown_date_is_flagged_and_blocks_only_in_the_variant(blocks: bool) -> None:
    far = date(2023, 1, 10)
    frame = _earnings([("A", far, "after_close", ts(far, 16, 5), far, "8k_202", False)])
    rule = EarningsBlackout(3, blocks, 100, 7, 1)
    day = date(2024, 3, 4)
    check = EarningsIndex(frame, rule, xnys()).check("A", ts(day, 10), day)
    assert check.unknown and check.blocked is blocks
    other = EarningsIndex(frame, rule, xnys()).check("B", ts(day, 10) + timedelta(0), day)
    assert other.unknown
