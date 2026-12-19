"""Measures of the breakout laboratory on hand-made series, and their causality (D83)."""

from __future__ import annotations

import math
import random
from typing import Any

import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from fixtures.lab_series import leg_rows, noisy
from noam.features import library as lib
from noam.lab.measures import WINDOWS, daily_measures, with_daily_measures

DAILY = [m.column.name for m in daily_measures()]


def last(rows: pl.DataFrame) -> dict[str, float]:
    return with_daily_measures(rows).row(-1, named=True)


def flat(n: int, level: float = 100.0) -> list[float]:
    return [level] * n


def series(close: list[float], half: float = 2.0, **kwargs: Any) -> pl.DataFrame:
    """One stock whose sessions range `half` USD on each side of the close."""
    return frame(bars("A", close, high=[c + half for c in close], low=[c - half for c in close],
                      **kwargs))  # fmt: skip


def mean(rows: pl.DataFrame, name: str) -> float:
    return rows.select(pl.col(name).mean()).item()


def adr(rows: pl.DataFrame) -> float:
    return rows.select(lib.adr(20)).item(-1, 0)


def test_the_channel_of_a_straight_line_has_no_width() -> None:
    rows = series([100.0 + 0.5 * i for i in range(40)])
    got, close, unit = last(rows), 119.5, adr(rows)
    for n in WINDOWS:
        assert got[f"chan{n}_slope_adr"] == pytest.approx(100 * 0.5 / close / unit)
        assert got[f"chan{n}_width_adr"] == pytest.approx(0.0, abs=1e-6)


def test_the_channel_matches_least_squares() -> None:
    rng = random.Random(7)
    close = [100 + rng.uniform(-3, 3) for _ in range(40)]
    rows = series(close)
    got, unit = last(rows), adr(rows)
    for n in WINDOWS:
        y, x = [100 * c / close[-1] for c in close[-n:]], list(range(n))
        mx, my = sum(x) / n, sum(y) / n
        slope = sum((a - mx) * (b - my) for a, b in zip(x, y, strict=True)) / sum(
            (a - mx) ** 2 for a in x
        )
        residuals = [b - my - slope * (a - mx) for a, b in zip(x, y, strict=True)]
        width = math.sqrt(sum(r * r for r in residuals) / n)
        assert got[f"chan{n}_slope_adr"] == pytest.approx(slope / unit)
        assert got[f"chan{n}_width_adr"] == pytest.approx(width / unit)


@pytest.mark.parametrize("n", [3, 5, 10, 15, 20])
def test_the_last_leg_goes_from_the_pivot_low_to_the_pivot_high(n: int) -> None:
    rows = leg_rows()
    got, unit = last(rows), adr(rows)
    assert got[f"imp{n}_days"] == 10
    assert got[f"imp{n}_age"] == 6
    assert got[f"imp{n}_rise_adr"] == pytest.approx(100 * (122 / 88 - 1) / unit)
    assert got[f"imp{n}_top_dist_adr"] == pytest.approx(100 * (122 / 117 - 1) / unit)


def test_a_pivot_high_needs_two_sessions_to_be_known() -> None:
    rows = leg_rows()
    early = with_daily_measures(rows).get_column("imp5_age").to_list()
    assert early[35] is None  # one session after the high: not confirmed, no earlier leg
    assert early[36] == 2


def test_ranges_bodies_and_volumes_are_compared_to_the_leg() -> None:
    rows = leg_rows()
    got = last(rows)
    table = rows.with_columns(
        (100 * (pl.col("high") / pl.col("low") - 1)).alias("r"),
        (100 * (pl.col("close") / pl.col("open") - 1).abs()).alias("b"),
    )
    leg, recent = table.slice(25, 10), table.slice(36, 5)
    assert got["range5_to_imp"] == pytest.approx(mean(recent, "r") / mean(leg, "r"))
    assert got["body5_to_imp"] == pytest.approx(mean(recent, "b") / mean(leg, "b"))
    assert got["vol5_to_imp"] == pytest.approx(0.5)


def test_volume_slope_and_average() -> None:
    volume = [2e6] * 50 + [1e6 - 1e5 * i for i in range(5)]
    got = last(series(flat(55), volume=volume))
    assert got["vol5_slope"] == pytest.approx(-1e5 / 8e5)
    assert got["vol5_to_avg50"] == pytest.approx(8e5 / ((45 * 2e6 + 4e6) / 50))


