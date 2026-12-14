"""Bad-tick filter, incidents and corrections applied at read time (D63)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path

import polars as pl
import pytest

from noam.data.base.daily_raw import fix_range
from noam.data.base.minute import minute_partition
from noam.data.base.quality import (
    BadTickConfig,
    Incident,
    apply_corrections,
    detect_bad_ticks,
    incident_bars,
    load_incidents,
    load_quality,
    read_clean_minute,
    version_of,
)

SESSION = date(2024, 6, 10)
OPEN = datetime(2024, 6, 10, 13, 30, tzinfo=UTC)  # 09:30 New York (EDT)
CFG = BadTickConfig(
    threshold=0.05,
    neighbour_bars=5,
    confirm_share=0.5,
    exempt_open_bar=True,
    exempt_after_gap_minutes=5,
)


def _bars(
    ticker: str = "T",
    n: int = 30,
    start: int = 0,
    price: float = 100.0,
    overrides: dict[int, tuple[float, float, float, float]] | None = None,
    skip: tuple[int, ...] = (),
) -> pl.DataFrame:
    """n one-minute bars from minute `start` after the open, flat at `price` (+-0.1)."""
    rows: list[dict[str, object]] = []
    for i in range(start, start + n):
        if i in skip:
            continue
        o, h, lo, c = (overrides or {}).get(i, (price, price + 0.1, price - 0.1, price))
        rows.append(
            {
                "ticker": ticker,
                "ts": OPEN + timedelta(minutes=i),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
            }
        )
    return pl.DataFrame(rows).with_columns(pl.col("ts").dt.cast_time_unit("ns"))


def _fields(found: pl.DataFrame) -> list[tuple[int, str]]:
    return [
        (int((ts - OPEN).total_seconds() // 60), field)
        for ts, field in found.select("ts", "field").iter_rows()
    ]


def test_an_isolated_wick_is_brought_back_to_the_body() -> None:
    bars = _bars(overrides={15: (100.0, 108.0, 99.9, 100.1)})
    found = detect_bad_ticks(bars, CFG, OPEN)
    assert _fields(found) == [(15, "high")]
    assert found.row(0, named=True)["corrected"] == 100.1
    assert found.row(0, named=True)["raw"] == 108.0


def test_the_low_side_is_symmetric() -> None:
    bars = _bars(overrides={15: (100.0, 100.1, 90.0, 99.9)})
    found = detect_bad_ticks(bars, CFG, OPEN)
    assert _fields(found) == [(15, "low")]
    assert found.row(0, named=True)["corrected"] == 99.9


def test_a_wick_below_the_threshold_is_kept() -> None:
    bars = _bars(overrides={15: (100.0, 104.9, 99.9, 100.0)})
    assert detect_bad_ticks(bars, CFG, OPEN).is_empty()


def test_a_move_carried_by_the_next_bodies_is_kept() -> None:
    # a real breakout: the bodies after the spike trade at the same level
    over = dict.fromkeys(range(16, 30), (110.0, 110.2, 109.8, 110.0))
    over[15] = (100.0, 110.5, 99.9, 109.0)
    assert detect_bad_ticks(_bars(overrides=over), CFG, OPEN).is_empty()


def test_a_wick_matched_by_a_neighbour_wick_is_kept() -> None:
    over = {15: (100.0, 108.0, 99.9, 100.1), 17: (100.0, 107.5, 99.9, 100.0)}
    assert detect_bad_ticks(_bars(overrides=over), CFG, OPEN).is_empty()


def test_a_repeated_print_at_the_same_price_is_still_filtered() -> None:
    # AMC 2021-01-28: several bars share the very same aberrant high
    over: dict[int, tuple[float, float, float, float]] = dict.fromkeys(
        (15, 16, 18), (100.0, 115.29, 99.9, 100.0)
    )
    found = detect_bad_ticks(_bars(overrides=over), CFG, OPEN)
    assert _fields(found) == [(15, "high"), (16, "high"), (18, "high")]


def test_the_opening_bar_is_exempt() -> None:
    bars = _bars(overrides={0: (100.0, 108.0, 99.9, 100.1)})
    assert detect_bad_ticks(bars, CFG, OPEN).is_empty()
    no_exemption = CFG.model_copy(update={"exempt_open_bar": False})
    assert _fields(detect_bad_ticks(bars, no_exemption, OPEN)) == [(0, "high")]


def test_the_reopening_after_a_halt_is_exempt() -> None:
    # bars 11 to 14 missing: the bar at minute 15 starts 5 minutes after the previous one
    bars = _bars(overrides={15: (100.0, 108.0, 99.9, 100.1)}, skip=(11, 12, 13, 14))
    assert detect_bad_ticks(bars, CFG, OPEN).is_empty()
    # a gap of 4 minutes is not a halt
    bars = _bars(overrides={15: (100.0, 108.0, 99.9, 100.1)}, skip=(12, 13, 14))
    assert _fields(detect_bad_ticks(bars, CFG, OPEN)) == [(15, "high")]


def test_a_late_first_bar_counts_as_a_reopening() -> None:
    bars = _bars(start=20, overrides={20: (100.0, 108.0, 99.9, 100.1)})
    assert detect_bad_ticks(bars, CFG, OPEN).is_empty()


def test_the_close_bar_is_filtered() -> None:
    # ROST 2025-03-10: the 16:00 bar printed a low far below the session
    bars = _bars(n=391, overrides={390: (130.0, 130.1, 72.15, 130.0)}, price=130.0)
    assert _fields(detect_bad_ticks(bars, CFG, OPEN)) == [(390, "low")]


def test_tickers_do_not_see_each_other() -> None:
    bars = pl.concat(
        [
            _bars("A", overrides={15: (100.0, 108.0, 99.9, 100.1)}),
            _bars("B", price=108.0),
        ]
    )
    found = detect_bad_ticks(bars, CFG, OPEN)
    assert found["ticker"].to_list() == ["A"]


def test_incident_bars_are_ignored_inside_the_window_only() -> None:
    bars = pl.concat([_bars("NYSE1", n=60), _bars("NASD1", n=60)])
    inc = Incident(
        id="x",
        date=SESSION,
        exchange="XNYS",
        start=dtime(9, 30),
        end=dtime(10, 0),
        action="ignore_bars",
    )
    found = incident_bars(bars, SESSION, [inc], {"XNYS": {"NYSE1"}})
    assert found["ticker"].unique().to_list() == ["NYSE1"]
    assert found.height == 30  # 09:30 to 09:59
    assert set(found["rule"].to_list()) == {"incident:x"}
    assert incident_bars(bars, date(2024, 6, 11), [inc], {"XNYS": {"NYSE1"}}).is_empty()


def test_apply_corrections_replaces_extremes_and_drops_ignored_bars() -> None:
    bars = _bars(n=5, overrides={2: (100.0, 108.0, 90.0, 100.1)})
    ts = OPEN + timedelta(minutes=2)
    corrections = pl.DataFrame(
        {
            "ticker": ["T", "T", "T"],
            "ts": [ts, ts, OPEN + timedelta(minutes=4)],
            "field": ["high", "low", "bar"],
            "corrected": [100.1, 100.0, None],
        }
    ).with_columns(pl.col("ts").dt.cast_time_unit("ns"))
    out = apply_corrections(bars, corrections)
    assert out.height == 4
    row = out.filter(pl.col("ts") == ts).row(0, named=True)
    assert (row["high"], row["low"], row["corrected"]) == (100.1, 100.0, True)
    assert out["corrected"].sum() == 1


def test_read_clean_minute_of_some_tickers(tmp_path: Path) -> None:
    bars = pl.concat([_bars("A", n=3), _bars("B", n=3), _bars("C", n=3)])
    path = minute_partition(tmp_path, SESSION)
    path.parent.mkdir(parents=True)
    bars.with_columns(pl.col("ticker").cast(pl.Categorical)).write_parquet(path)
    ts = OPEN + timedelta(minutes=1)
    corrections = pl.DataFrame(
        {
            "session": [SESSION, SESSION],
            "ticker": ["A", "C"],
            "ts": [ts, ts],
            "field": ["high", "high"],
            "corrected": [100.05, 100.05],
        }
    ).with_columns(pl.col("ts").dt.cast_time_unit("ns"))
    out = read_clean_minute(tmp_path, SESSION, corrections, tickers=["C", "B", "C"])
    assert sorted(set(out.get_column("ticker").to_list())) == ["B", "C"]
    assert out.filter(pl.col("corrected")).select("ticker", "high").rows() == [("C", 100.05)]
    everything = read_clean_minute(tmp_path, SESSION, corrections)
    assert everything.height == 9 and everything.get_column("corrected").sum() == 2


def test_daily_range_is_fixed_beyond_the_tolerance_only() -> None:
    day = pl.DataFrame(
        {
            "ticker": ["NVDA", "OK", "LOW", "NOMIN"],
            "open": [120.37, 10.0, 10.0, 10.0],
            "high": [195.95, 10.1, 10.2, 12.0],
            "low": [117.01, 9.9, 5.0, 9.0],
            "close": [121.79, 10.05, 10.1, 10.0],
            "high_rth": [123.10, 10.05, 10.2, None],
            "low_rth": [117.01, 9.9, 9.95, None],
        }
    )
    out = {r["ticker"]: r for r in fix_range(day, 0.01).iter_rows(named=True)}
    assert (out["NVDA"]["high"], out["NVDA"]["high_fixed"]) == (123.10, True)
    assert out["NVDA"]["low_fixed"] is False
    assert (out["OK"]["high"], out["OK"]["high_fixed"]) == (10.1, False)  # +0.5 % < 1 %
    assert (out["LOW"]["low"], out["LOW"]["low_fixed"]) == (9.95, True)
    assert (out["NOMIN"]["high"], out["NOMIN"]["high_fixed"]) == (12.0, False)


def test_a_fixed_high_never_goes_below_open_or_close() -> None:
    day = pl.DataFrame(
        {
            "ticker": ["X"],
            "open": [10.0],
            "high": [15.0],
            "low": [9.0],
            "close": [11.0],
            "high_rth": [10.5],
            "low_rth": [9.0],
        }
    )
    assert fix_range(day, 0.01).row(0, named=True)["high"] == 11.0


def test_repository_config_loads_and_has_a_stable_version() -> None:
    quality, incidents = load_quality(), load_incidents()
    assert quality.minute_bad_ticks.threshold == pytest.approx(0.05)
    assert quality.daily_range.tolerance == pytest.approx(0.01)
    assert any(i.id == "nyse-2024-06-03" for i in incidents.incidents)
    assert version_of(quality, incidents) == version_of(quality, incidents)
    other = quality.model_copy(
        update={"daily_range": quality.daily_range.model_copy(update={"tolerance": 0.02})}
    )
    assert version_of(other, incidents) != version_of(quality, incidents)
