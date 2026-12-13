"""Small synthetic daily frames for the features tests (no DATA_ROOT)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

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
