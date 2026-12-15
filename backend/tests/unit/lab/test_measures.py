"""Measures of the breakout laboratory on hand-made series, and their causality (D83)."""

from __future__ import annotations

import math
import random
from typing import Any

import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from noam.features import library as lib
from noam.lab.measures import WINDOWS, measure_columns, with_daily_measures

DAILY = [
    c.name for c in measure_columns() if c.name not in ("rs25", "ext50", "adr20", "mom_rating")
]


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


def leg_rows() -> pl.DataFrame:
    """20 flat sessions drifting down to a low of 88 (session 24), a rise of ten sessions to a
    high of 122 (session 34), then six calmer sessions."""
    close = [100 - 0.1 * i for i in range(20)] + [97, 95, 93, 92, 90]
    close += [93, 96, 99, 102, 105, 108, 111, 114, 117, 120]
    close += [118, 117, 117.5, 117, 116.5, 117]
    volume = [1e6] * 25 + [3e6] * 10 + [1.5e6] * 6
    half = [2.0] * 35 + [1.0] * 6
    return frame(
        bars(
            "A",
            close,
            high=[c + h for c, h in zip(close, half, strict=True)],
            low=[c - h for c, h in zip(close, half, strict=True)],
            open_=[c - h for c, h in zip(close, half, strict=True)],
            volume=volume,
        )
    )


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


def noisy(n: int, *, split_at: int | None = None) -> pl.DataFrame:
    """Random walk; with `split_at`, the adjustment factor doubles from this session on, as a
    reverse split after it would rescale the history."""
    rng = random.Random(3)
    close = [50.0]
    for _ in range(n - 1):
        close.append(close[-1] * math.exp(rng.gauss(0.002, 0.03)))
    open_ = [c * math.exp(rng.gauss(0, 0.01)) for c in close]
    high = [max(o, c) * (1 + abs(rng.gauss(0, 0.02))) for o, c in zip(open_, close, strict=True)]
    low = [min(o, c) * (1 - abs(rng.gauss(0, 0.02))) for o, c in zip(open_, close, strict=True)]
    volume = [rng.uniform(5e5, 5e6) for _ in range(n)]
    factor = [1.0] * n if split_at is None else [1.0 if i >= split_at else 0.25 for i in range(n)]
    return frame(
        bars(
            "A",
            [c * f for c, f in zip(close, factor, strict=True)],
            open_=[c * f for c, f in zip(open_, factor, strict=True)],
            high=[c * f for c, f in zip(high, factor, strict=True)],
            low=[c * f for c, f in zip(low, factor, strict=True)],
            volume=[v / f for v, f in zip(volume, factor, strict=True)],
            factor=factor,
        )
    )


def assert_same(a: dict[str, object], b: dict[str, object]) -> None:
    for name in DAILY:
        x, y = a[name], b[name]
        if isinstance(x, float) and isinstance(y, float):
            assert x == pytest.approx(y, rel=1e-9, abs=1e-9), name
        else:
            assert x == y, name


def test_no_measure_reads_a_row_after_d1() -> None:
    """Causality: dropping every row after D-1 leaves the measures of D-1 unchanged."""
    rows = noisy(160)
    whole = with_daily_measures(rows)
    for i in range(60, 160, 7):
        assert_same(
            with_daily_measures(rows.head(i + 1)).row(i, named=True), whole.row(i, named=True)
        )


def test_a_later_split_does_not_change_a_measure() -> None:
    whole = with_daily_measures(noisy(160, split_at=130))
    plain = with_daily_measures(noisy(160))
    for i in (80, 100, 129):
        assert_same(whole.row(i, named=True), plain.row(i, named=True))


def test_every_measure_gets_a_value_on_a_long_series() -> None:
    row = with_daily_measures(noisy(160)).row(-1, named=True)
    assert [n for n in DAILY if row[n] is None] == []