def test_distances_are_in_adr() -> None:
    close = [*flat(54), 98.0]
    high = [*flat(50, 102), 104.0, 103.0, 102.5, 102.0, 99.0]
    rows = frame(bars("A", close, high=high, low=[c - 2 for c in close]))
    got, unit = last(rows), adr(rows)
    assert got["high3_dist_adr"] == pytest.approx(100 * (102.5 / 98 - 1) / unit)
    assert got["high5_dist_adr"] == pytest.approx(100 * (104 / 98 - 1) / unit)
    assert got["sma10_dist_adr"] == pytest.approx(100 * (98 / 99.8 - 1) / unit)


def test_narrow_ranges_and_inside_bar() -> None:
    close = flat(30)
    half = [2.0] * 22 + [3.0, 1.5, 2.5, 2.4, 2.3, 2.2, 2.1, 1.6]
    rows = frame(bars("A", close, high=[100 + h for h in half], low=[100 - h for h in half]))
    got = last(rows)
    assert got["nr4"] is True
    assert got["nr7"] is False  # the session of 1.5 six sessions before is narrower
    assert got["inside_bar"] is True


def test_the_52_week_high_needs_252_sessions() -> None:
    high = [102.0] * 3 + [150.0] + [102.0] * 251
    rows = frame(bars("A", flat(255), high=high, low=flat(255, 98.0)))
    got = with_daily_measures(rows).get_column("high252_dist_adr").to_list()
    assert got[250] is None
    assert got[251] == pytest.approx(50 / adr(rows.head(252)))
    assert got[254] == pytest.approx(50 / adr(rows))  # the high is the first of the 252


def test_the_slope_of_a_moving_average_is_in_adr_per_session() -> None:
    rows = series([100.0 + 0.5 * i for i in range(70)])
    got, unit = last(rows), adr(rows)
    for n in (20, 50):
        average = 100 + 0.5 * (69 - (n - 1) / 2)
        assert got[f"sma{n}_slope_adr"] == pytest.approx(
            100 * (average / (average - 2.5) - 1) / 5 / unit
        )


def test_the_close_position_is_a_mean_of_five_sessions() -> None:
    close = [*flat(30), 102.0, 98.0, 100.0, 101.0, 99.0]
    rows = frame(bars("A", close, high=flat(35, 102.0), low=flat(35, 98.0)))
    assert last(rows)["close_pos5"] == pytest.approx((1 + 0 + 0.5 + 0.75 + 0.25) / 5)
    empty = frame(bars("A", close, high=[*flat(34, 102.0), 99.0], low=[*flat(34, 98.0), 99.0]))
    assert last(empty)["close_pos5"] is None  # H = L: no position


def test_up_and_down_volumes_compare_means() -> None:
    # over the last 20 sessions: 5 up at 4M, 10 down at 1M, 5 unchanged that do not count
    open_ = [*flat(20), *flat(5, 99.0), *flat(10, 101.0), *flat(5)]
    volume = [9e6] * 20 + [4e6] * 5 + [1e6] * 10 + [8e6] * 5
    assert last(series(flat(40), open_=open_, volume=volume))["updown20_vol"] == pytest.approx(4)
    assert last(series(flat(40), open_=flat(40, 99.0)))["updown20_vol"] is None


def assert_same(a: dict[str, object], b: dict[str, object]) -> None:
    for name in DAILY:
        x, y = a[name], b[name]
        if isinstance(x, float) and isinstance(y, float):
            assert x == pytest.approx(y, rel=1e-9, abs=1e-9), name
        else:
            assert x == y, name


def test_no_measure_reads_a_row_after_d1() -> None:
    """Causality: dropping every row after D-1 leaves the measures of D-1 unchanged."""
    rows = noisy(300)
    whole = with_daily_measures(rows)
    for i in range(60, 300, 13):
        assert_same(
            with_daily_measures(rows.head(i + 1)).row(i, named=True), whole.row(i, named=True)
        )


