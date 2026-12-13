from __future__ import annotations

import gzip
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq
import pytest

from fixtures.minute_factory import (
    HEADER,
    minute_rows,
    window_aggregate,
    write_raw_day,
    write_raw_minute,
)
from noam.data.base.daily_compare import raw_day_path
from noam.data.base.daily_raw import (
    build_year,
    daily_partition,
    from_minute,
    session_daily,
)
from noam.data.base.minute import convert_session, raw_minute_path, read_minute_bars
from noam.data.base.report import render_base_report
from noam.data.base.schemas import DAILY_RAW_SCHEMA

D1, D2 = date(2024, 1, 2), date(2024, 1, 3)  # first two sessions of 2024
OVERNIGHT = date(2026, 12, 7)  # first session rebuilt from minute (D44)
DAY_ROW = (12.0, 13.0, 11.0, 12.5, 1_000_000.5)


def _historical(root: Path) -> None:
    for s in (D1, D2):
        write_raw_minute(root, s, tickers=("AAPL", "MINONLY", "NA"))
        assert convert_session(root, s).status == "converted"
        write_raw_day(root, s, [("AAPL", *DAY_ROW), ("DAYONLY", *DAY_ROW), ("NA", *DAY_ROW)])


def test_year_from_day_aggs_with_rth_volume(tmp_path: Path) -> None:
    _historical(tmp_path)
    result = build_year(tmp_path, 2024)
    assert (result.status, result.sessions, result.rows, result.missing) == ("built", 2, 6, [])
    assert result.minute_only_dropped == 2  # MINONLY, once per session
    table = pq.read_table(daily_partition(tmp_path, 2024))
    assert table.schema.remove_metadata() == DAILY_RAW_SCHEMA
    df = pl.from_arrow(table)
    assert isinstance(df, pl.DataFrame)
    df = df.with_columns(pl.col("ticker", "source").cast(pl.String))
    assert df.select("session", "ticker").rows() == [
        (D1, "AAPL"),
        (D1, "DAYONLY"),
        (D1, "NA"),
        (D2, "AAPL"),
        (D2, "DAYONLY"),
        (D2, "NA"),
    ]
    aapl = df.filter(pl.col("ticker") == "AAPL", pl.col("session") == D1).row(0, named=True)
    assert (aapl["open"], aapl["close"], aapl["volume"]) == (DAY_ROW[0], DAY_ROW[3], DAY_ROW[4])
    # D63: high/low checked against the minute range (here the day_aggs low 11.0 lies far
    # below every minute bar, so it is replaced and marked; open, close, volume never change)
    session_bars = window_aggregate(D1, "AAPL", "09:30", "16:00")
    assert (aapl["high_rth"], aapl["low_rth"]) == pytest.approx(session_bars[1:3])
    for side, raw, rth, worse in (
        ("high", DAY_ROW[1], aapl["high_rth"], DAY_ROW[1] > aapl["high_rth"] * 1.01),
        ("low", DAY_ROW[2], aapl["low_rth"], DAY_ROW[2] < aapl["low_rth"] * 0.99),
    ):
        assert aapl[f"{side}_fixed"] is worse
        if not worse:
            assert aapl[side] == raw
        elif side == "high":
            assert aapl["high"] == pytest.approx(max(rth, DAY_ROW[0], DAY_ROW[3]))
        else:
            assert aapl["low"] == pytest.approx(min(rth, DAY_ROW[0], DAY_ROW[3]))
    assert aapl["volume_rth"] == pytest.approx(window_aggregate(D1, "AAPL", "09:30", "16:00")[4])
    assert (aapl["n_bars"], aapl["source"]) == (391, "day_aggs")
    day_only = df.filter(pl.col("ticker") == "DAYONLY").row(0, named=True)
    assert (day_only["volume_rth"], day_only["n_bars"]) == (None, 0)
    meta = pq.read_metadata(daily_partition(tmp_path, 2024)).metadata or {}
    assert meta[b"noam.sources"] == b"day_aggs"
    assert meta[b"noam.last_session"] == b"2024-01-03"


