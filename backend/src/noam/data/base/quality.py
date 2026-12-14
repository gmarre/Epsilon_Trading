"""Data quality of the minute base: bad-tick filter and known incidents (D63, ADR 0013).

base/minute is never rewritten. A build pass writes `base/quality/minute_corrections/`, one
partition per year, and every reader of the minute base applies it (`apply_corrections`):

- bad tick: a bar whose High rises at least `threshold` above the highest body (open/close)
  of the bar and of its `neighbour_bars` neighbours on each side, with no neighbour's own
  High reaching `confirm_share` of that excess (a neighbour at the very same price is a
  repeated print, not a confirmation), is brought back to its own body. The Low side is
  symmetric. Exempt: the 09:30 bar (opening auction) and the first bar starting at least
  `exempt_after_gap_minutes` after the previous one (reopening after a halt: a 5-minute
  LULD pause starting mid-minute leaves 4 missing bars, a gap of 5). The 16:00 bar is
  filtered like the others.
- incident (config/data_incidents.yaml): bars of the listed exchange inside the window are
  ignored.

Parameters live in config/data_quality.yaml; `data_quality_version()` identifies them and is
written in the partitions, in base/daily_raw and in run manifests.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Sequence
from concurrent.futures import as_completed
from dataclasses import dataclass
from datetime import UTC, date, datetime
from datetime import time as dtime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
import yaml
from pydantic import BaseModel, ConfigDict, Field

from noam.data.base.daily_compare import xnys_sessions
from noam.data.base.minute import PART_NAME, minute_partition, session_bounds_ns, write_partition
from noam.data.base.schemas import (
    META_PREFIX,
    MINUTE_CORRECTIONS_SCHEMA,
    QUALITY_SCHEMA_VERSION,
)
from noam.data.ingest.runlog import human_duration
from noam.data.process_pool import process_pool
from noam.settings import REPO_ROOT

NEW_YORK = ZoneInfo("America/New_York")
_TS = pl.Datetime("ns", "UTC")
QUALITY_FILE = REPO_ROOT / "config" / "data_quality.yaml"
INCIDENTS_FILE = REPO_ROOT / "config" / "data_incidents.yaml"
RULE_BAD_TICK = "bad_tick"


class _Frozen(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BadTickConfig(_Frozen):
    threshold: float = Field(gt=0)
    neighbour_bars: int = Field(ge=1)
    confirm_share: float = Field(gt=0, le=1)
    exempt_open_bar: bool
    exempt_after_gap_minutes: int = Field(ge=2)


class DailyRangeConfig(_Frozen):
    tolerance: float = Field(ge=0)


class QualityConfig(_Frozen):
    schema_version: Literal[1]
    minute_bad_ticks: BadTickConfig
    daily_range: DailyRangeConfig


class Incident(_Frozen):
    id: str
    date: date
    exchange: str
    start: dtime
    end: dtime
    action: Literal["ignore_bars"]
    note: str = ""


class IncidentsConfig(_Frozen):
    schema_version: Literal[1]
    incidents: tuple[Incident, ...] = ()


def load_quality(path: Path = QUALITY_FILE) -> QualityConfig:
    return QualityConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_incidents(path: Path = INCIDENTS_FILE) -> IncidentsConfig:
    return IncidentsConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def version_of(quality: QualityConfig, incidents: IncidentsConfig) -> str:
    """Stable id of the parameters (independent of comments and line endings)."""
    payload = json.dumps(
        [quality.model_dump(mode="json"), incidents.model_dump(mode="json")], sort_keys=True
    )
    return f"q{quality.schema_version}-{hashlib.sha256(payload.encode()).hexdigest()[:12]}"


@lru_cache(maxsize=1)
def data_quality_version() -> str:
    """data_quality_version of the repository config (D63)."""
    return version_of(load_quality(), load_incidents())


# --- detection (pure) -------------------------------------------------------------------------


def detect_bad_ticks(
    minute: pl.DataFrame, cfg: BadTickConfig, session_open: datetime
) -> pl.DataFrame:
    """Bad-tick corrections of one session's bars (columns of MINUTE_SCHEMA).

    `session_open`: tz-aware start of the session (the 09:30 bar starts there).
    Returns ticker, ts, field, raw, corrected, rule, threshold; one row per corrected side.
    """
    k = cfg.neighbour_bars
    window = 2 * k + 1
    t = pl.col("ticker")
    opening = pl.lit(session_open.astimezone(UTC), _TS)
    scored = (
        minute.select("ticker", "ts", "open", "high", "low", "close")
        .sort("ticker", "ts")
        .with_columns(
            bh=pl.max_horizontal("open", "close"),
            bl=pl.min_horizontal("open", "close"),
            from_open=(pl.col("ts") - opening).dt.total_minutes(),
        )
        .with_columns(
            # highest body of the bar and its neighbours; neighbours' own extremes (bar excluded)
            nbh=pl.col("bh").rolling_max(window, center=True, min_samples=1).over(t),
            nbl=pl.col("bl").rolling_min(window, center=True, min_samples=1).over(t),
            nhx=pl.max_horizontal(
                pl.col("high").shift(1).rolling_max(k, min_samples=1).over(t),
                pl.col("high").shift(-k).rolling_max(k, min_samples=1).over(t),
            ),
            nlx=pl.min_horizontal(
                pl.col("low").shift(1).rolling_min(k, min_samples=1).over(t),
                pl.col("low").shift(-k).rolling_min(k, min_samples=1).over(t),
            ),
            # minutes since the previous bar's start; the first bar counts from 09:30
            gap=pl.coalesce(
                (pl.col("ts") - pl.col("ts").shift(1)).dt.total_minutes().over(t),
                pl.col("from_open") + 1,
            ),
        )
    )
    exempt = pl.col("gap") >= cfg.exempt_after_gap_minutes
    if cfg.exempt_open_bar:
        exempt = exempt | (pl.col("from_open") == 0)
    up_excess = pl.col("high") - pl.col("nbh")
    dn_excess = pl.col("nbl") - pl.col("low")
    up = (
        (pl.col("high") >= pl.col("nbh") * (1 + cfg.threshold))
        & (
            pl.col("nhx").is_null()
            | (pl.col("nhx") - pl.col("nbh") < cfg.confirm_share * up_excess)
            | (pl.col("nhx") == pl.col("high"))
        )
        & ~exempt
    )
    dn = (
        (pl.col("low") <= pl.col("nbl") * (1 - cfg.threshold))
        & (
            pl.col("nlx").is_null()
            | (pl.col("nbl") - pl.col("nlx") < cfg.confirm_share * dn_excess)
            | (pl.col("nlx") == pl.col("low"))
        )
        & ~exempt
    )
    common = [pl.lit(RULE_BAD_TICK).alias("rule"), pl.lit(cfg.threshold).alias("threshold")]
    highs = scored.filter(up).select(
        "ticker",
        "ts",
        pl.lit("high").alias("field"),
        pl.col("high").alias("raw"),
        pl.col("bh").alias("corrected"),
        *common,
    )
    lows = scored.filter(dn).select(
        "ticker",
        "ts",
        pl.lit("low").alias("field"),
        pl.col("low").alias("raw"),
        pl.col("bl").alias("corrected"),
        *common,
    )
    return pl.concat([highs, lows]).sort("ticker", "ts", "field")


def incident_bars(
    minute: pl.DataFrame,
    session: date,
    incidents: Sequence[Incident],
    exchange_tickers: dict[str, set[str]],
) -> pl.DataFrame:
    """Bars ignored by the incidents of `session` (exchange_tickers: exchange -> tickers)."""
    frames: list[pl.DataFrame] = []
    for inc in incidents:
        if inc.date != session:
            continue
        start = pl.lit(datetime.combine(session, inc.start, NEW_YORK).astimezone(UTC), _TS)
        end = pl.lit(datetime.combine(session, inc.end, NEW_YORK).astimezone(UTC), _TS)
        tickers = sorted(exchange_tickers.get(inc.exchange, set()))
        frames.append(
            minute.filter(
                pl.col("ticker").is_in(tickers) & (pl.col("ts") >= start) & (pl.col("ts") < end)
            ).select(
                "ticker",
                "ts",
                pl.lit("bar").alias("field"),
                pl.col("close").alias("raw"),
                pl.lit(None, pl.Float64).alias("corrected"),
                pl.lit(f"incident:{inc.id}").alias("rule"),
                pl.lit(None, pl.Float64).alias("threshold"),
            )
        )
    if not frames:
        return empty_corrections().drop("session", "instrument_id")
    return pl.concat(frames)


def apply_corrections(minute: pl.DataFrame, corrections: pl.DataFrame) -> pl.DataFrame:
    """Minute bars with the corrections applied, plus a boolean `corrected` column.

    Ignored bars are dropped; corrected extremes are replaced. Keys: (ticker, ts).
    """
    keys = ["ticker", "ts"]
    if corrections.is_empty():
        return minute.with_columns(pl.lit(False).alias("corrected"))
    c = corrections.select(*keys, "field", "corrected")
    dropped = c.filter(pl.col("field") == "bar").select(keys)
    fixes = (
        c.filter(pl.col("field") != "bar")
        .group_by(keys)
        .agg(
            pl.col("corrected").filter(pl.col("field") == "high").first().alias("_high"),
            pl.col("corrected").filter(pl.col("field") == "low").first().alias("_low"),
        )
    )
    cast = minute.with_columns(pl.col("ticker").cast(pl.String))
    out = (
        cast.join(dropped, on=keys, how="anti")
        .join(fixes, on=keys, how="left")
        .with_columns(
            pl.coalesce("_high", "high").alias("high"),
            pl.coalesce("_low", "low").alias("low"),
            (pl.col("_high").is_not_null() | pl.col("_low").is_not_null()).alias("corrected"),
        )
        .drop("_high", "_low")
    )
    return out


def empty_corrections() -> pl.DataFrame:
    empty = pl.from_arrow(MINUTE_CORRECTIONS_SCHEMA.empty_table())
    assert isinstance(empty, pl.DataFrame)
    return empty


# --- build (one partition per year) -----------------------------------------------------------


def corrections_dir(data_root: Path) -> Path:
    return data_root / "base" / "quality" / "minute_corrections"


def corrections_partition(data_root: Path, year: int) -> Path:
    return corrections_dir(data_root) / f"year={year}" / PART_NAME


def _listings(data_root: Path) -> pl.DataFrame:
    path = data_root / "base" / "reference" / "listings.parquet"
    if not path.is_file():
        return pl.DataFrame(
            schema={
                "instrument_id": pl.String,
                "ticker": pl.String,
                "first_session": pl.Date,
                "last_session": pl.Date,
                "exchange": pl.String,
            }
        )
    return pl.read_parquet(
        path, columns=["instrument_id", "ticker", "first_session", "last_session", "exchange"]
    )


def _exchange_tickers(listings: pl.DataFrame, session: date) -> dict[str, set[str]]:
    live = listings.filter(
        (pl.col("first_session") <= session)
        & (pl.col("last_session") >= session)
        & pl.col("exchange").is_not_null()
    )
    out: dict[str, set[str]] = {}
    for exchange, ticker in live.select("exchange", "ticker").iter_rows():
        out.setdefault(exchange, set()).add(ticker)
    return out


def session_open(session: date) -> datetime:
    bounds = session_bounds_ns(session)
    if bounds is None:
        raise ValueError(f"{session} is not an XNYS session")
    return datetime.fromtimestamp(bounds[0] / 1e9, UTC)


def session_corrections(
    data_root: Path,
    session: date,
    quality: QualityConfig,
    incidents: IncidentsConfig,
    listings: pl.DataFrame,
) -> pl.DataFrame:
    """All corrections of one session, in MINUTE_CORRECTIONS_SCHEMA column order."""
    minute = pl.read_parquet(
        minute_partition(data_root, session),
        columns=["ticker", "ts", "open", "high", "low", "close"],
    ).with_columns(pl.col("ticker").cast(pl.String))
    found = pl.concat(
        [
            detect_bad_ticks(minute, quality.minute_bad_ticks, session_open(session)),
            incident_bars(
                minute, session, incidents.incidents, _exchange_tickers(listings, session)
            ),
        ],
        how="vertical_relaxed",
    )
    ids = (
        listings.filter((pl.col("first_session") <= session) & (pl.col("last_session") >= session))
        .group_by("ticker")
        .agg(pl.col("instrument_id").first())
    )
    found = found.join(ids, on="ticker", how="left").with_columns(pl.lit(session).alias("session"))
    return found.select([f.name for f in MINUTE_CORRECTIONS_SCHEMA])


@dataclass
class QualityYearResult:
    year: int
    status: str  # built | skipped | empty | error
    sessions: int = 0
    rows: int = 0
    by_rule: dict[str, int] | None = None
    seconds: float = 0.0
    message: str = ""


def _fingerprint(version: str, paths: Sequence[Path]) -> str:
    h = hashlib.sha256(f"schema={QUALITY_SCHEMA_VERSION}|{version}".encode())
    for p in paths:
        h.update(f"|{p.parent.name}:{p.stat().st_size}".encode())
    return h.hexdigest()


def _read_meta(path: Path) -> dict[str, str]:
    try:
        meta = pq.read_metadata(path)
    except Exception:
        return {}
    kv = {k.decode(): v.decode() for k, v in (meta.metadata or {}).items()}
    kv["_num_rows"] = str(meta.num_rows)
    return kv


def partition_version(path: Path) -> str | None:
    return _read_meta(path).get(f"{META_PREFIX}data_quality_version") if path.is_file() else None


def build_quality_year(data_root: Path, year: int, force: bool = False) -> QualityYearResult:
    """Build (or skip if up to date) one year of corrections. Never raises."""
    started = time.monotonic()
    try:
        quality, incidents = load_quality(), load_incidents()
        version = version_of(quality, incidents)
        sessions = [
            s
            for s in xnys_sessions(date(year, 1, 1), date(year, 12, 31))
            if minute_partition(data_root, s).is_file()
        ]
        if not sessions:
            return QualityYearResult(year, "empty")
        fingerprint = _fingerprint(version, [minute_partition(data_root, s) for s in sessions])
        destination = corrections_partition(data_root, year)
        meta = _read_meta(destination) if destination.is_file() else {}
        if not force and meta.get(f"{META_PREFIX}inputs_sha256") == fingerprint:
            return QualityYearResult(
                year,
                "skipped",
                sessions=len(sessions),
                rows=int(meta["_num_rows"]),
                seconds=time.monotonic() - started,
            )
        listings = _listings(data_root)
        data = pl.concat(
            [session_corrections(data_root, s, quality, incidents, listings) for s in sessions]
        )
        metadata = {
            f"{META_PREFIX}schema_version": str(QUALITY_SCHEMA_VERSION),
            f"{META_PREFIX}data_quality_version": version,
            f"{META_PREFIX}year": str(year),
            f"{META_PREFIX}sessions": str(len(sessions)),
            f"{META_PREFIX}inputs_sha256": fingerprint,
        }
        table = pa.Table.from_arrays(
            [data[f.name].to_arrow().cast(f.type) for f in MINUTE_CORRECTIONS_SCHEMA],
            schema=MINUTE_CORRECTIONS_SCHEMA,
        )
        write_partition(
            table,
            destination,
            metadata,
            row_group_size=100_000,
            dictionary_columns=("ticker", "field", "rule"),
        )
        by_rule = dict(data.group_by("rule").len().iter_rows())
        return QualityYearResult(
            year,
            "built",
            sessions=len(sessions),
            rows=data.height,
            by_rule={str(k): int(v) for k, v in by_rule.items()},
            seconds=time.monotonic() - started,
        )
    except Exception as exc:  # reported, never raised
        return QualityYearResult(
            year,
            "error",
            message=f"{type(exc).__name__}: {exc}",
            seconds=time.monotonic() - started,
        )


def _build_task(args: tuple[Path, int, bool]) -> QualityYearResult:
    return build_quality_year(*args)


def build_quality(
    data_root: Path, years: Sequence[int], *, workers: int, force: bool, log: logging.Logger
) -> list[QualityYearResult]:
    started = time.monotonic()
    log.info(
        "Corrections minute (D63, %s) : %d années (%d workers).",
        data_quality_version(),
        len(years),
        workers,
    )
    tasks = [(data_root, y, force) for y in years]
    results: list[QualityYearResult] = []

    def record(r: QualityYearResult) -> None:
        results.append(r)
        if r.status == "error":
            log.error("  %d : ERREUR %s", r.year, r.message)
            return
        label = {"built": "construite", "skipped": "déjà à jour", "empty": "aucune donnée"}[
            r.status
        ]
        rules = ", ".join(f"{k} {v:,}" for k, v in sorted((r.by_rule or {}).items()))
        log.info(
            "  %d : %s, %d séances, %s corrections%s, %s",
            r.year,
            label,
            r.sessions,
            f"{r.rows:,}",
            f" ({rules})" if rules else "",
            human_duration(r.seconds),
        )

    if workers <= 1:
        for task in tasks:
            record(_build_task(task))
    else:
        with process_pool(workers) as pool:
            for future in as_completed([pool.submit(_build_task, t) for t in tasks]):
                record(future.result())
    results.sort(key=lambda r: r.year)
    log.info("Terminé en %s.", human_duration(time.monotonic() - started))
    return results


# --- reading ----------------------------------------------------------------------------------


def read_corrections(data_root: Path, year: int) -> pl.DataFrame:
    """Corrections of one year (empty frame if the partition is missing)."""
    path = corrections_partition(data_root, year)
    if not path.is_file():
        return empty_corrections()
    return pl.read_parquet(path).with_columns(
        pl.col("ticker").cast(pl.String),
        pl.col("field").cast(pl.String),
        pl.col("rule").cast(pl.String),
    )


def read_clean_minute(
    data_root: Path,
    session: date,
    corrections: pl.DataFrame | None = None,
    columns: Sequence[str] | None = None,
    tickers: Sequence[str] | None = None,
) -> pl.DataFrame:
    """One session of base/minute with the corrections applied (column `corrected` added).

    `corrections` may be the year's table (read once by the caller); by default it is read.
    `tickers` restricts the read to some symbols: the filter is pushed down to the Parquet
    reader (row-group statistics; the partition is sorted by ticker).
    """
    cols = None if columns is None else sorted({*columns, "ticker", "ts", "high", "low"})
    path = minute_partition(data_root, session)
    if tickers is None:
        minute = pl.read_parquet(path, columns=cols)
    else:
        scan = pl.scan_parquet(path)
        if cols is not None:
            scan = scan.select(cols)
        minute = (
            scan.with_columns(pl.col("ticker").cast(pl.String))
            .filter(pl.col("ticker").is_in(sorted(set(tickers))))
            .collect()
        )
    table = read_corrections(data_root, session.year) if corrections is None else corrections
    table = table.filter(pl.col("session") == session)
    if tickers is not None:
        table = table.filter(pl.col("ticker").is_in(sorted(set(tickers))))
    return apply_corrections(minute, table)