def test_a_later_split_does_not_change_a_measure() -> None:
    whole = with_daily_measures(noisy(300, split_at=280))
    plain = with_daily_measures(noisy(300))
    for i in (80, 100, 279):
        assert_same(whole.row(i, named=True), plain.row(i, named=True))


def test_every_measure_gets_a_value_on_a_long_series() -> None:
    row = with_daily_measures(noisy(300)).row(-1, named=True)
    assert [n for n in DAILY if row[n] is None] == []


# --- measures of D86 -------------------------------------------------------------------------


def test_upper_wicks_in_adr_and_against_the_leg() -> None:
    rows = leg_rows()
    got, unit = last(rows), adr(rows)
    table = rows.with_columns(
        (100 * (pl.col("high") / pl.max_horizontal("open", "close") - 1)).alias("w")
    )
    leg = table.slice(25, 10)
    for n in (3, 5):
        recent = table.tail(n)
        assert got[f"wick{n}_adr"] == pytest.approx(mean(recent, "w") / unit)
        assert got[f"wick{n}_to_imp"] == pytest.approx(mean(recent, "w") / mean(leg, "w"))


def r2_by_hand(y: list[float]) -> float:
    n = len(y)
    mx, my = (n - 1) / 2, sum(y) / n
    sxy = sum((i - mx) * (v - my) for i, v in enumerate(y))
    sxx = sum((i - mx) ** 2 for i in range(n))
    syy = sum((v - my) ** 2 for v in y)
    return sxy * sxy / sxx / syy


def test_trend_quality_r2_and_efficiency() -> None:
    got = last(series([100.0 + 0.5 * i for i in range(60)]))
    assert got["r2_20"] == pytest.approx(1.0)
    assert got["r2_50"] == pytest.approx(1.0)
    assert got["er20"] == pytest.approx(1.0)
    rng = random.Random(11)
    close = [100 + rng.uniform(-3, 3) for _ in range(60)]
    got = last(series(close))
    for n in (20, 50):
        assert got[f"r2_{n}"] == pytest.approx(r2_by_hand(close[-n:]))
    moves = sum(abs(close[i] - close[i - 1]) for i in range(40, 60))
    assert got["er20"] == pytest.approx(abs(close[-1] - close[-21]) / moves)
    still = last(series(flat(60)))
    assert still["r2_20"] is None  # all equal: no line
    assert still["er20"] is None  # no move


def test_a_stair_counts_the_breakouts_of_small_consolidations() -> None:
    # 40 sessions of 4 %, then twice: three narrow sessions and a close above their bodies
    close = [*flat(40), *flat(3), 103.0, *flat(3, 103.0), 106.0, *flat(4, 106.0)]
    open_ = [*flat(40), *flat(3), 100.0, *flat(3, 103.0), 103.0, *flat(4, 106.0)]
    half = [2.0] * 40 + [1.0] * 3 + [0.0] + [1.0] * 3 + [0.0] + [3.0] * 4
    high = [max(o, c) + max(h, 1.0) for o, c, h in zip(open_, close, half, strict=True)]
    low = [min(o, c) - max(h, 1.0) for o, c, h in zip(open_, close, half, strict=True)]
    rows = frame(bars("A", close, high=high, low=low, open_=open_))
    stair = with_daily_measures(rows).get_column("stair30").to_list()
    assert stair[42] == 0
    assert stair[43] == 1
    assert stair[47] == 2
    assert stair[-1] == 2
    # the same breakouts after sessions wider than the ADR do not count
    half = [2.0] * 40 + [3.0] * 3 + [0.0] + [3.0] * 3 + [0.0] + [3.0] * 4
    high = [max(o, c) + max(h, 1.0) for o, c, h in zip(open_, close, half, strict=True)]
    low = [min(o, c) - max(h, 1.0) for o, c, h in zip(open_, close, half, strict=True)]
    assert last(frame(bars("A", close, high=high, low=low, open_=open_)))["stair30"] == 0


def test_the_volume_dry_up_is_the_smallest_of_five_sessions() -> None:
    volume = [2e6] * 50 + [9e5, 5e5, 7e5, 1.2e6, 8e5]
    got = last(series(flat(55), volume=volume))
    assert got["vol5_min_to_avg50"] == pytest.approx(5e5 / ((45 * 2e6 + 4.1e6) / 50))
