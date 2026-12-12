from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from fixtures.minute_factory import window_aggregate, write_raw_day, write_raw_minute
from noam.data.base.daily_compare import (
    aggregate_stats,
    build_comparison,
    close_bar_share,
    dvol20,
    examples,
    extended_stats,
    render_report,
    wide,
    xnys_sessions,
)
from noam.data.base.minute import convert_session

SESSION = date(2024, 3, 8)
PREVIOUS = xnys_sessions(date(2024, 1, 1), date(2024, 3, 7))[-20:]


def _setup(root: Path, *, history: int = 20) -> None:
    write_raw_minute(root, SESSION, tickers=("AAPL", "ZZZ"))
    assert convert_session(root, SESSION).status == "converted"
    full = window_aggregate(SESSION, "AAPL", "04:00", "19:59")
    rth_close = window_aggregate(SESSION, "ZZZ", "09:30", "16:00")
    write_raw_day(root, SESSION, [("AAPL", *full), ("ZZZ", *rth_close)])
    for s in PREVIOUS[-history:]:
        write_raw_day(
            root, s, [("AAPL", 1, 1, 1, 100.0, 300_000.0), ("ZZZ", 1, 1, 1, 10.0, 1_000.0)]
        )


def test_dvol20_uses_only_previous_sessions(tmp_path: Path) -> None:
    _setup(tmp_path)
    write_raw_day(tmp_path, SESSION, [("AAPL", 1, 1, 1, 1e6, 1e6)])  # must not count
    dv = {r["ticker"]: r["dvol20"] for r in dvol20(tmp_path, [SESSION]).iter_rows(named=True)}
    assert dv == {"AAPL": pytest.approx(30e6), "ZZZ": pytest.approx(10_000.0)}


def test_dvol20_missing_sessions_count_as_zero(tmp_path: Path) -> None:
    _setup(tmp_path, history=10)
    dv = {r["ticker"]: r["dvol20"] for r in dvol20(tmp_path, [SESSION]).iter_rows(named=True)}
    assert dv["AAPL"] == pytest.approx(15e6)


def _row(df: pl.DataFrame, ticker: str, aggregate: str) -> dict[str, object]:
    return df.filter(pl.col("ticker") == ticker, pl.col("aggregate") == aggregate).row(
        0, named=True
    )


def test_aggregates_match_their_windows(tmp_path: Path) -> None:
    _setup(tmp_path)
    df = build_comparison(tmp_path, [SESSION])
    assert df.height == 6
    a3 = _row(df, "AAPL", "full_day")
    assert a3["n_bars"] == 960
    assert (a3["open"], a3["high"], a3["low"], a3["close"], a3["volume"]) == pytest.approx(
        (a3["day_open"], a3["day_high"], a3["day_low"], a3["day_close"], a3["day_volume"])
    )
    a2 = _row(df, "ZZZ", "rth_close")
    assert a2["n_bars"] == 391
    assert a2["close"] == pytest.approx(a2["day_close"])
    assert a2["volume"] == pytest.approx(a2["day_volume"])
    a1 = _row(df, "ZZZ", "rth")
    assert a1["n_bars"] == 390
    expected = window_aggregate(SESSION, "ZZZ", "09:30", "15:59")
    assert (a1["open"], a1["high"], a1["low"], a1["close"], a1["volume"]) == pytest.approx(expected)
    assert a2["close_bar_volume"] == pytest.approx(a2["volume"] - a1["volume"])  # type: ignore[operator]
    assert _row(df, "AAPL", "rth")["liquid"] is True
    assert _row(df, "ZZZ", "rth")["liquid"] is False


def test_stats_and_report(tmp_path: Path) -> None:
    _setup(tmp_path)
    df = build_comparison(tmp_path, [SESSION])
    liquid = df.filter(pl.col("liquid"))  # AAPL only: day_aggs == full day
    full = aggregate_stats(liquid, "full_day")
    assert (full.n, full.same_open, full.same_close, full.volume_within_01pct) == (1, 1.0, 1.0, 1.0)
    rth = aggregate_stats(liquid, "rth_close")
    assert rth.same_close == 0.0
    assert rth.day_high_above == 1.0 and rth.day_low_below == 1.0
    assert rth.volume_ratio_median > 1.0
    zzz = aggregate_stats(df.filter(~pl.col("liquid")), "rth_close")
    assert (zzz.same_close, zzz.close_diff_median) == (1.0, pytest.approx(0.0))
    median, _ = close_bar_share(df)
    assert 0.0 < median < 0.01
    text = render_report(df, {"2024-03": [SESSION]})
    assert "A3 journée 04:00-20:00" in text and "AAPL 2024-03-08" in text


def test_extended_stats_tell_session_from_full_day(tmp_path: Path) -> None:
    _setup(tmp_path)
    w = wide(build_comparison(tmp_path, [SESSION]))
    assert w.height == 2
    aapl = extended_stats(w.filter(pl.col("ticker") == "AAPL"))  # day_aggs == full day
    assert (aapl.high_cases, aapl.high_is_full_day, aapl.high_is_session) == (1, 1.0, 0.0)
    assert (aapl.low_cases, aapl.low_is_full_day) == (1, 1.0)
    assert aapl.volume_ge_full_day == 1.0
    zzz = extended_stats(w.filter(pl.col("ticker") == "ZZZ"))  # day_aggs == session + 16:00
    assert (zzz.high_is_session, zzz.low_is_session, zzz.volume_ge_full_day) == (1.0, 1.0, 0.0)
    assert (zzz.close_bar_present, zzz.close_in_bar_range, zzz.close_is_bar_open) == (1.0, 1.0, 0.0)
    assert zzz.close_bar_share_median == pytest.approx(
        (100 + 720 + 0.25) / window_aggregate(SESSION, "ZZZ", "09:30", "16:00")[4]
    )
    ex = examples(w)
    assert ex["ticker"].to_list() == ["AAPL"]
