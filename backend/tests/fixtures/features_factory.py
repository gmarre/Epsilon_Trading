"""Small synthetic daily frames for the features tests (no DATA_ROOT)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path

import polars as pl

from noam.core.calendar import xnys
from noam.features.evaluate import prepare


def sessions(count: int, start: date = date(2024, 1, 2)) -> list[date]:
    cal = xnys()
    out = [start]
    while len(out) < count:
        out.append(cal.next_session(out[-1]))
    return out


def bars(
    instrument: str,
    close: Sequence[float],
    *,
    high: Sequence[float] | None = None,
    low: Sequence[float] | None = None,
    open_: Sequence[float] | None = None,
    volume: Sequence[float] | None = None,
    volume_rth: Sequence[float] | None = None,
    factor: Sequence[float] | None = None,
    in_universe: bool | Sequence[bool] = True,
    start: date = date(2024, 1, 2),
) -> pl.DataFrame:
    """One instrument; prices are the adjusted ones of daily_adj (raw x factor)."""
    n = len(close)
    days = sessions(n, start)
    member = [in_universe] * n if isinstance(in_universe, bool) else list(in_universe)
    return pl.DataFrame(
        {
            "session": days,
            "instrument_id": [instrument] * n,
            "open": list(open_ if open_ is not None else close),
            "high": list(high if high is not None else close),
            "low": list(low if low is not None else close),
            "close": list(close),
            "volume": list(volume if volume is not None else [1_000_000.0] * n),
            "volume_rth": list(volume_rth if volume_rth is not None else [900_000.0] * n),
            "adj_factor": list(factor if factor is not None else [1.0] * n),
            "in_universe": member,
        },
        schema={
            "session": pl.Date,
            "instrument_id": pl.String,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "volume_rth": pl.Float64,
            "adj_factor": pl.Float64,
            "in_universe": pl.Boolean,
        },
    )


def frame(*parts: pl.DataFrame) -> pl.DataFrame:
    return prepare(pl.concat(parts), xnys())


def trending(
    name: str, drift: float, width: float, count: int, *, member: bool = True
) -> pl.DataFrame:
    """A smooth trend with a small oscillation; `ticker` = name."""
    import math

    close = [
        20.0 * math.exp(drift * i) * (1 + 0.03 * math.sin(i / 3 + drift * 100))
        for i in range(count)
    ]
    return bars(
        name,
        close,
        high=[c * (1 + width) for c in close],
        low=[c * (1 - width) for c in close],
        open_=[c * (1 - width / 3) for c in close],
        volume=[3e6] * count,
        in_universe=member,
    ).with_columns(pl.lit(name).alias("ticker"))


def write_market(root: Path, count: int = 300) -> pl.DataFrame:
    """A small market in the layout of DATA_ROOT: base/daily_adj, base/reference/universe and
    base/market/proxies.parquet. Returns the rows written (with in_universe)."""
    import math

    parts = [trending("LEAD", 0.004, 0.03, count)]
    parts += [
        trending(f"S{i:02d}", 0.0003 * i - 0.001, 0.012 + 0.002 * i, count) for i in range(12)
    ]
    parts.append(trending("ETF", 0.004, 0.03, count, member=False))
    rows = pl.concat(parts)
    by_year = rows.with_columns(pl.col("session").dt.year().alias("y"))
    for (year,), part in by_year.partition_by("y", as_dict=True).items():
        daily = root / "base" / "daily_adj" / f"year={year}" / "part.parquet"
        universe = root / "base" / "reference" / "universe" / f"year={year}" / "part.parquet"
        daily.parent.mkdir(parents=True, exist_ok=True)
        universe.parent.mkdir(parents=True, exist_ok=True)
        part.drop("in_universe", "y").with_columns(
            pl.col("close").alias("close_raw")
        ).write_parquet(daily)
        part.filter(pl.col("in_universe")).select(
            "session", "instrument_id", "ticker"
        ).write_parquet(universe)
    spy = bars("SPY", [400.0 * math.exp(0.0005 * i) for i in range(count)]).with_columns(
        pl.lit("SPY").alias("ticker")
    )
    proxies = root / "base" / "market" / "proxies.parquet"
    proxies.parent.mkdir(parents=True, exist_ok=True)
    spy.drop("in_universe").write_parquet(proxies)
    return rows
