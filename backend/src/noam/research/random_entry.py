"""Random entry, the reference of the verdict (D64, D67, ADR 0029).

Same ACTIONNABLE list as the strategy, entry on a day drawn at random in the validity window
of the symbol:

- a window is a block of `valid_sessions` consecutive sessions during which the symbol stays
  a candidate (watchlist of pass A), from its first session as a candidate; a symbol still
  candidate after the block starts a new window;
- one slot of the window (1 to `valid_sessions`) is drawn uniformly, whatever happens later;
  the entry takes place if the symbol is ACTIONNABLE that day, otherwise the window gives no
  entry. Every (symbol, ACTIONNABLE day) has thus the same probability 1 / `valid_sessions`.
  Drawing among the ACTIONNABLE days only would use the future: a symbol that breaks down
  the day after would be drawn more often the day before;
- entry at the Open of the first bar of the entry window (09:35), as an order whose trigger
  is that Open: same limit band for the sizing, same slippage and costs; no bar at that
  minute: no entry;
- stop = E - k x ATR14 of D-1, k = median of (E - stop) / ATR14 of the trades of the run.

The paths of every possible entry are computed once (`build_random_paths`, the loop of pass B
with `random_signals` in place of the triggers) and kept on disk; a draw only replays pass C
on its own candidates. The information variant « first trigger of the drawn day » reuses the
paths of the strategy itself.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from statistics import fmean, median
from typing import Any

import numpy as np
import polars as pl

from noam.core.calendar import TradingCalendar
from noam.engine.funnel import ATR_D1, FunnelPlan
from noam.engine.pass_b import run_pass_b
from noam.engine.path_book import DVOL
from noam.engine.portfolio import Candidate, Config, Inputs, simulate
from noam.engine.signals import FILLED, NO_ORDER, NOT_FILLED, EntryPlan
from noam.research.periods import PeriodUse
from noam.strategy import schema as s
from noam.strategy.blocks import management as mg
from noam.strategy.blocks import orders
from noam.strategy.validate import Loaded

Log = Callable[[str], None]
ATR = f"D1.{ATR_D1}"
RANDOM_TRIGGER = "random_open"
N_DRAWS = 200  # D64
DRAW_STREAM = 1  # sub-stream of the seed (the bootstrap uses others)


def validity(strategy: s.Strategy) -> int:
    """`valid_sessions` of the strategy: the longest of the branches of its union stage."""
    values = [
        b.valid_sessions
        for stage in strategy.funnel.stages
        if isinstance(stage, s.UnionStage)
        for b in stage.branches
    ]
    return max(values) if values else 1


def candidate_windows(log: pl.DataFrame, sessions: Sequence[date], length: int) -> pl.DataFrame:
    """session, instrument_id, window (dense id), slot (0 to length - 1) and actionable of
    each row of the funnel log."""
    index = pl.DataFrame(
        {"session": list(sessions), "_i": list(range(len(sessions)))},
        schema={"session": pl.Date, "_i": pl.Int64},
    )
    key = "instrument_id"
    rows = (
        log.select("session", key, "actionable")
        .join(index, on="session", how="inner")
        .sort(key, "_i")
        .with_columns((pl.col("_i") - pl.col("_i").shift(1).over(key)).alias("_gap"))
        .with_columns(
            pl.when(pl.col("_gap") == 1).then(None).otherwise(pl.col("_i")).alias("_start")
        )
        .with_columns(pl.col("_start").forward_fill().over(key))
        .with_columns((pl.col("_i") - pl.col("_start")).alias("_offset"))
        .with_columns(
            (pl.col("_offset") % length).alias("slot"),
            (pl.col("_i") - pl.col("_offset") % length).alias("_first"),
        )
        .sort("_first", key, "_i")
        .with_columns(pl.struct("_first", key).rle_id().cast(pl.Int64).alias("window"))
    )
    return rows.select("session", key, "window", "slot", "actionable")


def draw_days(windows: pl.DataFrame, length: int, seed: int, draw: int) -> set[tuple[date, str]]:
    """(session, instrument_id) of the entries of a draw."""
    if windows.height == 0:
        return set()
    count = int(windows.get_column("window").max()) + 1  # pyright: ignore[reportArgumentType, reportOperatorIssue]
    slots = np.random.default_rng([seed, DRAW_STREAM, draw]).integers(0, length, size=count)
    chosen = slots[windows.get_column("window").to_numpy()] == windows.get_column("slot").to_numpy()
    rows = windows.filter(pl.Series(chosen) & pl.col("actionable"))
    return {(d, iid) for d, iid in rows.select("session", "instrument_id").iter_rows()}


def stop_distance_atr(trades: pl.DataFrame, signals: pl.DataFrame) -> float:
    """k of D67: median of (E - initial stop) / ATR14 of D-1 over the trades of the run."""
    atr = signals.select(
        pl.format("{}:{}:{}", pl.col("session").cast(pl.String), "instrument_id", "minute").alias(
            "signal_id"
        ),
        pl.col(ATR).alias("_atr"),
    )
    values = (
        trades.join(atr, on="signal_id", how="left")
        .select(((pl.col("entry_price") - pl.col("initial_stop")) / pl.col("_atr")).alias("k"))
        .get_column("k")
        .drop_nulls()
        .to_list()
    )
    if not values:
        raise ValueError("aucun trade : distance médiane entrée-stop (D67) indéfinie")
    return float(median(values))


def random_signals(
    cands: pl.DataFrame, state: pl.DataFrame, entry: EntryPlan, strategy: s.Strategy, k: float
) -> pl.DataFrame:
    """One signal per candidate, in the columns of `session_signals` read by the paths and by
    pass C: filled at the Open of the first bar of the entry window."""
    if entry.direction != "long":
        raise ValueError("entrée au hasard : stratégies long seulement (passe C)")
    fill_minute = entry.first_minute
    slippage = strategy.execution.slippage
    bars = {
        r["ticker"]: r
        for r in state.filter(pl.col("minute") == fill_minute)
        .select("ticker", "open", "volume", "flagged")
        .iter_rows(named=True)
    }
    rows: list[dict[str, Any]] = []
    for c in cands.iter_rows(named=True):
        bar = bars.get(c["ticker"])
        out: dict[str, Any] = {
            "minute": fill_minute - 1,
            "trigger_type": RANDOM_TRIGGER,
            "threshold": None,
            "stop": None,
            "limit": None,
            "next_open": None,
            "next_volume": None,
            "fill_price": None,
            "flagged": False,
            "outcome": NOT_FILLED,
        }
        atr = c.get(ATR)
        if bar is not None and bar["open"] is not None:
            opened = float(bar["open"])
            out |= {"threshold": opened, "next_open": opened, "outcome": NO_ORDER}
            out["next_volume"] = None if bar["volume"] is None else float(bar["volume"])
            out["flagged"] = bool(bar["flagged"])
            if atr is not None:
                dvol = c.get(DVOL)
                bps = mg.slippage_bps(slippage, None if dvol is None else float(dvol))
                e = mg.ceil_tick(opened + max(slippage.min_usd, opened * bps / 1e4))
                stop = mg.floor_tick(e - k * float(atr))
                order = (
                    orders.Order(opened)
                    if entry.market
                    else orders.entry_order(entry.direction, opened, stop, entry.band)
                )
                if 0 < stop < opened and order.limit is not None:
                    out |= {
                        "stop": stop,
                        "limit": round(order.limit, 6),
                        "fill_price": opened,
                        "outcome": FILLED,
                    }
        rows.append(out)
    schema = {
        "minute": pl.Int32,
        "trigger_type": pl.String,
        "threshold": pl.Float64,
        "stop": pl.Float64,
        "limit": pl.Float64,
        "next_open": pl.Float64,
        "next_volume": pl.Float64,
        "fill_price": pl.Float64,
        "flagged": pl.Boolean,
        "outcome": pl.String,
    }
    return pl.concat([cands, pl.DataFrame(rows, schema=schema)], how="horizontal")


def random_dir(data_root: Path, loaded: Loaded, start: date, end: date, k: float) -> Path:
    assert loaded.strategy is not None
    name = f"{start.isoformat()}_{end.isoformat()}_{loaded.content_hash[:12]}_k{k:.6f}"
    return data_root / "runs" / "random_entry" / loaded.strategy.meta.id / name


def build_random_paths(
    data_root: Path,
    loaded: Loaded,
    plan: FunnelPlan,
    entry: EntryPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    k: float,
    out: Path,
    *,
    log: Log = print,
) -> None:
    """Paths of the entry at 09:35 of every (symbol, ACTIONNABLE day), as a pass B folder."""
    strategy = loaded.strategy
    assert strategy is not None

    def source(cands: pl.DataFrame, state: pl.DataFrame) -> pl.DataFrame:
        return random_signals(cands, state, entry, strategy, k)

    run_pass_b(
        data_root,
        loaded,
        plan,
        entry,
        calendar,
        start,
        end,
        use,
        ghosts=False,
        log=log,
        out=out,
        source=source,
        manifest_extra={"kind": "random_entry", "k_atr": k, "fill_minute": entry.first_minute},
    )


@dataclass(frozen=True)
class Draw:
    draw: int
    entries: int  # candidates of the draw, filled
    trades: int
    expectancy_r: float  # 0 when the draw takes no trade


def run_draws(
    inputs: Inputs,
    windows: pl.DataFrame,
    length: int,
    config: Config,
    calendar: TradingCalendar,
    *,
    seed: int,
    draws: int = N_DRAWS,
    log: Log = print,
    label: str = "Entrée au hasard",
) -> list[Draw]:
    """Pass C on each draw. A (symbol, day) keeps its first candidate of the day only: the
    single entry at 09:35, or the first filled trigger of the strategy (variant)."""
    first: dict[tuple[date, str], Candidate] = {}
    for c in inputs.candidates:  # sorted by instant
        first.setdefault((c.session, c.instrument_id), c)
    ordered = sorted(first.values(), key=lambda c: c.order)
    out: list[Draw] = []
    for i in range(draws):
        days = draw_days(windows, length, seed, i)
        chosen = [c for c in ordered if (c.session, c.instrument_id) in days]
        result = simulate(replace(inputs, candidates=chosen), config, calendar)
        rs = [float(t["r"]) for t in result.trades if t["r"] is not None]
        out.append(Draw(i, len(chosen), len(result.trades), fmean(rs) if rs else 0.0))
        if (i + 1) % 50 == 0:
            log(f"  {label} : {i + 1} / {draws} tirages")
    return out
