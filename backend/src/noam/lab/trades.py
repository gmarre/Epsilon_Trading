"""Simulated trades of the dataset, without any portfolio constraint (D83, ADR 0032).

For each candidate and each pivot (the levels of the strategy, then the resistance lines of
`lab.lines`), three trades at most:

- `sig`: the first signal of the day, whatever ENT-002 and ENT-003 say;
- `ent`: the first filled signal that passes both, the entry the strategy would take;
- `mkt`: the signal of `sig` bought at the market, at the Open of the next minute whatever its
  price. Its size is the one planned for the limit order: when `sig` is filled, both are the
  same trade, and the two differ only on the signals that the limit leaves out.

`sig` and `ent` are filled by the rule of EXE-003 (Open of the next minute within the limit).
All are managed by the rules of the strategy, with the code of passes B and C (`engine.paths`,
`engine.portfolio`).
The size is that of a single trade on a fixed budget, capital x START rate with SA = 1, without
cash, exposure or participation limit and without the cost gate, whose ratio is kept in a
column. R net = net result / (risk at the fill + estimated costs), as in pass C (D75).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Any

import polars as pl

from noam.engine.path_book import signal_key
from noam.engine.paths import ENTRY, Path
from noam.engine.portfolio import (
    Candidate,
    Config,
    PathEvent,
    PathInfo,
    Trade,
    apply_event,
    merge_stop_sales,
    new_trade,
    settle,
)
from noam.engine.signals import FILLED, NOT_FILLED, EntryPlan, session_signals
from noam.lab.columns import ENTERED, FIRST, LINE_PIVOTS, MARKET
from noam.lab.opening import OPENING_MINUTES
from noam.strategy import schema as s
from noam.strategy.blocks import sizing as sz
from noam.strategy.blocks.management import slippage_bps

KEY = ["ticker", "minute"]
FILTERS = ("ENT-002", "ENT-003")


class LabError(ValueError):
    """The strategy or the period cannot feed the dataset."""


def pivot_entries(entry: EntryPlan) -> dict[str, EntryPlan]:
    """The entry of the strategy, once per pivot: its trigger breaks this level. The lines of
    the laboratory (LINE_PIVOTS) are columns of the candidates, like the levels."""
    if len(entry.triggers) != 1 or not isinstance(entry.triggers[0], s.OpeningRangeBreakout):
        raise LabError("jeu de données : un seul déclencheur opening_range_breakout est attendu")
    if not entry.levels:
        raise LabError("jeu de données : aucun pivot (funnel.levels)")
    if tuple(entry.filter_ids) != FILTERS:
        raise LabError(f"jeu de données : les filtres attendus sont {', '.join(FILTERS)}")
    trigger = entry.triggers[0]
    if trigger.or_minutes != OPENING_MINUTES or entry.first_minute < OPENING_MINUTES:
        raise LabError("jeu de données : opening range de 5 minutes et entrée dès 09:35 attendus")
    levels = (*entry.levels, *LINE_PIVOTS)
    return {
        name: replace(
            entry,
            triggers=(trigger.model_copy(update={"above_level": name}),),
            levels=levels,
        )
        for name in levels
    }


def pivot_signals(
    cands: pl.DataFrame, state: pl.DataFrame, entry: EntryPlan, *, session_minutes: int
) -> pl.DataFrame:
    """Signals of one session for one pivot, with their filters, and what the order would
    have given without them (`free_outcome`, `free_limit`, `free_fill`)."""
    signals = session_signals(cands, state, entry, session_minutes=session_minutes)
    if signals.height == 0:
        return signals
    free = session_signals(
        cands, state, replace(entry, filters=(), notes=()), session_minutes=session_minutes
    ).select(
        *KEY,
        pl.col("outcome").alias("free_outcome"),
        pl.col("limit").alias("free_limit"),
        pl.col("fill_price").alias("free_fill"),
    )
    return signals.join(free, on=KEY, how="left").sort(KEY)


def chosen(signals: pl.DataFrame) -> dict[str, pl.DataFrame]:
    """The signals kept per stock: the first one, the first one filled with both filters, and
    the first one at the market."""

    def first(frame: pl.DataFrame) -> pl.DataFrame:
        return frame.unique(subset="ticker", keep="first", maintain_order=True)

    opening = first(signals)
    return {
        FIRST: opening,
        ENTERED: first(signals.filter(pl.col("outcome") == FILLED)),
        MARKET: at_market(opening),
    }


def at_market(signals: pl.DataFrame) -> pl.DataFrame:
    """The same signals without the limit price: filled at the Open of the next minute when it
    has a bar. Without order (stop on the wrong side of the threshold), still no order."""
    ordered = pl.col("free_limit").is_not_null()
    price = pl.when(ordered).then(pl.col("next_open"))
    return signals.with_columns(
        price.alias("free_fill"),
        pl.when(~ordered)
        .then(pl.col("free_outcome"))
        .when(price.is_null())
        .then(pl.lit(NOT_FILLED))
        .otherwise(pl.lit(FILLED))
        .alias("free_outcome"),
    )


@dataclass(frozen=True)
class Request:
    """One trade to simulate: a path (shared between pivots) and its own size."""

    row: tuple[date, str]  # session, instrument_id
    pivot: str
    which: str
    candidate: Candidate
    plan: sz.Plan

    @property
    def path_id(self) -> str:
        return f"{self.candidate.signal_id}:{self.plan.layout}"


def lab_config(config: Config) -> Config:
    """Configuration of pass C without the cost gate nor the participation cap."""
    return replace(config, max_cost_to_risk=math.inf, participation_pct=None)


def budget_of(config: Config) -> float:
    return config.capital * config.sizing.base_pct / 100.0


def plan_alone(limit: float, stop: float, bps: float, config: Config) -> sz.Plan:
    """Largest plan within the fixed budget; one share when the budget allows none."""
    costs = sz.Costs(config.commission, bps, config.min_usd, config.max_cost_to_risk)
    inf = math.inf
    limits = sz.Limits(budget_of(config), inf, inf, inf, inf, None)
    plan = sz.size(limit, stop, config.fractions, config.min_qty, costs, limits)
    if plan.qty:
        return plan
    return sz.plan_for(1, limit, stop, config.fractions, config.min_qty, costs)


def trade_request(
    day: date,
    pivot: str,
    which: str,
    r: Mapping[str, Any],
    ts: datetime,
    slippage: s.SlippageTiers | s.SlippageFixed,
    config: Config,
) -> tuple[Request, dict[str, Any]]:
    """Trade of a signal filled at `ts` (a row of `pivot_signals`), and the row that opens its
    path (`PathBook.open_paths`)."""
    iid, minute = str(r["instrument_id"]), int(r["minute"])
    candidate = Candidate(
        signal_id=signal_key(day, iid, minute),
        session=day,
        instrument_id=iid,
        ticker=str(r["ticker"]),
        minute=minute,
        ts=ts,
        limit=float(r["free_limit"]),
        stop=float(r["stop"]),
        next_volume=None,
        flagged=bool(r["flagged"]),
        order=0,
        paths={},
    )
    bps = slippage_bps(slippage, r["D1.DVOL20"])
    plan = plan_alone(candidate.limit, candidate.stop, bps, config)
    opening = {
        "instrument_id": iid,
        "ticker": r["ticker"],
        "minute": minute,
        "stop": r["stop"],
        "fill_price": r["free_fill"],
        "D1.DVOL20": r["D1.DVOL20"],
        # shared between pivots: the flag of the threshold stays with the signal
        "flagged": bool(r["flag_signal_bar"] or r["flag_stop"]),
        "outcome": FILLED,
        "layouts": [plan.layout],
    }
    return Request((day, iid), pivot, which, candidate, plan), opening


def path_events(path: Path, *, merge: bool) -> list[PathEvent]:
    """Events of a closed path as pass C reads them (D80: equal stops are one order)."""
    events = [
        PathEvent(
            ts=e.ts,
            session=e.session,
            seq=e.seq,
            kind=e.kind,
            tranche=e.tranche,
            pct=e.pct,
            price=e.price,
            scale=e.scale,
            stop=e.stop,
            volume=e.volume,
        )
        for e in path.events
    ]
    return merge_stop_sales(events) if merge else events


def path_info(path: Path) -> PathInfo:
    d = path.summary()
    return PathInfo(
        path_id=d["path_id"],
        layout=d["layout"],
        entry_price=float(d["entry_price"]),
        tranche_stops=tuple(float(x) for x in d["tranche_stops"]),
        j1_factor=float(d["j1_factor"]),
        slippage_bps=float(d["slippage_bps"]),
        fill_price=float(d["fill_price"]),
    )


def open_trade(request: Request, info: PathInfo, config: Config) -> Trade:
    """The trade at its fill, on the fixed budget of the dataset."""
    record: Mapping[str, Any] = {
        "level": "START",
        "rate_pct": config.sizing.base_pct,
        "sa": 1.0,
        "risk_pct": config.sizing.base_pct,
        "budget": budget_of(config),
        "equity": config.capital,
    }
    return new_trade(1, request.candidate, info, request.plan, config, record)


def net_r(
    request: Request, info: PathInfo, events: Sequence[PathEvent], config: Config
) -> float | None:
    """R net of one trade alone, through the trade accounting of pass C."""
    trade = open_trade(request, info, config)
    for e in events:
        if e.kind == ENTRY:
            continue
        apply_event(trade, e, config)
        if trade.qty == 0:
            settle(trade, e)
            return trade.r
    raise AssertionError(f"{info.path_id}: the trade is never closed")


def outcome(
    request: Request, path: Path, info: PathInfo, events: Sequence[PathEvent], config: Config
) -> dict[str, Any]:
    """Trade columns of one request (names of `lab.columns.FIELDS`)."""
    d = path.summary()
    plan = request.plan
    return {
        "cost_to_risk": plan.commissions / plan.risk if plan.risk > 0 else None,
        "flagged": bool(d["flagged"]) or request.candidate.flagged,
        "r_net": net_r(request, info, events, config),
        "mfe_r": d["mfe_r"],
        "mae_r": d["mae_r"],
        "exit_type": d["exit_type"],
        "exit_session": d["exit_session"],
        "days": d["days"],
    }
