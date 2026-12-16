"""Announcements around D-1 and volume of the opening minutes (D83, ADR 0032)."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from noam.core.calendar import xnys
from noam.data.base.minute import minute_partition
from noam.lab.earnings import earnings_frame
from noam.lab.opening import opening_volume
from noam.lab.trades import at_market

A = "A"


def announcements(*rows: tuple[date, date, str]) -> pl.DataFrame:
    """(filing date, reaction session, source)"""
    return pl.DataFrame(
        [
            {
                "instrument_id": A,
                "filing_date": filed,
                "reaction_session": reaction,
                "source": source,
                "proxy": source == "10q_proxy",
            }
            for filed, reaction, source in rows
        ]
    )


def around(d1: date, events: pl.DataFrame) -> tuple[Any, ...]:
    keys = pl.DataFrame({"session": [xnys().next_session(d1)], "d1": [d1], "instrument_id": [A]})
    return earnings_frame(keys, events, xnys()).row(0)[2:]


def test_an_announcement_after_the_close_of_d1_is_the_next_one() -> None:
    # Tuesday 2024-05-07 after the close: the prices react on Wednesday
    events = announcements((date(2024, 5, 7), date(2024, 5, 8), "8k_202"))
    assert around(date(2024, 5, 6), events) == (None, None, 2, "8k_202")
    assert around(date(2024, 5, 7), events) == (None, None, 1, "8k_202")
    assert around(date(2024, 5, 8), events) == (0, "8k_202", None, None)
    assert around(date(2024, 5, 13), events) == (3, "8k_202", None, None)


def test_an_approximate_date_counts_once_no_8k_can_replace_it() -> None:
    """A 10-Q is an announcement only if no 8-K 2.02 follows within five days: before that,
    D-1 cannot know it (it is kept in the file after the fact)."""
    events = announcements(
        (date(2024, 2, 7), date(2024, 2, 8), "8k_202"),
        (date(2024, 5, 7), date(2024, 5, 8), "10q_proxy"),
    )
    early = around(date(2024, 5, 10), events)
    assert early[1] == "8k_202" and early[2:] == (None, None)
    assert around(date(2024, 5, 13), events) == (3, "10q_proxy", None, None)


def test_an_instrument_without_announcement_is_unknown() -> None:
    events = announcements((date(2024, 5, 7), date(2024, 5, 8), "8k_202"))
    other = events.with_columns(pl.lit("B").alias("instrument_id"))
    assert around(date(2024, 5, 8), other) == (None, None, None, None)


def write_slot(root: Path, day: date, volume: float, *, first: int = 0) -> None:
    """Ten bars from the minute `first`; those after 09:35 hold another volume."""
    start = xnys().session_open(day)
    out = minute_partition(root, day)
    out.parent.mkdir(parents=True, exist_ok=True)
    minutes = range(first, first + 10)
    pl.DataFrame(
        {
            "ticker": ["OLD" if day < date(2024, 5, 20) else "NEW"] * 10,
            "ts": [start + timedelta(minutes=m) for m in minutes],
            "volume": [volume if m < 5 else 999.0 for m in minutes],
            "is_close_bar": [False] * 10,
        }
    ).with_columns(pl.col("ticker").cast(pl.Categorical)).write_parquet(out)


def slot_ratio(root: Path, days: list[date], factor: list[float]) -> float | None:
    """Ratio of the last session; the ticker changes on 2024-05-20."""
    daily = pl.DataFrame(
        {
            "session": days,
            "instrument_id": [A] * len(days),
            "ticker": ["OLD" if d < date(2024, 5, 20) else "NEW" for d in days],
            "adj_factor": factor,
        }
    )
    cands = daily.tail(1).select("session", "instrument_id")
    return opening_volume(root, xnys(), daily, cands, lambda _: None).item(0, "or_vol_to_avg20")


def test_the_opening_volume_follows_the_ticker_and_the_splits(tmp_path: Path) -> None:
    days = xnys().sessions_in_range(date(2024, 5, 1), date(2024, 5, 31))[:21]
    # split 2 for 1 at the last session: twice as many shares for the same activity
    for d in days:
        write_slot(tmp_path, d, 100.0 if d < days[-1] else 600.0)
    factor = [0.5] * 20 + [1.0]
    assert slot_ratio(tmp_path, days, factor) == pytest.approx(3.0)
    # a later split rescales the whole history: nothing changes
    assert slot_ratio(tmp_path, days, [f / 4 for f in factor]) == pytest.approx(3.0)
    # no trade in the slot one day: zero, the mean falls to 95 % of it
    write_slot(tmp_path, days[3], 100.0, first=30)
    assert slot_ratio(tmp_path, days, factor) == pytest.approx(3.0 / 0.95)
    # no bar at all that day, or fewer than twenty sessions before: unknown
    minute_partition(tmp_path, days[3]).unlink()
    assert slot_ratio(tmp_path, days, factor) is None
    assert slot_ratio(tmp_path, days[4:], factor[4:]) is None


def test_the_market_order_drops_the_limit_only() -> None:
    signals = pl.DataFrame(
        {
            "free_limit": [10.1, 10.1, 10.1, None],
            "free_fill": [10.05, None, None, None],
            "free_outcome": ["filled", "not_filled", "not_filled", "no_order"],
            "next_open": [10.05, 10.4, None, 9.9],
        }
    )
    got = at_market(signals)
    assert got["free_fill"].to_list() == [10.05, 10.4, None, None]
    assert got["free_outcome"].to_list() == ["filled", "filled", "not_filled", "no_order"]
