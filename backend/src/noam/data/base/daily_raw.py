"""base/daily_raw: unadjusted daily bars, one partition per year (P1-02, D44, D45).

Sessions before OVERNIGHT_DAILY_FROM come from Massive day_aggs (regular-session OHLC with
the official close, consolidated volume). From that date Massive day bars include the
overnight session, so the bar is rebuilt from base/minute (source "minute").
Both sources add volume_rth and n_bars from base/minute. See schemas.DAILY_RAW_SCHEMA.

A year partition records a fingerprint of its inputs (sizes of the raw day files and of the
minute partitions); it is rebuilt only when that fingerprint changes, or with force.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Sequence
from concurrent.futures import as_completed
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from noam.data.base.daily_compare import raw_day_path, read_day_aggs, xnys_sessions
from noam.data.base.minute import (
    PART_NAME,
    minute_partition,
    raw_minute_path,
    read_raw_aggs,
    write_partition,
)
from noam.data.base.schemas import (
    DAILY_RAW_ROW_GROUP_SIZE,
    DAILY_RAW_SCHEMA,
    DAILY_RAW_SCHEMA_VERSION,
    META_PREFIX,
)
from noam.data.ingest.flatfiles import OVERNIGHT_DAILY_FROM
from noam.data.ingest.runlog import human_duration
from noam.data.process_pool import process_pool

SOURCE_DAY_AGGS = "day_aggs"
SOURCE_MINUTE = "minute"
# D45: V_RTH is the minute sum 09:30-16:00. Owner decision (ADR 0007): the 16:00 bar is
# included, as in the base window — the closing auction belongs to the session (it also
# carries the after-hours prints of that minute; median 0.4 % of the session volume).
VOLUME_RTH_INCLUDES_CLOSE_BAR = True


def daily_raw_dir(data_root: Path) -> Path:
    return data_root / "base" / "daily_raw"


def daily_partition(data_root: Path, year: int) -> Path:
    return daily_raw_dir(data_root) / f"year={year}" / PART_NAME


def _minute(data_root: Path, session: date, columns: list[str] | None = None) -> pl.DataFrame:
    df = pl.read_parquet(minute_partition(data_root, session), columns=columns)
    return df.with_columns(pl.col("ticker").cast(pl.String))


def _rth_volumes(minute: pl.DataFrame, include_close_bar: bool) -> pl.DataFrame:
    bars = minute if include_close_bar else minute.filter(~pl.col("is_close_bar"))
    return bars.group_by("ticker").agg(
        pl.col("volume").sum().alias("volume_rth"),
        pl.len().cast(pl.Int32).alias("n_bars"),
    )


def from_day_aggs(
    data_root: Path, session: date, include_close_bar: bool = VOLUME_RTH_INCLUDES_CLOSE_BAR
) -> tuple[pl.DataFrame, int]:
    """Day bars from day_aggs plus V_RTH; also returns the number of minute-only tickers."""
    day = read_day_aggs(data_root, session)
    columns = ["ticker", "volume", "is_close_bar"]
    rth = _rth_volumes(_minute(data_root, session, columns), include_close_bar)
    minute_only = rth.join(day, on="ticker", how="anti").height
    out = day.join(rth, on="ticker", how="left").with_columns(
        pl.col("n_bars").fill_null(0), pl.lit(SOURCE_DAY_AGGS).alias("source")
    )
    return out, minute_only


def from_minute(
    data_root: Path, session: date, include_close_bar: bool = VOLUME_RTH_INCLUDES_CLOSE_BAR
) -> pl.DataFrame:
    """Day bars rebuilt from base/minute (D44) and the raw 04:00-20:00 minute volume."""
    minute = _minute(data_root, session).sort("ticker", "ts")
    pre = ~pl.col("is_close_bar")
    bars = minute.group_by("ticker").agg(
        pl.col("open").first().alias("first_open"),
        pl.col("high").filter(pre).max().alias("pre_high"),
        pl.col("low").filter(pre).min().alias("pre_low"),
        pl.col("close").filter(pre).last().alias("pre_close"),
        pl.col("open").filter(pl.col("is_close_bar")).first().alias("auction"),
    )
    raw = pl.from_arrow(read_raw_aggs(raw_minute_path(data_root, session)))
    assert isinstance(raw, pl.DataFrame)
    full_day = raw.group_by("ticker").agg(pl.col("volume").sum().alias("volume"))
    rth = _rth_volumes(minute, include_close_bar)
    return (
        bars.join(full_day, on="ticker", how="left")
        .join(rth, on="ticker", how="left")
        .select(
            "ticker",
            pl.col("first_open").alias("open"),
            # a ticker with only the close bar gets a flat bar at the auction price
            pl.coalesce("pre_high", "auction").alias("high"),
            pl.coalesce("pre_low", "auction").alias("low"),
            pl.coalesce("auction", "pre_close").alias("close"),
            "volume",
            "volume_rth",
            "n_bars",
            pl.lit(SOURCE_MINUTE).alias("source"),
        )
    )


def session_daily(data_root: Path, session: date) -> tuple[pl.DataFrame, int]:
    """(rows of one session in DAILY_RAW column order, minute-only tickers dropped)."""
    if session >= OVERNIGHT_DAILY_FROM:
        df, dropped = from_minute(data_root, session), 0
    else:
        df, dropped = from_day_aggs(data_root, session)
    columns = [f.name for f in DAILY_RAW_SCHEMA if f.name != "session"]
    return df.select(pl.lit(session).alias("session"), *columns), dropped


def session_inputs(data_root: Path, session: date) -> list[Path]:
    """Files a session's rows are built from (all must exist)."""
    if session >= OVERNIGHT_DAILY_FROM:
        return [minute_partition(data_root, session), raw_minute_path(data_root, session)]
    return [raw_day_path(data_root, session), minute_partition(data_root, session)]


