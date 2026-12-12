"""Minute base: one Parquet partition per session, regular session only.

Input  : raw/massive/minute_aggs_v1/YYYY/MM/YYYY-MM-DD.csv.gz (04:00-20:00 ET bars)
Output : base/minute/date=YYYY-MM-DD/part.parquet

- Keeps bars whose start lies in [open, close] of the XNYS session, both included
  (early closes handled by the calendar); `is_close_bar` flags the bar at the close.
- Sorted by (ticker, ts); row groups of ~50,000 rows; zstd; ticker dictionary-encoded.
- Idempotent: a partition whose footer metadata matches the raw source (name, size),
  the schema version and its row count is valid and skipped. Written to
  `part.parquet.tmp` then renamed. raw/ is only read.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from concurrent.futures import as_completed
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow as pa
import pyarrow.compute as _pc
import pyarrow.csv as pacsv
import pyarrow.parquet as pq

from noam.data.base.schemas import (
    META_PREFIX,
    MINUTE_ROW_GROUP_SIZE,
    MINUTE_SCHEMA,
    MINUTE_SCHEMA_VERSION,
    RAW_AGG_COLUMN_TYPES,
)
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.runlog import human_duration, human_size
from noam.data.process_pool import process_pool

# pyarrow.compute functions are generated at import time: invisible to type checkers.
pc: Any = _pc

PART_NAME = "part.parquet"
TMP_SUFFIX = ".tmp"


# --- layout -------------------------------------------------------------------------------


def minute_base_dir(data_root: Path) -> Path:
    return data_root / "base" / "minute"


def minute_partition(data_root: Path, session: date) -> Path:
    return minute_base_dir(data_root) / f"date={session.isoformat()}" / PART_NAME


def raw_minute_path(data_root: Path, session: date) -> Path:
    return (
        RawLayout(data_root).dataset_dir("minute")
        / f"{session:%Y}"
        / f"{session:%m}"
        / f"{session.isoformat()}.csv.gz"
    )


# --- calendar -----------------------------------------------------------------------------


@lru_cache(maxsize=1)
def _xnys() -> object:
    import exchange_calendars as xcals

    return xcals.get_calendar("XNYS", start="2003-01-01", end="2030-12-31")


def session_bounds_ns(session: date) -> tuple[int, int] | None:
    """(open, close) of an XNYS session in UTC epoch nanoseconds, or None if not a session."""
    cal: object = _xnys()
    label = session.isoformat()
    if not cal.is_session(label):  # type: ignore[attr-defined]
        return None
    open_ts = cal.session_open(label)  # type: ignore[attr-defined]
    close_ts = cal.session_close(label)  # type: ignore[attr-defined]
    return int(open_ts.value), int(close_ts.value)


# --- conversion of one session ------------------------------------------------------------


@dataclass(frozen=True)
class PartitionResult:
    session: date
    status: str  # "converted" | "skipped" | "missing" | "not_session" | "error"
    raw_rows: int = 0
    rows: int = 0
    raw_bytes: int = 0
    out_bytes: int = 0
    seconds: float = 0.0
    message: str = ""


def read_raw_aggs(path: Path) -> pa.Table:
    """Read a Massive aggregates CSV (gz) with exact types; tickers are never null."""
    return pacsv.read_csv(
        path,
        convert_options=pacsv.ConvertOptions(
            column_types=RAW_AGG_COLUMN_TYPES,
            null_values=[""],
            strings_can_be_null=False,
            include_columns=list(RAW_AGG_COLUMN_TYPES),
        ),
    )


def to_minute_table(raw: pa.Table, open_ns: int, close_ns: int) -> pa.Table:
    """Regular-session bars of one session, sorted, in MINUTE_SCHEMA."""
    start = raw.column("window_start")
    mask = pc.and_(pc.greater_equal(start, open_ns), pc.less_equal(start, close_ns))
    table = raw.filter(mask)
    table = table.take(
        pc.sort_indices(table, sort_keys=[("ticker", "ascending"), ("window_start", "ascending")])
    )
    ws = table.column("window_start")
    return pa.table(
        {
            "ticker": pc.dictionary_encode(table.column("ticker")).cast(
                MINUTE_SCHEMA.field("ticker").type
            ),
            "ts": ws.cast(pa.timestamp("ns", tz="UTC")),
            "open": table.column("open"),
            "high": table.column("high"),
            "low": table.column("low"),
            "close": table.column("close"),
            "volume": table.column("volume"),
            "transactions": table.column("transactions"),
            "is_close_bar": pc.equal(ws, close_ns),
        },
        schema=MINUTE_SCHEMA,
    )


def _metadata(
    session: date, source: Path, source_size: int, rows: int, raw_rows: int
) -> dict[str, str]:
    return {
        f"{META_PREFIX}schema_version": str(MINUTE_SCHEMA_VERSION),
        f"{META_PREFIX}session": session.isoformat(),
        f"{META_PREFIX}source_file": source.name,
        f"{META_PREFIX}source_size": str(source_size),
        f"{META_PREFIX}rows": str(rows),
        f"{META_PREFIX}raw_rows": str(raw_rows),
    }


def write_partition(
    table: pa.Table,
    destination: Path,
    metadata: dict[str, str],
    *,
    row_group_size: int = MINUTE_ROW_GROUP_SIZE,
    dictionary_columns: Sequence[str] = ("ticker",),
) -> None:
    """Write through `part.parquet.tmp` (zstd, statistics, page index), then atomic rename."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(destination.name + TMP_SUFFIX)
    schema = table.schema.with_metadata(metadata)
    with pq.ParquetWriter(
        tmp,
        schema,
        compression="zstd",
        use_dictionary=list(dictionary_columns),  # pyright: ignore[reportArgumentType]
        write_statistics=True,
        write_page_index=True,
    ) as writer:
        writer.write_table(table.replace_schema_metadata(metadata), row_group_size=row_group_size)
    tmp.replace(destination)


