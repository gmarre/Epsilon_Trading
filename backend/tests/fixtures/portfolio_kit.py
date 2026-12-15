"""Synthetic inputs of pass C (engine.portfolio), without any disk.

Sessions are real XNYS sessions from 2024-03-04 (J1, a Monday) to 2024-03-08. A candidate
is a filled ACTIONNABLE signal of minute m, filled at the Open of minute m + 1, with both
paths (`tranches` and `single`); unless events are given, each path ends at the close of the
last session at its entry price (`period_end`).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timedelta
from functools import cache
from typing import Any

from noam.core.calendar import TradingCalendar, xnys
from noam.engine.portfolio import (
    Candidate,
    Config,
    Inputs,
    NoteRow,
    PathEvent,
    PathInfo,
    RegimeDay,
    Result,
    simulate,
)
from noam.guards.entry import EntryRules
from noam.settings import REPO_ROOT
from noam.strategy import schema as s
from noam.strategy.blocks import sizing as sz
from noam.strategy.blocks.management import tranche_stops
from noam.strategy.validate import load_strategy

J1 = date(2024, 3, 4)
THIRDS = (1 / 3, 2 / 3, 1.0)
RULES = EntryRules(max_risky=2, max_new=3, macro_events=None, block_event_day=False, earnings=None)


@cache
def calendar() -> TradingCalendar:
    return xnys()


def session(n: int) -> date:
    return calendar().session_offset(J1, n - 1)


def sessions(n: int = 5) -> list[date]:
    return [session(i) for i in range(1, n + 1)]


def at(minute: int, day: int = 1) -> datetime:
    return calendar().session_open(session(day)) + timedelta(minutes=minute)


@cache
def strategy() -> s.Strategy:
    loaded = load_strategy(REPO_ROOT / "strategies" / "_drafts" / "noam_breakout_long_v2")
    assert loaded.ok and loaded.strategy is not None
    return loaded.strategy


def candidate(
    instrument_id: str,
    *,
    minute: int = 4,
    day: int = 1,
    order: int = 0,
    entry: float = 100.0,
    stop: float = 97.0,
    limit: float | None = None,
    next_volume: float | None = 1e6,
    bps: float = 0.0,
    factor: float = 1.0,
    fill: float | None = None,
) -> Candidate:
    signal_id = f"{session(day).isoformat()}:{instrument_id}:{minute}"
    paths = {
        "tranches": PathInfo(
            path_id=f"{signal_id}:tranches",
            layout="tranches",
            entry_price=entry,
            tranche_stops=tuple(tranche_stops(entry, stop, THIRDS)),
            j1_factor=factor,
            slippage_bps=bps,
            fill_price=fill,
        ),
        "single": PathInfo(
            path_id=f"{signal_id}:single",
            layout="single",
            entry_price=entry,
            tranche_stops=(stop,),
            j1_factor=factor,
            slippage_bps=bps,
            fill_price=fill,
        ),
    }
    return Candidate(
        signal_id=signal_id,
        session=session(day),
        instrument_id=instrument_id,
        ticker=instrument_id,
        minute=minute,
        ts=at(minute + 1, day),
        limit=limit if limit is not None else entry,
        stop=stop,
        next_volume=next_volume,
        flagged=False,
        order=order,
        paths=paths,
    )


def event(
    path_id: str,
    seq: int,
    kind: str,
    *,
    tranche: int = 0,
    pct: float | None = None,
    price: float | None = None,
    minute: int = 30,
    day: int = 1,
    scale: float = 1.0,
    stop: float | None = None,
    volume: float | None = None,
) -> PathEvent:
    return PathEvent(
        ts=at(minute, day),
        session=session(day),
        seq=seq,
        kind=kind,
        tranche=tranche,
        pct=pct,
        price=price,
        scale=scale,
        stop=stop,
        volume=volume,
    )


def period_end(path_id: str, price: float, n_sessions: int = 5) -> PathEvent:
    last = session(n_sessions)
    return PathEvent(
        ts=calendar().session_close(last),
        session=last,
        seq=99,
        kind="period_end",
        tranche=0,
        pct=100.0,
        price=price,
        scale=1.0,
        stop=None,
        volume=None,
    )


def config(**overrides: Any) -> Config:
    st = strategy()
    base = Config(
        capital=100_000.0,
        sizing=st.risk.sizing,
        risk=st.risk,
        fractions=THIRDS,
        min_qty=3,
        caps=st.risk.portfolio_caps,
        commission=sz.Commission.flat(1.5),
        min_usd=0.01,
        max_cost_to_risk=0.20,
        participation_pct=1.0,
        sa=None,
        rules=RULES,
    )
    return dataclasses.replace(base, **overrides)


def inputs(
    candidates: Sequence[Candidate],
    *,
    events: Mapping[str, Sequence[PathEvent]] | None = None,
    regime: Mapping[date, RegimeDay] | None = None,
    note: Mapping[tuple[date, int], NoteRow] | None = None,
    marks: Mapping[tuple[date, int | None], Mapping[str, tuple[float | None, float | None]]]
    | None = None,
    macro: Mapping[date, str] | None = None,
    n_sessions: int = 5,
    macro_missing: bool = False,
) -> Inputs:
    by_path: dict[str, list[PathEvent]] = {}
    for c in candidates:
        for info in c.paths.values():
            given = None if events is None else events.get(info.path_id)
            by_path[info.path_id] = (
                list(given)
                if given is not None
                else [period_end(info.path_id, info.entry_price, n_sessions)]
            )
    days = sessions(n_sessions)
    return Inputs(
        candidates=list(candidates),
        events=by_path,
        regime=regime if regime is not None else {d: RegimeDay(0, 3, False, None) for d in days},
        note=note or {},
        marks=marks or {},
        macro=None if macro_missing else (macro if macro is not None else {}),
        earnings=None,
        sessions=days,
    )


def run(candidates: Sequence[Candidate], **given: Any) -> Result:
    """`simulate` on `inputs(...)`; the other keywords override the configuration."""
    names = ("events", "regime", "note", "marks", "macro", "n_sessions", "macro_missing")
    built = inputs(candidates, **{k: given.pop(k) for k in names if k in given})
    return simulate(built, config(**given), calendar())