def _fingerprint(paths: Sequence[Path]) -> str:
    h = hashlib.sha256(f"schema={DAILY_RAW_SCHEMA_VERSION}".encode())
    for p in paths:
        h.update(f"|{p.name}:{p.stat().st_size}".encode())
    return h.hexdigest()


def _to_table(df: pl.DataFrame, metadata: dict[str, str]) -> pa.Table:
    table = df.sort("session", "ticker").to_arrow()
    columns = [
        table.column(f.name).cast(pa.string()).cast(f.type)
        if pa.types.is_dictionary(f.type)
        else table.column(f.name).cast(f.type)
        for f in DAILY_RAW_SCHEMA
    ]
    return pa.Table.from_arrays(columns, schema=DAILY_RAW_SCHEMA.with_metadata(metadata))


def _read_meta(path: Path) -> dict[str, str]:
    try:
        meta = pq.read_metadata(path)
    except Exception:
        return {}
    kv = {k.decode(): v.decode() for k, v in (meta.metadata or {}).items()}
    kv["_num_rows"] = str(meta.num_rows)
    return kv


@dataclass
class YearResult:
    year: int
    status: str  # "built" | "skipped" | "empty" | "error"
    sessions: int = 0
    rows: int = 0
    missing: list[date] = field(default_factory=list[date])
    minute_only_dropped: int = 0
    seconds: float = 0.0
    message: str = ""


def build_year(data_root: Path, year: int, force: bool = False) -> YearResult:
    """Build (or skip if up to date) base/daily_raw/year=YYYY. Never raises."""
    started = time.monotonic()
    try:
        calendar = xnys_sessions(date(year, 1, 1), date(year, 12, 31))
        complete = [s for s in calendar if all(p.is_file() for p in session_inputs(data_root, s))]
        if not complete:
            return YearResult(year, "empty")
        last = max(complete)
        missing = [s for s in calendar if s <= last and s not in complete]
        fingerprint = _fingerprint([p for s in complete for p in session_inputs(data_root, s)])
        destination = daily_partition(data_root, year)
        meta = _read_meta(destination) if destination.is_file() else {}
        if (
            not force
            and meta.get(f"{META_PREFIX}inputs_sha256") == fingerprint
            and meta.get(f"{META_PREFIX}rows") == meta.get("_num_rows")
        ):
            return YearResult(
                year,
                "skipped",
                sessions=int(meta[f"{META_PREFIX}sessions"]),
                rows=int(meta["_num_rows"]),
                missing=missing,
                seconds=time.monotonic() - started,
            )
        frames: list[pl.DataFrame] = []
        dropped = 0
        for s in complete:
            df, n = session_daily(data_root, s)
            frames.append(df)
            dropped += n
        data = pl.concat(frames)
        sources = sorted(set(data["source"].to_list()))
        metadata = {
            f"{META_PREFIX}schema_version": str(DAILY_RAW_SCHEMA_VERSION),
            f"{META_PREFIX}year": str(year),
            f"{META_PREFIX}sessions": str(len(complete)),
            f"{META_PREFIX}first_session": complete[0].isoformat(),
            f"{META_PREFIX}last_session": last.isoformat(),
            f"{META_PREFIX}sources": ",".join(sources),
            f"{META_PREFIX}minute_from": OVERNIGHT_DAILY_FROM.isoformat(),
            f"{META_PREFIX}volume_rth_includes_close_bar": str(VOLUME_RTH_INCLUDES_CLOSE_BAR),
            f"{META_PREFIX}inputs_sha256": fingerprint,
            f"{META_PREFIX}rows": str(data.height),
        }
        write_partition(
            _to_table(data, metadata),
            destination,
            metadata,
            row_group_size=DAILY_RAW_ROW_GROUP_SIZE,
            dictionary_columns=("ticker", "source"),
        )
        return YearResult(
            year,
            "built",
            sessions=len(complete),
            rows=data.height,
            missing=missing,
            minute_only_dropped=dropped,
            seconds=time.monotonic() - started,
        )
    except Exception as exc:  # reported, never raised: one bad year must not stop the others
        return YearResult(
            year,
            "error",
            message=f"{type(exc).__name__}: {exc}",
            seconds=time.monotonic() - started,
        )


def _build_task(args: tuple[Path, int, bool]) -> YearResult:
    return build_year(*args)


def build_daily_raw(
    data_root: Path, years: Sequence[int], *, workers: int, force: bool, log: logging.Logger
) -> list[YearResult]:
    started = time.monotonic()
    log.info("Base daily_raw : %d années à traiter (%d workers).", len(years), workers)
    tasks = [(data_root, y, force) for y in years]
    results: list[YearResult] = []

    def record(r: YearResult) -> None:
        results.append(r)
        if r.status == "error":
            log.error("  %d : ERREUR %s", r.year, r.message)
        else:
            log.info(
                "  %d : %s, %d séances, %s lignes, %s",
                r.year,
                {"built": "construite", "skipped": "déjà à jour", "empty": "aucune donnée"}[
                    r.status
                ],
                r.sessions,
                f"{r.rows:,}",
                human_duration(r.seconds),
            )
        for s in r.missing:
            log.error("  %d : séance %s sans fichiers d'entrée complets", r.year, s)

    if workers <= 1:
        for t in tasks:
            record(_build_task(t))
    else:
        with process_pool(workers) as pool:
            for future in as_completed([pool.submit(_build_task, t) for t in tasks]):
                record(future.result())
    results.sort(key=lambda r: r.year)
    log.info("Terminé en %s.", human_duration(time.monotonic() - started))
    return results
