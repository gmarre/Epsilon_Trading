from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

import pyarrow.compute as _pc
import pyarrow.parquet as pq
import pytest

from fixtures.ingest_factory import snapshot_tree
from fixtures.minute_factory import et_ns, write_raw_minute
from noam.data.base.minute import (
    build_minute,
    convert_session,
    minute_partition,
    partition_is_valid,
    raw_minute_path,
    session_bounds_ns,
)
from noam.data.base.schemas import MINUTE_ROW_GROUP_SIZE, MINUTE_SCHEMA

pc: Any = _pc
LOG = logging.getLogger("test.minute")
FULL_DAY = date(2024, 3, 8)  # Friday, EST (UTC-5)
AFTER_DST = date(2024, 3, 11)  # Monday, EDT (UTC-4)
EARLY_CLOSE = date(2024, 11, 29)  # day after Thanksgiving, close 13:00 ET


def read(data_root: Path, session: date):
    return pq.read_table(minute_partition(data_root, session))


@pytest.mark.parametrize(
    ("session", "open_utc_h", "close_utc_h"),
    [(FULL_DAY, 14, 21), (AFTER_DST, 13, 20), (EARLY_CLOSE, 14, 18)],
)
def test_session_bounds_follow_xnys(session: date, open_utc_h: int, close_utc_h: int) -> None:
    bounds = session_bounds_ns(session)
    assert bounds is not None
    assert bounds == (
        et_ns(session, "09:30"),
        et_ns(session, "16:00" if session != EARLY_CLOSE else "13:00"),
    )
    assert (bounds[0] // 3_600_000_000_000) % 24 == open_utc_h
    assert (bounds[1] // 3_600_000_000_000) % 24 == close_utc_h


def test_not_a_session() -> None:
    assert session_bounds_ns(date(2024, 3, 9)) is None  # Saturday
    assert session_bounds_ns(date(2025, 1, 9)) is None  # national day of mourning


@pytest.mark.parametrize(
    ("session", "bars"), [(FULL_DAY, 391), (AFTER_DST, 391), (EARLY_CLOSE, 211)]
)
def test_keeps_open_to_close_inclusive(tmp_path: Path, session: date, bars: int) -> None:
    write_raw_minute(tmp_path, session, tickers=("AAPL",))
    result = convert_session(tmp_path, session)
    assert result.status == "converted", result.message
    table = read(tmp_path, session)
    assert table.num_rows == bars
    ts = table.column("ts").cast("int64").to_pylist()
    close = "13:00" if session == EARLY_CLOSE else "16:00"
    assert ts[0] == et_ns(session, "09:30")
    assert ts[-1] == et_ns(session, close)
    flags = table.column("is_close_bar").to_pylist()
    assert flags == [False] * (bars - 1) + [True]


def test_schema_sort_types_and_exact_values(tmp_path: Path) -> None:
    write_raw_minute(tmp_path, FULL_DAY, tickers=("ZZZ", "NULL", "AAPL", "NA"))
    convert_session(tmp_path, FULL_DAY)
    table = read(tmp_path, FULL_DAY)
    assert table.schema.remove_metadata() == MINUTE_SCHEMA
    tickers = table.column("ticker").to_pylist()
    assert tickers == sorted(tickers)
    assert set(tickers) == {"AAPL", "NA", "NULL", "ZZZ"}  # never parsed as null
    assert table.column("ticker").null_count == 0
    # 09:30 is the 330th minute after 04:00 -> volume "430.25", kept fractional
    first = table.filter(pc.equal(table.column("ticker"), "AAPL")).slice(0, 1).to_pylist()[0]
    assert first["volume"] == 430.25
    assert first["open"] == pytest.approx(13.30)
    assert first["transactions"] == 330 % 7 + 1


def test_row_groups_and_compression(tmp_path: Path) -> None:
    tickers = tuple(f"T{i:03d}" for i in range(140))  # 140 * 391 = 54,740 rows -> 2 row groups
    write_raw_minute(tmp_path, FULL_DAY, tickers=tickers, first="09:00", last="16:30")
    convert_session(tmp_path, FULL_DAY)
    meta = pq.read_metadata(minute_partition(tmp_path, FULL_DAY))
    assert meta.num_rows == 140 * 391
    assert meta.num_row_groups == 2
    assert meta.row_group(0).num_rows == MINUTE_ROW_GROUP_SIZE
    column = meta.row_group(0).column(0)
    assert column.compression == "ZSTD"
    assert column.statistics is not None and column.statistics.has_min_max
    kv = {k.decode(): v.decode() for k, v in (meta.metadata or {}).items()}
    assert kv["noam.session"] == "2024-03-08"
    assert kv["noam.rows"] == str(140 * 391)
    assert kv["noam.raw_rows"] == str(140 * 451)


def test_idempotent_skip_and_raw_untouched(tmp_path: Path) -> None:
    write_raw_minute(tmp_path, FULL_DAY)
    raw_before = snapshot_tree(tmp_path / "raw")
    assert convert_session(tmp_path, FULL_DAY).status == "converted"
    stat = minute_partition(tmp_path, FULL_DAY).stat().st_mtime_ns
    assert convert_session(tmp_path, FULL_DAY).status == "skipped"
    assert minute_partition(tmp_path, FULL_DAY).stat().st_mtime_ns == stat
    assert convert_session(tmp_path, FULL_DAY, force=True).status == "converted"
    assert snapshot_tree(tmp_path / "raw") == raw_before
    assert not list((tmp_path / "base").rglob("*.tmp"))


def test_invalid_partitions_are_rebuilt(tmp_path: Path) -> None:
    source = write_raw_minute(tmp_path, FULL_DAY)
    destination = minute_partition(tmp_path, FULL_DAY)
    convert_session(tmp_path, FULL_DAY)
    assert partition_is_valid(destination, source)
    destination.write_bytes(b"truncated")  # corrupted
    assert not partition_is_valid(destination, source)
    assert convert_session(tmp_path, FULL_DAY).status == "converted"
    write_raw_minute(tmp_path, FULL_DAY, tickers=("AAPL",))  # raw file changed size
    assert not partition_is_valid(destination, raw_minute_path(tmp_path, FULL_DAY))
    assert convert_session(tmp_path, FULL_DAY).status == "converted"


def test_orphan_tmp_is_replaced(tmp_path: Path) -> None:
    write_raw_minute(tmp_path, FULL_DAY)
    destination = minute_partition(tmp_path, FULL_DAY)
    destination.parent.mkdir(parents=True)
    (destination.parent / "part.parquet.tmp").write_bytes(b"interrupted")
    assert convert_session(tmp_path, FULL_DAY).status == "converted"
    assert not (destination.parent / "part.parquet.tmp").exists()


def test_missing_and_bad_input_are_reported_not_raised(tmp_path: Path) -> None:
    assert convert_session(tmp_path, FULL_DAY).status == "missing"
    path = raw_minute_path(tmp_path, FULL_DAY)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not gzip")
    assert convert_session(tmp_path, FULL_DAY).status == "error"


def test_build_minute_batch_with_workers(tmp_path: Path) -> None:
    for session in (FULL_DAY, AFTER_DST):
        write_raw_minute(tmp_path, session)
    summary = build_minute(tmp_path, [FULL_DAY, AFTER_DST], workers=2, force=False, log=LOG)
    assert summary.ok
    assert [r.status for r in summary.results] == ["converted", "converted"]
    again = build_minute(tmp_path, [FULL_DAY, AFTER_DST], workers=1, force=False, log=LOG)
    assert [r.status for r in again.results] == ["skipped", "skipped"]
