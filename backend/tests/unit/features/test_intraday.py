"""Causal intraday state of a session (P1-09)."""

from __future__ import annotations

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fixtures.session_factory import OPEN, Bar, minute_frame, state_of
from noam.features.intraday import five_minute_bars, opening_range, session_state

BARS: list[Bar] = [
    (0, 10.0, 10.5, 9.5, 10.2, 100.0),
    (1, 10.2, 10.4, 10.0, 10.1, 200.0),
    (3, 10.1, 10.3, 9.8, 10.3, 300.0),  # no bar at minute 2
    (4, 9.7, 10.6, 9.7, 10.6, 100.0),
]


def _row(state: pl.DataFrame, minute: int) -> dict[str, object]:
    return state.filter(pl.col("minute") == minute).row(0, named=True)


def test_state_uses_only_earlier_bars_and_the_current_open() -> None:
    state = state_of({"A": BARS}, {"A": 9.9})
    first = _row(state, 0)
    assert first["cum_volume"] == 0
    assert first["vwap"] is None
    assert first["lod"] == first["hod"] == 10.0  # only the open of the bar is known
    assert first["prev_close"] == 9.9  # official open
    assert first["next_open"] == 10.2
    at3 = _row(state, 3)
    tp0, tp1 = (10.5 + 9.5 + 10.2) / 3, (10.4 + 10.0 + 10.1) / 3
    assert at3["cum_volume"] == 300
    assert at3["vwap"] == pytest.approx((tp0 * 100 + tp1 * 200) / 300)
    assert at3["lod"] == 9.5 and at3["hod"] == 10.5
    assert at3["prev_close"] == 10.1
    assert _row(state, 1)["next_open"] is None  # minute 2 has no bar: no fill proxy
    at4 = _row(state, 4)
    assert at4["lod"] == 9.5 and at4["next_open"] is None


def test_open_of_the_bar_lowers_the_low_of_the_day() -> None:
    bars: list[Bar] = [(0, 10.0, 10.1, 9.9, 10.0, 1.0), (1, 9.5, 10.0, 9.4, 9.8, 1.0)]
    assert _row(state_of({"A": bars}), 1)["lod"] == 9.5


def test_closing_auction_bar_is_dropped() -> None:
    bars = [*BARS, (390, 10.6, 10.6, 10.6, 10.6, 5000.0)]
    state = session_state(minute_frame({"A": bars}, close_bar=390), OPEN)
    assert state.get_column("minute").max() == 4


def test_flags_of_the_low_and_high_of_the_day() -> None:
    # the 09:30 bar is exempt from the bad-tick filter (D63): the LOD it sets is flagged
    state = state_of({"A": BARS})
    assert _row(state, 3)["lod_flagged"] and _row(state, 3)["hod_flagged"]
    # once a regular bar reaches the same low, the LOD no longer depends on the flagged one
    bars = [*BARS[:2], (2, 10.1, 10.2, 9.5, 10.0, 1.0), (3, 10.0, 10.1, 9.9, 10.0, 1.0)]
    assert not _row(state_of({"A": bars}), 3)["lod_flagged"]
    # a corrected bar is flagged too, so is the reopening after a halt of 5 minutes or more
    state = state_of({"A": BARS}, corrected={"A": [1]})
    assert _row(state, 1)["flagged"] and not _row(state, 3)["flagged"]
    halted = [(0, 10.0, 10.0, 10.0, 10.0, 1.0), (7, 10.0, 10.0, 10.0, 10.0, 1.0)]
    assert _row(state_of({"A": halted}), 7)["flagged"]


def test_opening_range() -> None:
    state = state_of({"A": BARS, "B": [(6, 5.0, 5.0, 5.0, 5.0, 1.0)]})
    orr = opening_range(state, 2)
    assert orr.get_column("ticker").to_list() == ["A"]  # B has no bar in the range
    row = orr.row(0, named=True)
    assert (row["or_high"], row["or_low"]) == (10.5, 9.5)
    assert row["or_high_flagged"] and row["or_low_flagged"]  # set by the 09:30 bar
    row = opening_range(state, 5).row(0, named=True)
    assert row["or_high"] == 10.6 and not row["or_high_flagged"]


def test_five_minute_bars() -> None:
    five = five_minute_bars(state_of({"A": [*BARS, (5, 10.6, 11.0, 10.5, 10.9, 50.0)]}))
    assert five.select("minute", "open", "high", "low", "close", "volume").rows() == [
        (0, 10.0, 10.6, 9.5, 10.6, 700.0),
        (5, 10.6, 11.0, 10.5, 10.9, 50.0),
    ]


prices = st.floats(min_value=5, max_value=6, allow_nan=False)


@settings(max_examples=40, deadline=None)
@given(
    st.lists(st.tuples(prices, prices, prices, st.integers(1, 1000)), min_size=2, max_size=30),
    st.integers(1, 29),
)
def test_truncating_later_bars_changes_nothing_before(
    raw: list[tuple[float, float, float, int]], cut: int
) -> None:
    bars: list[Bar] = []
    for m, (a, b, c, v) in enumerate(raw):
        lo, hi = min(a, b, c), max(a, b, c)
        bars.append((m, a, hi, lo, c, float(v)))
    full = state_of({"A": bars}, {"A": 5.5}).filter(pl.col("minute") < cut)
    part = state_of({"A": [b for b in bars if b[0] < cut]}, {"A": 5.5})
    # the fill proxy of the last kept bar reads the next one: it is not a decision input
    drop = ["next_open", "next_volume"]
    assert full.drop(drop).equals(part.drop(drop))
    assert full.head(max(cut - 1, 0)).equals(part.head(max(cut - 1, 0)))
