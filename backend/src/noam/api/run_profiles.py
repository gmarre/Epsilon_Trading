"""The profiles of a run for the Results and Compare screens (D77, ADR 0026, ADR 0101).

Read-only views of the run folder written by `noam.research.backtest`:

- the reference profile comes from `metrics.json`, `equity.json` and `trades.json`;
- the companion profile (defensive levels, for comparison only) has `metrics_defensive.json`;
  its equity, its trades and its shadow trades are read from the Parquet files of `defensive/`
  and put in the shape of the API contract by the same functions as the reference profile.

The level of each session, the raw fill price and the slippage rate of each trade are only in
the Parquet files.
A profile at constant risk has no level: the ladder is off.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl

from noam.engine.pass_c import CONSTANT, DEFENSIVE
from noam.research import metrics as mx
from noam.research.backtest import trade_items

COMPANION_METRICS = f"metrics_{DEFENSIVE}.json"
FILL_COLUMNS = ("fill_price", "slippage_bps")


def _read(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _frame(path: Path) -> pl.DataFrame:
    return pl.read_parquet(path) if path.is_file() else pl.DataFrame()


def companion_of(folder: Path) -> dict[str, Any] | None:
    """`companion` of the run detail, when the run has a defensive profile alongside."""
    path = folder / COMPANION_METRICS
    return {"profile": DEFENSIVE, **_read(path)} if path.is_file() else None


def reference_profile(folder: Path, strategy: dict[str, Any]) -> str:
    """Profile the verdict is read on: constant risk, unless the ladder of the strategy
    sizes the reference portfolio (`risk.drawdown_ladder.role: reference`, D77)."""
    if (folder / COMPANION_METRICS).is_file():
        return CONSTANT
    ladder = (strategy.get("risk") or {}).get("drawdown_ladder") or {}
    return DEFENSIVE if ladder.get("enabled") else CONSTANT


def _levels(equity: pl.DataFrame) -> dict[date, str]:
    if not {"session", "level"} <= set(equity.columns):
        return {}
    return dict(equity.select("session", "level").iter_rows())


def reference_equity(folder: Path, profile: str) -> list[dict[str, Any]]:
    path = folder / "equity.json"
    points: list[dict[str, Any]] = _read(path)["points"] if path.is_file() else []
    if profile != DEFENSIVE:
        return points
    levels = _levels(_frame(folder / "equity.parquet"))
    return [{**p, "level": levels.get(date.fromisoformat(p["date"]))} for p in points]


def companion_equity(folder: Path, capital: float) -> list[dict[str, Any]]:
    """Equity of the defensive profile, one point per session: drawdown as in the metrics,
    benchmark of the reference profile, level at the close."""
    equity = _frame(folder / DEFENSIVE / "equity.parquet")
    if equity.height == 0:
        return []
    values = [float(v) for v in equity.get_column("equity").to_list()]
    sessions: list[date] = equity.get_column("session").to_list()
    drawdowns = mx.drawdowns([capital, *values])[1:]
    benchmark = {p["date"]: p["benchmark"] for p in reference_equity(folder, CONSTANT)}
    levels = _levels(equity)
    return [
        {
            "date": d,
            "equity": v,
            "drawdown": x,
            "benchmark": benchmark.get(d.isoformat(), capital),
            "level": levels.get(d),
        }
        for d, v, x in zip(sessions, values, drawdowns, strict=True)
    ]


def _with_fill(items: list[dict[str, Any]], trades: pl.DataFrame) -> list[dict[str, Any]]:
    """The items are one per row of `trades`, in the same order (`trade_items`). A run older
    than a column goes without it."""
    columns = [c for c in FILL_COLUMNS if c in trades.columns]
    if not columns or trades.height != len(items):
        return items
    rows = trades.select(columns).iter_rows(named=True)
    return [{**item, **row} for item, row in zip(items, rows, strict=True)]


def reference_trades(
    folder: Path, profile: str, setups: dict[str, str], default_setup: str
) -> list[dict[str, Any]]:
    path = folder / "trades.json"
    items: list[dict[str, Any]] = _read(path)["items"] if path.is_file() else []
    items = _with_fill(items, _frame(folder / "trades.parquet"))
    if profile != DEFENSIVE:
        return items
    shadows = _shadow_items(_frame(folder / "shadows.parquet"), setups, default_setup)
    return _by_entry([*items, *shadows])


def companion_trades(
    folder: Path, setups: dict[str, str], default_setup: str
) -> list[dict[str, Any]]:
    """Trades of the defensive profile, shadow trades (D76) included and marked."""
    trades = _frame(folder / DEFENSIVE / "trades.parquet")
    items = _with_fill(trade_items(trades, setups, default_setup), trades)
    shadows = _shadow_items(_frame(folder / DEFENSIVE / "shadows.parquet"), setups, default_setup)
    return _by_entry([*items, *shadows])


def _by_entry(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """In the order of entry; instants are ISO texts or datetimes depending on the source."""

    def key(item: dict[str, Any]) -> str:
        value = item["entry_time"]
        return value if isinstance(value, str) else value.isoformat().replace("+00:00", "Z")

    return sorted(items, key=key)


def _shadow_items(
    shadows: pl.DataFrame, setups: dict[str, str], default_setup: str
) -> list[dict[str, Any]]:
    """A shadow trade has no capital, so no exit price: its three stops are followed apart,
    and only its result in R is kept (D76, ADR 0025)."""
    if shadows.height == 0:
        return []
    qty = shadows.with_columns(
        pl.lit(0, dtype=pl.Int64).alias("qty"),
        pl.lit(0.0).alias("net"),
        pl.lit(0.0).alias("proceeds"),
    )
    return [
        {**item, "trade_id": f"B{item['trade_id']}", "exit_price": None, "shadow": True}
        for item in trade_items(qty, setups, default_setup)
    ]


def trigger_setups(signals_folder: Path | None) -> dict[str, str]:
    """Trigger type of each signal of pass B, by signal id (`session:instrument:minute`)."""
    path = None if signals_folder is None else signals_folder / "signals.parquet"
    if path is None or not path.is_file():
        return {}
    signals = pl.read_parquet(path)
    if signals.height == 0 or "trigger_type" not in signals.columns:
        return {}
    keyed = signals.select(
        pl.format("{}:{}:{}", pl.col("session").cast(pl.String), "instrument_id", "minute"),
        "trigger_type",
    )
    return dict(keyed.iter_rows())
