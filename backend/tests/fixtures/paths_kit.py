"""Synthetic sessions and minute bars for the path engine (engine.paths).

A trade starts with a signal at 09:34 (minute 4) filled at the Open of 09:35 (minute 5).
Bars are given as (minute, open, high, low, close); sessions are real XNYS sessions from
2024-03-04 (a Monday), so that J4 is 2024-03-07.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from functools import cache

from noam.core.calendar import TradingCalendar, xnys
from noam.engine.paths import (
    SELL_KINDS,
    Bars,
    Day,
    ManagementPlan,
    Path,
    Signal,
    bars_from_arrays,
    compile_management,
)
from noam.guards.earnings import hold_rule
from noam.settings import REPO_ROOT
from noam.strategy import schema as s
from noam.strategy.hard_rules import load_hard_rules
from noam.strategy.validate import load_strategy

J1 = date(2024, 3, 4)
Row = tuple[int, float, float, float, float]  # minute, open, high, low, close
NO_SLIPPAGE = s.SlippageFixed(model="fixed_bps", bps=0, min_usd=0)


@cache
def calendar() -> TradingCalendar:
    return xnys()


def session(n: int) -> date:
    """Session J`n` (J1 = 2024-03-04)."""
    return calendar().session_offset(J1, n - 1)


def _plan(folder: str) -> ManagementPlan:
    loaded = load_strategy(REPO_ROOT / "strategies" / folder)
    assert loaded.ok and loaded.strategy is not None
    plan = compile_management(loaded.strategy, hold_rule(load_hard_rules()))
    return dataclasses.replace(plan, slippage=NO_SLIPPAGE)


@cache
def noam_plan() -> ManagementPlan:
    """Management of the V2 of Noam (draft: the SPEC rules before D79 and D80), HR-05 of
    config/hard_rules.yaml, no slippage."""
    return _plan("_drafts/noam_breakout_long_v2")


@cache
def plan_version() -> ManagementPlan:
    """Management of the version faithful to the plan of Noam (D79, D80)."""
    return _plan("noam_breakout_long")


def with_rules(plan: ManagementPlan, rules: Sequence[s.ManagementRule]) -> ManagementPlan:
    return dataclasses.replace(plan, rules=tuple(rules))


def signal(
    fill: float = 100.0,
    stop: float = 97.0,
    *,
    factor: float = 1.0,
    dollar_volume: float | None = 50e6,
    minute: int = 4,
) -> Signal:
    return Signal(
        path_id="t",
        session=J1,
        minute=minute,
        fill=fill,
        stop=stop,
        factor=factor,
        dollar_volume=dollar_volume,
        flagged=False,
    )


def day(
    n: int,
    *,
    factor: float = 1.0,
    open_: float | None = None,
    close: float | None = None,
    previous: Mapping[str, float | None] | None = None,
    at_close: Mapping[str, bool | None] | None = None,
    earnings_review: bool = False,
    last: bool = False,
) -> Day:
    d = session(n)
    cal = calendar()
    return Day(
        session=d,
        open_ts=cal.session_open(d),
        close_ts=cal.session_close(d),
        minutes=cal.session_minutes(d),
        factor=factor,
        open=open_,
        close=close,
        previous=dict(previous or {}),
        at_close=dict(at_close or {}),
        earnings_review=earnings_review,
        last=last,
    )


def bars(n: int, rows: Sequence[Row], flagged: Sequence[int] = ()) -> Bars:
    """Bars of session J`n`; `flagged`: minutes of bars corrected or exempt (D63)."""
    start = calendar().session_open(session(n))
    return bars_from_arrays(
        [r[0] for r in rows],
        [start + timedelta(minutes=r[0]) for r in rows],
        [r[1] for r in rows],
        [r[2] for r in rows],
        [r[3] for r in rows],
        [r[4] for r in rows],
        [r[0] in set(flagged) for r in rows],
    )


def flat(minutes: range, price: float) -> list[Row]:
    return [(m, price, price, price, price) for m in minutes]


def run(
    plan: ManagementPlan,
    sig: Signal,
    layout: s.Layout,
    days: Sequence[tuple[Day, Bars | None]],
) -> Path:
    path = Path(plan, sig, layout)
    path.start(calendar().session_open(sig.session))
    for number, (d, b) in enumerate(days, start=1):
        path.run_day(d, b, day_number=number)
    # the reference mode (P1-12) gives the same path bar by bar, without skipping any bar
    step = Path(plan, sig, layout)
    step.start(calendar().session_open(sig.session))
    for number, (d, b) in enumerate(days, start=1):
        first = float(b.open[0]) if b is not None and len(b) else None
        if not step.begin_day(d, first, day_number=number):
            continue
        for k in range(len(b) if b is not None else 0):
            assert b is not None
            step.on_bar(d, b, k)
        step.end_day(d)
    assert step.events == path.events
    assert step.summary() == path.summary()
    return path


def sells(path: Path) -> list[tuple[str, int, float | None, float | None]]:
    """(kind, tranche, pct, price) of the sales of a path."""
    return [(e.kind, e.tranche, e.pct, e.price) for e in path.events if e.kind in SELL_KINDS]


def stops_of(path: Path) -> list[float]:
    return [round(x, 6) for x in path.stops]
