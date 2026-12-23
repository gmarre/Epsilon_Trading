"""SA known at 09:30 and at 09:35 (D91): values and causality inside the session."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
import pytest

from noam.lab.opening_market import OPEN_MINUTES, SCHEMA, direction, opening_row
from noam.strategy.blocks import regime as rb

DAY = date(2019, 3, 5)
PARAMS = {"gap_pct": 0.5, "top_n": 10, "note_min": 1.5, "note_aggressive": 2.5}
MEMBERS = pl.DataFrame(
    {
        "ticker": ["AAA", "BBB"],
        "instrument_id": ["a", "b"],
        "prev_close": [10.0, 20.0],
        "rvol_base": [1000.0, 1000.0],
    }
)
GAPS = {"SPY": 0.8, "QQQ": -0.2, "IWM": None}


def _bars(rows: list[tuple[str, int, float, float]]) -> pl.DataFrame:
    """ticker, minute, open, close (volume 100)."""
    return pl.DataFrame(
        rows,
        schema={"ticker": pl.String, "minute": pl.Int32, "open": pl.Float64, "close": pl.Float64},
        orient="row",
    ).with_columns(pl.lit(100.0).alias("volume"))


STATE = _bars(
    [
        ("SPY", 0, 280.0, 280.5),
        ("SPY", 4, 281.0, 282.8),
        ("SPY", 5, 283.0, 290.0),
        ("QQQ", 1, 170.0, 169.0),
        ("QQQ", 3, 169.0, 168.3),
        ("AAA", 2, 10.1, 10.2),  # up before 09:35
        ("BBB", 5, 21.0, 21.5),  # its first bar is the one of 09:35: not known yet
    ]
)


def _row(state: pl.DataFrame | None, daily: tuple[int | None, int | None] = (0, 3)) -> Any:
    return opening_row(DAY, state, MEMBERS, GAPS, daily, PARAMS, 0.5)


def test_the_open_and_the_first_five_minutes() -> None:
    row = _row(STATE)
    assert set(row) == set(SCHEMA)
    assert (row["spy_gap"], row["qqq_gap"], row["iwm_gap"]) == (0.8, -0.2, None)
    # 09:30: SPY gap component +1, shares neutral, Holdings neutral
    assert row["note_0930"] == pytest.approx(1 + 0.5 + 0.5 + 0.5)
    assert row["sa_0930"] == rb.sa_value(0, 3, 2.5, PARAMS)[0]  # pyright: ignore[reportOptionalSubscript]
    assert row["spy_dir5"] == pytest.approx(100 * (282.8 / 280.0 - 1))
    assert row["qqq_dir5"] == pytest.approx(100 * (168.3 / 170.0 - 1))
    assert (row["wl_up_0935"], row["top_up_0935"]) == (0.5, 0.5)
    assert row["note_0935"] == pytest.approx(1 + 0.5 + 0.5 + 0.5)
    assert row["sa_0935"] is not None


def test_nothing_after_0935_is_read() -> None:
    later = STATE.with_columns(
        pl.when(pl.col("minute") >= OPEN_MINUTES)
        .then(pl.col("close") * 0.5)
        .otherwise(pl.col("close"))
        .alias("close")
    )
    cut = STATE.filter(pl.col("minute") < OPEN_MINUTES)
    assert _row(STATE) == _row(later) == _row(cut)


def test_what_is_known_at_0930_needs_no_bar() -> None:
    full, none = _row(STATE), _row(None)
    at_0930 = ("spy_gap", "qqq_gap", "iwm_gap", "note_0930", "sa_0930")
    assert {k: full[k] for k in at_0930} == {k: none[k] for k in at_0930}
    assert none["spy_dir5"] is None and none["wl_up_0935"] is None and none["sa_0935"] is None


def test_an_unknown_daily_condition_makes_both_unknown() -> None:
    row = _row(STATE, daily=(None, 3))
    assert row["sa_0930"] is None and row["sa_0935"] is None
    assert row["note_0930"] is not None


def test_direction_without_bars() -> None:
    assert direction(STATE, "IWM") is None
    assert direction(STATE.filter(pl.col("minute") >= OPEN_MINUTES), "SPY") is None