def partition_is_valid(path: Path, source: Path) -> bool:
    """True if the partition is complete and was built from this exact raw file and schema."""
    if not path.is_file() or not source.is_file():
        return False
    try:
        meta = pq.read_metadata(path)
        kv = {k.decode(): v.decode() for k, v in (meta.metadata or {}).items()}
    except Exception:
        return False
    return (
        kv.get(f"{META_PREFIX}schema_version") == str(MINUTE_SCHEMA_VERSION)
        and kv.get(f"{META_PREFIX}source_file") == source.name
        and kv.get(f"{META_PREFIX}source_size") == str(source.stat().st_size)
        and kv.get(f"{META_PREFIX}rows") == str(meta.num_rows)
    )


def convert_session(data_root: Path, session: date, force: bool = False) -> PartitionResult:
    """Build (or skip) the partition of one session. Never raises: errors are reported."""
    started = time.monotonic()
    source = raw_minute_path(data_root, session)
    destination = minute_partition(data_root, session)
    try:
        if not source.is_file():
            return PartitionResult(session, "missing", message=f"fichier brut absent : {source}")
        bounds = session_bounds_ns(session)
        if bounds is None:
            return PartitionResult(session, "not_session", message="pas une séance XNYS")
        raw_bytes = source.stat().st_size
        if not force and partition_is_valid(destination, source):
            return PartitionResult(
                session, "skipped", raw_bytes=raw_bytes, out_bytes=destination.stat().st_size
            )
        tmp = destination.with_name(destination.name + TMP_SUFFIX)
        tmp.unlink(missing_ok=True)
        raw = read_raw_aggs(source)
        table = to_minute_table(raw, *bounds)
        write_partition(
            table, destination, _metadata(session, source, raw_bytes, table.num_rows, raw.num_rows)
        )
        return PartitionResult(
            session,
            "converted",
            raw_rows=raw.num_rows,
            rows=table.num_rows,
            raw_bytes=raw_bytes,
            out_bytes=destination.stat().st_size,
            seconds=time.monotonic() - started,
        )
    except Exception as e:
        return PartitionResult(session, "error", message=f"{type(e).__name__} : {e}")


def _convert_task(args: tuple[Path, date, bool]) -> PartitionResult:
    return convert_session(*args)


# --- batch --------------------------------------------------------------------------------


@dataclass
class BuildSummary:
    results: list[PartitionResult] = field(default_factory=list[PartitionResult])
    seconds: float = 0.0

    def of(self, status: str) -> list[PartitionResult]:
        return [r for r in self.results if r.status == status]

    @property
    def ok(self) -> bool:
        return not self.of("error") and not self.of("missing")


def build_minute(
    data_root: Path,
    sessions: Sequence[date],
    *,
    workers: int,
    force: bool,
    log: logging.Logger,
) -> BuildSummary:
    summary = BuildSummary()
    started = time.monotonic()
    tasks = [(data_root, s, force) for s in sessions]
    log.info("Base minute : %d séances à traiter (%d workers).", len(tasks), workers)

    def record(result: PartitionResult, i: int) -> None:
        summary.results.append(result)
        if result.status == "error":
            log.error("  %s : ERREUR %s", result.session, result.message)
        elif result.status == "missing":
            log.error("  %s : %s", result.session, result.message)
        if i % 20 == 0 or i == len(tasks):
            done = [r for r in summary.results if r.status == "converted"]
            log.info(
                "  %d/%d séances (%d converties, %d déjà valides), écoulé %s",
                i,
                len(tasks),
                len(done),
                len(summary.of("skipped")),
                human_duration(time.monotonic() - started),
            )

    if workers <= 1:
        for i, task in enumerate(tasks, 1):
            record(_convert_task(task), i)
    else:
        with process_pool(workers) as pool:
            futures = [pool.submit(_convert_task, t) for t in tasks]
            for i, future in enumerate(as_completed(futures), 1):
                record(future.result(), i)
    summary.results.sort(key=lambda r: r.session)
    summary.seconds = time.monotonic() - started

    converted = summary.of("converted")
    log.info(
        "Terminé en %s : %d converties, %d déjà valides, %d manquantes, %d hors séance, "
        "%d erreurs.",
        human_duration(summary.seconds),
        len(converted),
        len(summary.of("skipped")),
        len(summary.of("missing")),
        len(summary.of("not_session")),
        len(summary.of("error")),
    )
    if converted:
        log.info(
            "  converties : %s brut → %s Parquet ; %s lignes brutes → %s lignes de séance.",
            human_size(sum(r.raw_bytes for r in converted)),
            human_size(sum(r.out_bytes for r in converted)),
            f"{sum(r.raw_rows for r in converted):,}",
            f"{sum(r.rows for r in converted):,}",
        )
    return summary


def read_minute_bars(data_root: Path, session: date, tickers: Sequence[str]) -> pl.DataFrame:
    """Regular-session minute bars of `tickers` for one session, sorted by (ticker, ts).

    Lazy Polars scan: the ticker filter is pushed down to the Parquet reader (row-group
    statistics, then row filter). Tickers absent that session are simply missing.
    """
    wanted = sorted(set(tickers))
    return (
        pl.scan_parquet(minute_partition(data_root, session))
        .with_columns(pl.col("ticker").cast(pl.String))
        .filter(pl.col("ticker").is_in(wanted))
        .collect()
    )
