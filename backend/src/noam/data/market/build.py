"""Build base/market: the CBOE VIX and the reference ETFs (P1-04).

- `vix.parquet`: the latest `raw/cboe/<date>_VIX_History.csv`, XNYS sessions only;
- `proxies.parquet`: SPY, QQQ, IWM and the SPDR sector ETFs, from `base/daily_adj`
  (split-adjusted, raw close kept; ETFs are attributed like any symbol, ADR 0008).

Each series is checked against the XNYS calendar: a session between its first and last
row without a row is a gap. Everything here is regenerable from raw/ and base/.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow as pa

from noam.core.calendar import xnys
from noam.data.base.minute import write_partition
from noam.data.base.schemas import (
    MARKET_SCHEMA_VERSION,
    META_PREFIX,
    PROXIES_SCHEMA,
    VIX_SCHEMA,
)
from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import daily_adj_partition

PROXIES = ("SPY", "QQQ", "IWM")
SECTOR_ETFS = ("XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY")
VIX_PATTERN = "*_VIX_History.csv"


def market_dir(data_root: Path) -> Path:
    return data_root / "base" / "market"


@dataclass
class SeriesCheck:
    name: str
    rows: int = 0
    first: date | None = None
    last: date | None = None
    missing: list[date] = field(default_factory=list)  # sessions without a row, first..last
    not_covered: int = 0  # base sessions after the last row (source not refreshed)
    dropped: int = 0  # rows on days that are not XNYS sessions

    @property
    def ok(self) -> bool:
        return self.rows > 0 and not self.missing


@dataclass
class MarketResult:
    vix_source: str
    checks: list[SeriesCheck]
    last_base_session: date
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)


def read_vix_csv(path: Path) -> pl.DataFrame:
    """CBOE VIX history (DATE as MM/DD/YYYY, OPEN, HIGH, LOW, CLOSE)."""
    return (
        pl.read_csv(path, schema_overrides={"DATE": pl.String})
        .rename(str.lower)
        .rename({"date": "session"})
        .with_columns(
            pl.col("session").str.to_date("%m/%d/%Y"),
            *[pl.col(c).cast(pl.Float64) for c in ("open", "high", "low", "close")],
        )
        .sort("session")
    )


def check_series(name: str, sessions: Sequence[date], present: Sequence[date]) -> SeriesCheck:
    """Gaps of a series against the calendar sessions of the base period."""
    calendar = set(sessions)
    rows = sorted(set(present))
    kept = [d for d in rows if d in calendar]
    check = SeriesCheck(name, rows=len(kept), dropped=len(rows) - len(kept))
    if not kept:
        return check
    check.first, check.last = kept[0], kept[-1]
    have = set(kept)
    check.missing = [s for s in sessions if check.first <= s <= check.last and s not in have]
    check.not_covered = sum(1 for s in sessions if s > check.last)
    return check


def _write(df: pl.DataFrame, schema: pa.Schema, path: Path, meta: dict[str, str]) -> None:
    table = df.select(schema.names).to_arrow().cast(schema)
    write_partition(
        table,
        path,
        {f"{META_PREFIX}{k}": v for k, v in meta.items()},
        row_group_size=100_000,
        dictionary_columns=(),
    )


def build_market(
    data_root: Path,
    years: Sequence[int],
    *,
    tickers: Sequence[str] = PROXIES + SECTOR_ETFS,
    log: logging.Logger,
) -> MarketResult:
    started = time.monotonic()
    layout = RawLayout(data_root)
    out = market_dir(data_root)

    adj_paths = [daily_adj_partition(data_root, y) for y in years]
    adj_paths = [p for p in adj_paths if p.is_file()]
    if not adj_paths:
        raise FileNotFoundError("base/daily_adj absent : lancer d'abord noam data build-reference")
    proxies = (
        pl.scan_parquet(adj_paths)
        .filter(pl.col("ticker").is_in(list(tickers)))
        .collect()
        .sort("ticker", "session")
    )
    last_base = pl.scan_parquet(adj_paths).select(pl.col("session").max()).collect().item()
    sessions = xnys().sessions_in_range(date(min(years), 1, 1), last_base)

    vix_files = sorted(layout.cboe_dir.glob(VIX_PATTERN))
    if not vix_files:
        raise FileNotFoundError(f"aucun fichier {VIX_PATTERN} dans {layout.cboe_dir}")
    vix_raw = read_vix_csv(vix_files[-1]).filter(
        pl.col("session").is_between(date(min(years), 1, 1), last_base)
    )
    vix = vix_raw.filter(pl.col("session").is_in(sessions))
    meta = {"schema_version": str(MARKET_SCHEMA_VERSION), "vix_source": vix_files[-1].name}
    _write(vix, VIX_SCHEMA, out / "vix.parquet", meta)
    _write(proxies, PROXIES_SCHEMA, out / "proxies.parquet", meta)

    checks = [check_series("VIX", sessions, vix_raw["session"].to_list())]
    for ticker in tickers:
        rows = proxies.filter(pl.col("ticker") == ticker)["session"].to_list()
        checks.append(check_series(ticker, sessions, rows))
    for c in checks:
        log.info(
            "  %-5s %5d séances, %s → %s, %d manquantes, %d non couvertes",
            c.name,
            c.rows,
            c.first,
            c.last,
            len(c.missing),
            c.not_covered,
        )
    return MarketResult(
        vix_source=vix_files[-1].name,
        checks=checks,
        last_base_session=last_base,
        seconds=time.monotonic() - started,
    )


def render_market_report(result: MarketResult) -> str:
    lines = [
        f"Marché (VIX : {result.vix_source} ; dernière séance de la base : "
        f"{result.last_base_session})",
        f"{'Série':<6} {'Séances':>7} {'Première':>11} {'Dernière':>11} {'Trous':>6} "
        f"{'Non couvertes':>13} {'Hors séance':>11}",
    ]
    for c in result.checks:
        lines.append(
            f"{c.name:<6} {c.rows:>7,} {c.first!s:>11} {c.last!s:>11} {len(c.missing):>6} "
            f"{c.not_covered:>13} {c.dropped:>11}"
        )
        if c.missing:
            shown = ", ".join(d.isoformat() for d in c.missing[:10])
            lines.append(f"       trous : {shown}{' …' if len(c.missing) > 10 else ''}")
    stale = [c for c in result.checks if c.not_covered]
    if stale:
        lines.append(
            "Non couvertes = séances de la base après la dernière ligne de la série "
            "(source à rafraîchir) : " + ", ".join(f"{c.name} {c.not_covered}" for c in stale)
        )
    return "\n".join(lines)