def test_year_is_skipped_until_an_input_changes(tmp_path: Path) -> None:
    _historical(tmp_path)
    assert build_year(tmp_path, 2024).status == "built"
    assert build_year(tmp_path, 2024).status == "skipped"
    assert build_year(tmp_path, 2024, force=True).status == "built"
    write_raw_day(tmp_path, D2, [("AAPL", *DAY_ROW)])  # new size
    result = build_year(tmp_path, 2024)
    assert (result.status, result.rows) == ("built", 4)


def test_missing_inputs_are_reported(tmp_path: Path) -> None:
    _historical(tmp_path)
    raw_day_path(tmp_path, D1).unlink()
    result = build_year(tmp_path, 2024)
    assert (result.status, result.sessions, result.missing) == ("built", 1, [D1])
    assert build_year(tmp_path, 2023).status == "empty"


def _write_raw(root: Path, session: date, lines: list[str]) -> None:
    path = raw_minute_path(root, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(("\n".join([HEADER, *lines]) + "\n").encode(), mtime=0))


def test_rebuilt_from_minute_from_overnight_change(tmp_path: Path) -> None:
    _write_raw(
        tmp_path,
        OVERNIGHT,
        minute_rows(OVERNIGHT, "AAPL") + minute_rows(OVERNIGHT, "CLOSEONLY", "16:00", "16:00"),
    )
    assert convert_session(tmp_path, OVERNIGHT).status == "converted"
    df, dropped = session_daily(tmp_path, OVERNIGHT)
    assert dropped == 0
    assert df.columns == [f.name for f in DAILY_RAW_SCHEMA]
    rows = {r["ticker"]: r for r in df.iter_rows(named=True)}
    aapl = rows["AAPL"]
    pre = window_aggregate(OVERNIGHT, "AAPL", "09:30", "15:59")
    auction = window_aggregate(OVERNIGHT, "AAPL", "16:00", "16:00")[0]
    assert (aapl["open"], aapl["high"], aapl["low"]) == pytest.approx(pre[:3])
    assert aapl["close"] == pytest.approx(auction)  # open of the 16:00 bar
    assert aapl["volume"] == pytest.approx(window_aggregate(OVERNIGHT, "AAPL", "04:00", "19:59")[4])
    assert aapl["volume_rth"] == pytest.approx(
        window_aggregate(OVERNIGHT, "AAPL", "09:30", "16:00")[4]
    )
    assert (aapl["n_bars"], aapl["source"]) == (391, "minute")
    only = rows["CLOSEONLY"]
    assert only["open"] == only["high"] == only["low"] == only["close"] == pytest.approx(10.0)
    assert only["n_bars"] == 1


def test_close_falls_back_to_last_bar_before_the_close(tmp_path: Path) -> None:
    _write_raw(tmp_path, OVERNIGHT, minute_rows(OVERNIGHT, "AAPL", "09:00", "15:30"))
    assert convert_session(tmp_path, OVERNIGHT).status == "converted"
    row = from_minute(tmp_path, OVERNIGHT).row(0, named=True)
    full = minute_rows(OVERNIGHT, "AAPL", "09:00", "15:30")
    assert row["close"] == pytest.approx(float(full[-1].split(",")[3]))
    assert row["volume"] > row["volume_rth"]  # 09:00-09:29 bars are outside the session


def test_read_minute_bars_filters_tickers(tmp_path: Path) -> None:
    write_raw_minute(tmp_path, D1)
    convert_session(tmp_path, D1)
    bars = read_minute_bars(tmp_path, D1, ["NA", "ZZZ", "UNKNOWN"])
    assert bars.height == 2 * 391
    assert bars["ticker"].unique().sort().to_list() == ["NA", "ZZZ"]
    assert bars.select("ticker", "ts").equals(bars.select("ticker", "ts").sort("ticker", "ts"))
    assert bars.filter(pl.col("is_close_bar")).height == 2


def test_base_report(tmp_path: Path) -> None:
    _historical(tmp_path)
    build_year(tmp_path, 2024)
    text = render_base_report(tmp_path)
    assert "2024" in text and "3 / 3 / 3" in text
