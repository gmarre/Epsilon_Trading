"""Resistance line on the bodies (D84, ADR 0033): method on hand-made series, causality."""

from __future__ import annotations

from typing import Any

import numpy as np
import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from fixtures.lab_series import leg_rows, noisy
from noam.features import library as lib
from noam.lab.lines import body_line, line_frame, lines_at_d1
from noam.lab.measures import with_daily_measures


def test_bodies_on_a_line_give_this_line_one_session_further() -> None:
    line = body_line(np.array([110.0, 108.0, 106.0, 104.0]), 104.0, 5.0)
    assert line is not None
    assert (line.start, line.end, line.value) == pytest.approx((110.0, 104.0, 102.0))
    assert line.slope_adr == pytest.approx(100 * -2.0 / 104 / 5)
    assert line.touches == 4


def test_the_line_is_moved_up_until_no_body_is_above_it() -> None:
    bodies = np.array([100.0, 98.0, 101.0, 97.0, 99.0])
    line = body_line(bodies, 99.0, 4.0)
    assert line is not None
    # least squares: slope -0.3, residuals 0.4, -1.3, 2, -1.7, 0.6: up by 2
    assert (line.start, line.end) == pytest.approx((101.6, 100.4))
    assert line.value == pytest.approx(100.1)
    drawn = np.linspace(line.start, line.end, 5)
    assert (drawn - bodies >= -1e-9).all()
    assert line.touches == 1  # the next body is 1.4 USD under the line, more than 0.1 ADR


def test_a_touch_is_within_a_tenth_of_an_adr() -> None:
    # flat bodies but one, `gap` USD lower; 0.1 ADR = 0.5 USD
    def touches(gap: float) -> int:
        line = body_line(np.array([100.0, 100.0 - gap, 100.0 - gap, 100.0]), 100.0, 5.0)
        assert line is not None
        return line.touches

    assert touches(0.49) == 4
    assert touches(0.51) == 2


def test_a_missing_value_gives_no_line() -> None:
    assert body_line(np.array([100.0, np.nan, 99.0]), 99.0, 4.0) is None
    assert body_line(np.array([100.0, 99.0]), 99.0, 0.0) is None


def test_the_line_starts_at_the_top_of_the_impulse() -> None:
    rows = leg_rows()  # top at the session 34, six calmer sessions after it
    lines = {x["scale"]: x for x in lines_at_d1(rows, 1.0)}
    days = rows.get_column("session").to_list()
    for n in (5, 10):
        assert (lines[n]["start"]["date"], lines[n]["end"]["date"]) == (days[34], days[40])
        # the body of the top session closes at 120: the line is on it or above it
        assert lines[n]["start"]["price"] >= 120 - 1e-9


def test_no_known_impulse_no_line() -> None:
    flat = frame(bars("A", [100.0] * 30, high=[101.0] * 30, low=[99.0] * 30))
    assert lines_at_d1(flat, 1.0) == []


def _frame_at(rows: pl.DataFrame, i: int) -> dict[str, Any]:
    """`line_frame` for D-1 = row i."""
    days = rows.get_column("session").to_list()
    measured = with_daily_measures(rows).with_columns(lib.adr(20).alias("adr20"))
    keys = measured.slice(i, 1).select(
        pl.lit(days[i + 1]).alias("session"),
        pl.col("session").alias("d1"),
        "instrument_id",
        "adr20",
        "imp5_age",
        "imp10_age",
    )
    return line_frame(rows, keys).row(0, named=True)


def test_the_table_and_the_route_give_the_same_line_without_the_future() -> None:
    rows = noisy(200, split_at=150)
    factors = rows.get_column("adj_factor").to_list()
    seen = 0
    for i in range(60, 198, 6):
        table = _frame_at(rows, i)
        route = {x["key"]: x for x in lines_at_d1(rows.head(i + 1), factors[i + 1])}
        for n in (5, 10):
            line = route.get(f"pivot_line{n}")
            if line is None:
                assert table[f"pivot_line{n}"] is None
                continue
            assert table[f"pivot_line{n}"] == pytest.approx(line["value"])
            assert table[f"line{n}_touches"] == line["touches"]
            seen += 1
        # the rows after D, and the prices of D itself, change nothing
        cut = rows.head(i + 2).with_columns(
            pl.when(pl.int_range(pl.len()) == i + 1).then(1.0).otherwise(pl.col(c)).alias(c)
            for c in ("open", "close")
        )
        assert _frame_at(cut, i) == pytest.approx(table)
    assert seen > 20


def test_a_later_split_does_not_change_the_line() -> None:
    split, plain = noisy(200, split_at=150), noisy(200)
    for i in (80, 110, 140):
        a, b = _frame_at(split, i), _frame_at(plain, i)
        for name in ("pivot_line5", "line5_slope_adr", "line5_touches"):
            assert a[name] == (None if b[name] is None else pytest.approx(b[name])), name
