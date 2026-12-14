"""Entry triggers and initial stops (STRATEGY_TEMPLATE section 5, SPEC ENT, D68).

Pure functions shared by the backtest (pass B) and the live runtime.

**Threshold.** Each trigger gives, per candidate and session, one threshold T and the first
minute it is active:

- `opening_range_breakout`: T = max(OR high, level) + buffer, from the end of the opening
  range (D68: ENT-005, ENT-006 and ENT-007 in a single threshold). On a session that gaps
  against the trade (open strictly below the previous close for a long), `against_gap`
  keeps the opening range, falls back to the level alone (`level_only`: T = level + buffer,
  still from the end of the opening range) or skips the session;
- `level_breakout` / `daily_level_break` (above): T = level + buffer, from `after_minutes`;
- the breakdowns mirror them (min, below, minus the buffer).

An unknown input (no opening-range bar, no level) gives no threshold. T is a price: it is
rounded to the tick away from the market (up for a break above).

**Fresh cross.** A trigger fires in bar m when the bar reaches T (High >= T above, Low <= T
below) while armed. It is armed when the previous bar closed on the other side of T (the
official open for the first bar of the day); after a signal, accepted or not, a new one needs
a close back on the other side then a new cross, never a catch-up (D68). Without
`require_fresh_cross`, the first bar of the window is armed whatever the previous close.
This rule reduces to: armed in m iff the previous close is strictly on the other side of T.

**Window.** Bars starting from max(`first_minute`, activation) and strictly before
`last_minute_before_close` minutes ahead of the close (MAR-003: 15:30, or 12:30 on an early
close). Several triggers: one signal per bar and symbol, the first trigger of the list wins.

**Initial stop** (estimated at the signal, ENT-008): `lod` = low of the day known at the
signal minus the buffer, `hod` its mirror, `atr_multiple` = T -/+ multiple x ATR of D-1,
`swing_low` / `swing_high` = a level -/+ buffer, `expression` = an intraday expression.
Rounded to the tick away from the entry.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

import polars as pl

from noam.strategy import schema as s

TICK = 0.01  # US stocks quoted at or above 1 USD (Reg NMS rule 612)
EPS = 1e-9

Side = Literal["above", "below"]
Direction = Literal["long", "short"]
TriggerSpec = (
    s.OpeningRangeBreakout
    | s.OpeningRangeBreakdown
    | s.LevelBreakout
    | s.LevelBreakdown
    | s.DailyLevelBreak
)
INTRADAY_TRIGGERS = (
    "opening_range_breakout",
    "opening_range_breakdown",
    "level_breakout",
    "level_breakdown",
    "daily_level_break",
)


def to_tick(price: float, way: Literal["up", "down"], tick: float = TICK) -> float:
    """Round a price to the tick, up or down (prices equal to a tick on paper stay)."""
    steps = price / tick
    n = math.ceil(steps - EPS) if way == "up" else math.floor(steps + EPS)
    return round(n * tick, 10)


@dataclass(frozen=True)
class Threshold:
    value: float
    activation: int  # first minute of the session the trigger may fire
    side: Side
    fresh: bool
    from_opening_range: bool  # T is the opening-range extreme (flag D63 if that bar is)


def side_of(trigger: TriggerSpec) -> Side:
    match trigger:
        case s.OpeningRangeBreakout() | s.LevelBreakout():
            return "above"
        case s.OpeningRangeBreakdown() | s.LevelBreakdown():
            return "below"
        case s.DailyLevelBreak(side=side):
            return side


def or_minutes(trigger: TriggerSpec) -> int | None:
    if isinstance(trigger, s.OpeningRangeBreakout | s.OpeningRangeBreakdown):
        return trigger.or_minutes
    return None


def threshold(
    trigger: TriggerSpec,
    *,
    or_high: float | None,
    or_low: float | None,
    levels: Mapping[str, float | None],
    gap_pct: float | None,
    tick: float = TICK,
) -> Threshold | None:
    """Threshold of one candidate on one session, or None (no trigger that session)."""
    side = side_of(trigger)
    buffer = trigger.buffer_ticks * tick
    way: Literal["up", "down"] = "up" if side == "above" else "down"

    def make(value: float, activation: int, fresh: bool, from_or: bool) -> Threshold:
        shifted = value + buffer if side == "above" else value - buffer
        return Threshold(to_tick(shifted, way, tick), activation, side, fresh, from_or)

    match trigger:
        case s.OpeningRangeBreakout() | s.OpeningRangeBreakdown():
            name = (
                trigger.above_level
                if isinstance(trigger, s.OpeningRangeBreakout)
                else trigger.below_level
            )
            level = None if name is None else levels.get(name)
            if name is not None and level is None:
                return None
            against = gap_pct is not None and (gap_pct < 0 if side == "above" else gap_pct > 0)
            if against and trigger.against_gap == "skip":
                return None
            if against and trigger.against_gap == "level_only":
                assert level is not None
                return make(level, trigger.or_minutes, True, False)
            extreme = or_high if side == "above" else or_low
            if extreme is None:
                return None
            if level is None:
                return make(extreme, trigger.or_minutes, True, True)
            if side == "above":
                return make(max(extreme, level), trigger.or_minutes, True, extreme >= level)
            return make(min(extreme, level), trigger.or_minutes, True, extreme <= level)
        case s.LevelBreakout() | s.LevelBreakdown() | s.DailyLevelBreak():
            level = levels.get(trigger.level)
            if level is None:
                return None
            return make(level, trigger.after_minutes, trigger.require_fresh_cross, False)


def signal_expr(first_minute: int, end_minute: int, key: str | Sequence[str] = "key") -> pl.Expr:
    """Signal of a bar. Columns: minute, high, low, prev_close, threshold, activation,
    side ("above" / "below"), fresh, and `key` (one value per candidate and trigger).

    `end_minute`: bars start strictly before it."""
    keys = [key] if isinstance(key, str) else list(key)
    start = pl.max_horizontal(pl.lit(first_minute), pl.col("activation"))
    in_window = (pl.col("minute") >= start) & (pl.col("minute") < end_minute)
    above = pl.col("side") == "above"
    t = pl.col("threshold")
    reached = pl.when(above).then(pl.col("high") >= t).otherwise(pl.col("low") <= t)
    other_side = (
        pl.when(above).then(pl.col("prev_close") < t).otherwise(pl.col("prev_close") > t)
    ).fill_null(False)
    first_bar = pl.col("minute") == pl.col("minute").filter(in_window).min().over(keys)
    armed = other_side | (~pl.col("fresh") & first_bar)
    return (in_window & reached & armed).fill_null(False)


def stop_expr(stop: s.InitialStop, direction: Direction, tick: float = TICK) -> pl.Expr | None:
    """Initial stop of a signal (columns price, lod, hod, D1.<ATR>, <level>), unrounded;
    None for an expression stop (compiled by the caller)."""
    match stop:
        case s.StopLod(buffer_ticks=b):
            return pl.col("lod") - b * tick
        case s.StopHod(buffer_ticks=b):
            return pl.col("hod") + b * tick
        case s.StopAtrMultiple(atr=atr, multiple=k):
            width = k * pl.col(f"D1.{atr.strip().upper()}")
            return pl.col("price") - width if direction == "long" else pl.col("price") + width
        case s.StopSwingLow(level=name, buffer_ticks=b):
            return pl.col(name) - b * tick
        case s.StopSwingHigh(level=name, buffer_ticks=b):
            return pl.col(name) + b * tick
        case s.StopExpression():
            return None


def round_stop(stop: pl.Expr, direction: Direction, tick: float = TICK) -> pl.Expr:
    """A long stop is rounded down to the tick, a short stop up."""
    steps = stop / tick
    n = (steps + EPS).floor() if direction == "long" else (steps - EPS).ceil()
    return (n * tick).round(10)
