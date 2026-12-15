"""Pass B, part 2: the path of each filled signal until its exit (P1-10).

A path is independent of the portfolio: it holds no quantity. It is a list of timed events
(stops, partial sales in % of the remaining shares, exits, stop moves) that pass C turns
into integer quantities (largest remainder, MM-006, TG-003). Each filled signal gets one
path per tranche layout: `tranches` (one stop per tranche, MM-006) and `single` (one final
stop, under `risk.tranches.min_qty_for_tranches` shares).

Prices of a path are at the scale of J1 (the session of the fill): a bar of session t is
multiplied by F(t) / F(J1), F being the split factor of base/daily_adj (adjusted = raw x F);
`scale` gives that ratio, the factor of the quantities after a split. A short is simulated
on negated prices (the rules then read as for a long) and its prices negated back.

Conventions (SPEC TG-001 to TG-006, EXE-001, EXE-003, EXE-005, D71, D73, owner choices of
the P1-10 plan):

- E = Open of the fill minute + slippage x 1 of the DVOL20 tier (rounded up to the cent);
  R_prix = E - initial stop; BE = E; tranche stops E - f x D rounded down to the tick;
  levels in R rounded up to the tick;
- each minute bar, in the order of EXE-005: actions decided at its Open (HR-05 review, J4
  review), stops (fill at the stop, or at the Open when the bar opens through it), then
  profit taking (limit orders: filled at the level when the high exceeds it by
  `through_ticks` ticks, or at the Open when the bar opens that far above it; never in a bar
  that hit a stop: adverse case), then thresholds (touched by the high) whose stop moves,
  like every stop move, take effect from the next bar;
- a stop raised at or above the current price sells at that price (EXE-001);
- the software stop of `opening_range_stop` (D80) is set at the first bar after the opening
  range and holds until the close, over the stops in place, which do not move;
- at a close: exit conditions (next Open or that close), end of the run period (exit at the
  official close, `period_end`; no data beyond the end is read).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from noam.guards.earnings import EarningsHold, holds
from noam.strategy import schema as s
from noam.strategy.blocks import management as mg
from noam.strategy.registry import MODELS, REGISTRY, Registry

Direction = Literal["long", "short"]
FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]
IntArray = npt.NDArray[np.int64]

# event kinds
ENTRY = "entry"
STOP_INITIAL = "stop_initial"  # a stop never moved
STOP_BE = "stop_be"  # a stop moved to break-even
STOP_TRAILING = "stop_trailing"  # a stop raised by trailing_atr
STOP_DAY_LOW = "stop_day_low"  # a stop raised to the low of the review session (D79)
STOP_OPENING_RANGE = "stop_opening_range"  # software stop under the opening range (D80)
TARGET_R = "target_r"  # partial_at_R
EXTENSION = "extension"  # partial_at_extension
REVIEW_PARTIAL = "review_partial"  # review_on_day, partial sale
REVIEW_EXIT = "review_exit"  # review_on_day, exit (« J4 temps »)
CLOSE_EXIT = "close_exit"  # exit_on_close_condition (TG-006)
TIME_EXIT = "time_exit"
EARNINGS_EXIT = "earnings_exit"  # HR-05
EARNINGS_HOLD = "earnings_hold"  # HR-05 review passed (information)
PERIOD_END = "period_end"
DATA_END = "data_end"
STOP_MOVE = "stop_move"
SOFT_STOP = "soft_stop"  # software stop set for the rest of the session (information)
FREE = "free"  # every remaining stop at or above the entry (HR-01)

SELL_KINDS = frozenset(
    {
        STOP_INITIAL,
        STOP_BE,
        STOP_TRAILING,
        STOP_DAY_LOW,
        STOP_OPENING_RANGE,
        TARGET_R,
        EXTENSION,
        REVIEW_PARTIAL,
        REVIEW_EXIT,
        CLOSE_EXIT,
        TIME_EXIT,
        EARNINGS_EXIT,
        PERIOD_END,
        DATA_END,
    }
)
ONE_MINUTE = timedelta(minutes=1)


@dataclass(frozen=True)
class ManagementPlan:
    direction: Direction
    fractions: tuple[float, ...]  # tranche stops, fractions of D (MM-006)
    layouts: tuple[s.Layout, ...]
    rules: tuple[s.ManagementRule, ...]
    slippage: s.SlippageTiers | s.SlippageFixed
    hold: EarningsHold | None  # HR-05, None when disabled
    # daily inputs: column name -> expression text (values of D-1, or of the close for the
    # exit conditions); see `daily_columns`
    previous: Mapping[str, str] = field(default_factory=dict[str, str])
    at_close: Mapping[str, str] = field(default_factory=dict[str, str])


ADR_COLUMN = "ADR20"


def compile_management(strategy: s.Strategy, hold: EarningsHold | None) -> ManagementPlan:
    rules = tuple(strategy.management.rules)
    previous: dict[str, str] = {}
    at_close: dict[str, str] = {}
    for i, rule in enumerate(rules):
        if isinstance(rule, s.PartialAtExtension):
            previous[rule.average] = rule.average
            previous[rule.atr] = rule.atr
        elif isinstance(rule, s.TrailingAtr):
            previous[rule.atr] = rule.atr
        elif isinstance(rule, s.ExitOnCloseCondition | s.OpeningRangeStop):
            at_close[f"exit_{i}"] = rule.expression
    if hold is not None and hold.enabled:
        previous[ADR_COLUMN] = ADR_COLUMN
    fractions = tuple(strategy.risk.tranches.stops)
    layouts: tuple[s.Layout, ...] = ("tranches", "single") if len(fractions) > 1 else ("single",)
    return ManagementPlan(
        direction=strategy.meta.direction,
        fractions=fractions,
        layouts=layouts,
        rules=rules,
        slippage=strategy.execution.slippage,
        hold=hold if hold is not None and hold.enabled else None,
        previous=previous,
        at_close=at_close,
    )


@dataclass(frozen=True)
class Bars:
    """Regular minute bars of one session for one symbol, at the scale of the session."""

    minute: IntArray
    ts: list[datetime]
    open: FloatArray
    high: FloatArray
    low: FloatArray
    close: FloatArray
    flagged: BoolArray  # corrected by the bad-tick filter or exempt from it (D63)
    volume: FloatArray  # shares traded in the bar (raw), NaN when unknown

    def __len__(self) -> int:
        return len(self.minute)


@dataclass(frozen=True)
class Day:
    """What a path knows of one session of its instrument (daily base, adjusted)."""

    session: date
    open_ts: datetime
    close_ts: datetime
    minutes: int  # length of the session
    factor: float  # F(t)
    open: float | None  # official open, adjusted
    close: float | None  # official close, adjusted
    previous: Mapping[str, float | None]  # values of D-1, adjusted
    at_close: Mapping[str, bool | None]  # exit conditions at the close of t
    earnings_review: bool  # HR-05 review session
    last: bool  # end of the run period


@dataclass(frozen=True)
class Signal:
    path_id: str
    session: date
    minute: int  # minute of the signal; the fill is at the Open of minute + 1
    fill: float  # raw Open of the fill minute
    stop: float  # initial stop, raw at J1
    factor: float  # F(J1)
    dollar_volume: float | None  # DVOL20 of D-1 (slippage tier)
    flagged: bool  # entry flagged by D63 (threshold, signal bar or stop)


@dataclass
class Event:
    seq: int
    ts: datetime
    session: date
    day: int
    kind: str
    tranche: int  # 1..n, 0 = the whole position
    pct: float | None  # % of the remaining shares (of the tranche, or of the position)
    price: float | None
    order: str | None  # stop | limit | market | open | close | software
    scale: float
    stop: float | None = None  # stop_move: the new stop; stop sale: the stop hit
    flagged: bool = False
    detail: str = ""
    volume: float | None = None  # shares of the bar of a stop, limit or market order (raw)


class Path:
    """State of one trade of one layout, advanced session by session (`run_day`)."""

    def __init__(self, plan: ManagementPlan, signal: Signal, layout: s.Layout) -> None:
        self.plan = plan
        self.signal = signal
        self.layout: s.Layout = layout
        self.sign = 1.0 if plan.direction == "long" else -1.0
        self.bps = mg.slippage_bps(plan.slippage, signal.dollar_volume)
        fill = self.sign * signal.fill
        self.entry = mg.ceil_tick(fill + max(plan.slippage.min_usd, abs(fill) * self.bps / 1e4))
        initial = self.sign * signal.stop
        self.initial_stop = initial
        self.r_price = self.entry - initial
        self.valid = self.r_price > 0
        self.be = self.entry  # already on the tick
        if layout == "tranches":
            stops = (
                mg.tranche_stops(self.entry, initial, plan.fractions)
                if self.valid
                else [initial for _ in plan.fractions]
            )
        else:
            stops = [initial]
        self.stops = stops
        self.active = [True] * len(stops)
        self.origin = [STOP_INITIAL] * len(stops)
        self.weights = _weights(len(stops))
        self.remaining = 1.0
        self.events: list[Event] = []
        self.day = 0
        self.closed = False
        self.stopped = False
        self.free_ts: datetime | None = None
        self.exit_ts: datetime | None = None
        self.exit_session: date | None = None
        self.exit_type: str | None = None
        self.flagged = signal.flagged
        self.lowest = self.entry
        self.highest = self.entry
        self.trail_high = self.entry
        self.last_close: float | None = None
        self.last_ts: datetime | None = None
        self.scale = 1.0
        self.pending_exit: tuple[str, str] | None = None  # (kind, detail) at the next Open
        self.done: set[int] = set()  # rules already applied (once)
        self.fired: set[str] = set()  # rule types executed at least once (`after`)
        self.consumed: set[tuple[int, float]] = set()  # extension levels
        self.first_touch: dict[float, int] = {}  # R multiple -> first day touched
        self.earnings_reviews = 0
        self.earnings_held = False
        self.review_minute: int | None = None
        self.ext_prices: dict[tuple[int, float], float | None] = {}
        self.trail_atr: dict[int, float | None] = {}
        self.bar_volume: float | None = None  # volume of the bar being run (events)
        self.day_low: float | None = None  # low of the session known so far
        self.follow: set[int] = set()  # opening_range_stop rules armed at the last close
        self.waiting: set[int] = set()  # those whose opening range is not over today
        self.soft: float | None = None  # software stop of the session
        self.follow_days = 0  # sessions started with such a rule armed
        self.soft_stops = 0  # sessions where the software stop was above the stops in place

    # --- helpers --------------------------------------------------------------------------

    def _out(self, price: float | None) -> float | None:
        """Price of the long space back to the trade's direction."""
        return None if price is None else round(self.sign * price, 6)

    def _event(
        self,
        ts: datetime,
        session: date,
        kind: str,
        *,
        tranche: int = 0,
        pct: float | None = None,
        price: float | None = None,
        order: str | None = None,
        stop: float | None = None,
        flagged: bool = False,
        detail: str = "",
    ) -> None:
        self.events.append(
            Event(
                seq=len(self.events),
                ts=ts,
                session=session,
                day=self.day,
                kind=kind,
                tranche=tranche,
                pct=pct,
                price=self._out(price),
                order=order,
                scale=self.scale,
                stop=self._out(stop),
                flagged=flagged,
                detail=detail,
                volume=self.bar_volume if kind in SELL_KINDS else None,
            )
        )
        if flagged:
            self.flagged = True

    def _gain_r(self, price: float) -> float:
        return (price - self.entry) / self.r_price

    def _close(self, ts: datetime, session: date, kind: str) -> None:
        self.closed = True
        self.exit_ts = ts
        self.exit_session = session
        self.exit_type = kind
        self.remaining = 0.0

    def _sell_tranche(
        self, k: int, price: float, ts: datetime, session: date, kind: str, *, flagged: bool
    ) -> None:
        self.weights[k] = 0.0
        self.active[k] = False
        self.stopped = True
        self.fired.add("stop")
        self._event(
            ts,
            session,
            kind,
            tranche=k + 1,
            pct=100.0,
            price=price,
            order="stop",
            stop=self.stops[k],
            flagged=flagged,
        )
        self.remaining = sum(self.weights)
        if not any(self.active):
            self._close(ts, session, kind)

    def _partial(
        self,
        pct: float,
        price: float,
        ts: datetime,
        session: date,
        kind: str,
        order: str,
        *,
        flagged: bool = False,
        detail: str = "",
    ) -> None:
        part = pct / 100.0
        for k in range(len(self.weights)):
            self.weights[k] *= 1.0 - part
        self.remaining = sum(self.weights)
        self._event(
            ts, session, kind, pct=pct, price=price, order=order, flagged=flagged, detail=detail
        )

    def _exit_all(
        self,
        price: float,
        ts: datetime,
        session: date,
        kind: str,
        order: str,
        detail: str = "",
        *,
        stop: float | None = None,
        flagged: bool = False,
    ) -> None:
        self.weights = [0.0] * len(self.weights)
        self.active = [False] * len(self.active)
        self._event(
            ts,
            session,
            kind,
            pct=100.0,
            price=price,
            order=order,
            stop=stop,
            flagged=flagged,
            detail=detail,
        )
        self._close(ts, session, kind)

    def _move(self, k: int, level: float, origin: str) -> bool:
        if not self.active[k] or level <= self.stops[k] + 1e-12:
            return False
        self.stops[k] = level
        self.origin[k] = origin
        return True

    def _apply_moves(
        self, moves: Mapping[int, tuple[float, str]], ts: datetime, session: date
    ) -> None:
        for k in sorted(moves):
            level, origin = moves[k]
            if self._move(k, level, origin):
                self._event(ts, session, STOP_MOVE, tranche=k + 1, stop=level, detail=origin)
        self._check_free(ts, session)

    def _check_free(self, ts: datetime, session: date) -> None:
        if self.free_ts is not None or self.closed:
            return
        if all(st >= self.entry - 1e-9 for st, a in zip(self.stops, self.active, strict=True) if a):
            self.free_ts = ts
            self._event(ts, session, FREE)

    def _touch(self, multiple: float, day: int) -> None:
        self.first_touch.setdefault(multiple, day)

    # --- the session ----------------------------------------------------------------------

    def start(self, open_ts: datetime) -> None:
        """Entry event at the Open of the fill minute (J1)."""
        self.day = 1
        ts = open_ts + (self.signal.minute + 1) * ONE_MINUTE
        self._event(
            ts,
            self.signal.session,
            ENTRY,
            pct=100.0,
            price=self.entry,
            order="limit",
            flagged=self.signal.flagged,
            detail=f"{self.bps:g} pb",
        )
        if not self.valid:  # filled through the stop: out at once (EXE-001)
            fill = self.sign * self.signal.fill
            self._exit_all(fill, ts, self.signal.session, STOP_INITIAL, "stop")
            return
        self._check_free(ts, self.signal.session)

    def run_day(self, day: Day, bars: Bars | None, *, day_number: int) -> None:
        """Advance the path through one session (J`day_number`)."""
        first = float(bars.open[0]) if bars is not None and len(bars) else None
        if not self.begin_day(day, first, day_number=day_number):
            return
        if bars is not None and len(bars):
            self.run_bars(day, bars)
        self.end_day(day)

    def run_bars(self, day: Day, bars: Bars) -> None:
        """Every bar of the session at once, skipping those where nothing can happen."""
        if not self.closed:
            self._run_bars(day, bars, self.scale)

    # The same session bar by bar (reference mode, P1-12): `begin_day`, `on_bar` for each
    # bar as it arrives, `end_day`. Equivalent to `run_day`, which only skips the bars where
    # nothing can happen.

    def begin_day(self, day: Day, first_open: float | None, *, day_number: int) -> bool:
        """Open of J`day_number`: an exit decided the day before is sold at the official Open
        (else `first_open`, raw Open of the first bar). False when the path is closed."""
        if self.closed:
            return False
        self.day = day_number
        ratio = day.factor / self.signal.factor
        self.scale = ratio
        f1 = self.signal.factor
        if self.pending_exit is not None:
            kind, detail = self.pending_exit
            price = None if day.open is None else self.sign * day.open / f1
            if price is None and first_open is not None:
                price = self.sign * first_open * ratio
            if price is not None:
                self._exit_all(price, day.open_ts, day.session, kind, "open", detail)
                return False
        self._prepare_day(day)
        return True

    def on_bar(self, day: Day, bars: Bars, k: int) -> None:
        """Bar `k` of `bars` (the session's bars known so far); J1 starts at the fill minute."""
        if self.closed:
            return
        if self.day == 1 and int(bars.minute[k]) < self.signal.minute + 1:
            return
        ratio = self.scale
        if self.sign > 0:
            o, h, lo, c = bars.open[k], bars.high[k], bars.low[k], bars.close[k]
        else:
            o, h, lo, c = -bars.open[k], -bars.low[k], -bars.high[k], -bars.close[k]
        self._bar(
            day, bars, k, float(o * ratio), float(h * ratio), float(lo * ratio), float(c * ratio)
        )

    def end_day(self, day: Day) -> None:
        """Close of the session: reviews without a bar, exits at the close, end of period."""
        if not self.closed:
            self._end_of_day(day)

    def _prepare_day(self, day: Day) -> None:
        f1 = self.signal.factor
        self.day_low = None
        self.soft = None
        self.waiting, self.follow = self.follow, set()
        if self.waiting:
            self.follow_days += 1
        prev = day.previous
        self.ext_prices = {}
        for i, rule in enumerate(self.plan.rules):
            if isinstance(rule, s.PartialAtExtension):
                avg, atr = prev.get(rule.average), prev.get(rule.atr)
                for level in rule.levels:
                    price = mg.extension_price(
                        level,
                        None if avg is None else avg / f1,
                        None if atr is None else atr / f1,
                    )
                    self.ext_prices[(i, level)] = price
            elif isinstance(rule, s.TrailingAtr):
                atr = prev.get(rule.atr)
                self.trail_atr[i] = None if atr is None else atr / f1
        self.review_minute = (
            day.minutes - self.plan.hold.review_minutes_before_close
            if self.plan.hold is not None and day.earnings_review
            else None
        )

    def _in_days(self, rule: s.ManagementRule) -> bool:
        if not isinstance(
            rule, s.MoveStopsToBe | s.PartialAtR | s.PartialAtExtension | s.ExitOnCloseCondition
        ):
            return True
        return self.day >= rule.from_day and (rule.to_day is None or self.day <= rule.to_day)

    def _levels(self) -> list[float]:
        """Prices whose touch by a high may change something (fast scan)."""
        out: list[float] = []
        tick = mg.TICK
        for i, rule in enumerate(self.plan.rules):
            if isinstance(rule, s.PartialAtR) and self._in_days(rule):
                if i not in self.done:
                    level = mg.r_level(self.entry, self.r_price, rule.at_R)
                    out.append(level + rule.through_ticks * tick)
            elif isinstance(rule, s.PartialAtExtension) and self._in_days(rule):
                for level in rule.levels:
                    price = self.ext_prices.get((i, level))
                    if price is not None and (i, level) not in self.consumed:
                        out.append(price + rule.through_ticks * tick)
            elif (
                isinstance(rule, s.MoveStopsToBe)
                and rule.at_R is not None
                and (
                    rule.at_R not in self.first_touch
                    or (i not in self.done and self._in_days(rule) and self.layout in rule.layouts)
                )
            ):
                out.append(mg.r_level(self.entry, self.r_price, rule.at_R))
        return out

    def _has_trailing(self) -> bool:
        return any(isinstance(r, s.TrailingAtr) for r in self.plan.rules)

    def _run_bars(self, day: Day, bars: Bars, ratio: float) -> None:
        if self.sign > 0:
            o, h, lo, c = bars.open, bars.high, bars.low, bars.close
        else:
            o, h, lo, c = -bars.open, -bars.low, -bars.high, -bars.close
        o, h, lo, c = o * ratio, h * ratio, lo * ratio, c * ratio
        n = len(bars)
        i = 0
        if self.day == 1:  # from the fill minute
            i = int(np.searchsorted(bars.minute, self.signal.minute + 1))
        trailing = self._has_trailing()
        while i < n and not self.closed:
            k = i if trailing else self._next_bar(i, bars.minute, h, lo)
            if k > i:
                low = float(lo[i:k].min())
                self.lowest = min(self.lowest, low)
                self._see_low(low)
                self.highest = max(self.highest, float(h[i:k].max()))
                self._rearm(c[i:k])
                self.last_close = float(c[k - 1])
                self.last_ts = bars.ts[k - 1]
            if k >= n:
                break
            self._bar(day, bars, k, float(o[k]), float(h[k]), float(lo[k]), float(c[k]))
            i = k + 1

    def _next_bar(self, i: int, minute: IntArray, h: FloatArray, lo: FloatArray) -> int:
        """First bar from i where something may happen (a stop, a level, a review)."""
        live = [st for st, a in zip(self.stops, self.active, strict=True) if a]
        if self.soft is not None:
            live.append(self.soft)
        hit = lo[i:] <= max(live) + 1e-9
        levels = self._levels()
        if levels:
            hit = hit | (h[i:] >= min(levels) - 1e-9)
        pending = self._pending_minute()
        if pending is not None:
            hit = hit | (minute[i:] >= pending)
        found = np.flatnonzero(hit)
        return len(minute) if found.size == 0 else i + int(found[0])

    def _pending_minute(self) -> int | None:
        minutes: list[int] = []
        if self.review_minute is not None:
            minutes.append(self.review_minute)
        for i, rule in enumerate(self.plan.rules):
            if isinstance(rule, s.ReviewOnDay) and rule.day == self.day and i not in self.done:
                minutes.append(rule.at_minute)
            elif isinstance(rule, s.OpeningRangeStop) and i in self.waiting:
                minutes.append(rule.or_minutes)
        return min(minutes) if minutes else None

    def _see_low(self, low: float) -> None:
        self.day_low = low if self.day_low is None else min(self.day_low, low)

    def _under_day_low(self, ticks: int) -> float | None:
        """Low of the session known so far minus `ticks` ticks of the session."""
        if self.day_low is None:
            return None
        return round(self.day_low - ticks * mg.TICK * self.scale, 10)

    def _set_soft_stop(self, minute: int, ts: datetime, session: date) -> None:
        """D80: at the first bar after the opening range, `day_low` is the low of the range."""
        for i in sorted(self.waiting):
            rule = self.plan.rules[i]
            assert isinstance(rule, s.OpeningRangeStop)
            if minute < rule.or_minutes:
                continue
            self.waiting.discard(i)
            level = self._under_day_low(rule.buffer_ticks)
            in_place = min(st for st, a in zip(self.stops, self.active, strict=True) if a)
            if level is None or level <= max(in_place, self.soft or in_place) + 1e-9:
                continue  # the stops in place are the effective stop
            if self.soft is None:
                self.soft_stops += 1
            self.soft = level
            self._event(ts, session, SOFT_STOP, stop=level, order="software")

    def _rearm(self, closes: FloatArray) -> None:
        """A partial_at_R with once: false is posted again after a close under its level."""
        for i, rule in enumerate(self.plan.rules):
            if isinstance(rule, s.PartialAtR) and not rule.once and i in self.done:
                level = mg.r_level(self.entry, self.r_price, rule.at_R)
                if closes.size and float(closes.min()) < level:
                    self.done.discard(i)

    def _stops_hit(
        self, price: float, fill: float, ts: datetime, session: date, flag: bool
    ) -> list[float]:
        """Sell every active tranche whose stop is at or above `price`; fills returned."""
        hit = [
            j for j in range(len(self.stops)) if self.active[j] and price <= self.stops[j] + 1e-9
        ]
        fills: list[float] = []
        for j in sorted(hit, key=lambda j: (-self.stops[j], j)):
            at = min(fill, self.stops[j])
            fills.append(at)
            self._sell_tranche(j, at, ts, session, self.origin[j], flagged=flag and at != fill)
        return fills

    def _protections(
        self, price: float, fill: float, ts: datetime, session: date, flag: bool
    ) -> list[float]:
        """Stops in place and software stop hit by `price`, highest first."""
        soft = self.soft
        if soft is None or price > soft + 1e-9:
            return self._stops_hit(price, fill, ts, session, flag)
        fills = self._stops_hit(max(price, soft + 2e-9), fill, ts, session, flag)
        if not self.closed:
            at = min(fill, soft)
            self._exit_all(
                at,
                ts,
                session,
                STOP_OPENING_RANGE,
                "software",
                stop=soft,
                flagged=flag and at != fill,
            )
            fills.append(at)
        return fills

    def _bar(self, day: Day, bars: Bars, k: int, o: float, h: float, lo: float, c: float) -> None:
        volume = float(bars.volume[k])
        self.bar_volume = None if np.isnan(volume) else volume
        try:
            self._run_bar(day, bars, k, o, h, lo, c)
        finally:
            self.bar_volume = None

    def _run_bar(
        self, day: Day, bars: Bars, k: int, o: float, h: float, lo: float, c: float
    ) -> None:
        ts = bars.ts[k]
        minute = int(bars.minute[k])
        flag = bool(bars.flagged[k])
        session = day.session
        # 1. protections opened through (gap): sold at the Open (EXE-003)
        if self.waiting:
            self._set_soft_stop(minute, ts, session)
        fills = self._protections(o, o, ts, session, flag)
        # 2. decisions at the Open: HR-05, then the review of the day (EXE-005)
        decision = self.last_close if self.last_close is not None else o
        if not self.closed and self.review_minute is not None and minute >= self.review_minute:
            self.review_minute = None
            self._earnings(day, decision, o, ts)
        for i, rule in enumerate(self.plan.rules):
            if self.closed:
                break
            if (
                isinstance(rule, s.ReviewOnDay)
                and rule.day == self.day
                and i not in self.done
                and minute >= rule.at_minute
            ):
                self.done.add(i)
                self._review(rule, decision, o, ts, session)
        # 3. protections during the bar
        if not self.closed:
            fills += self._protections(lo, o, ts, session, flag)
        if self.closed:
            self.lowest = min(self.lowest, *fills) if fills else self.lowest
            self.highest = max(self.highest, o)
            self.last_close, self.last_ts = c, ts
            return
        # 4. profit taking, never in a bar that hit a stop (adverse case, EXE-003)
        if not fills:
            self._targets(o, h, ts, session, flag)
        # 5. thresholds touched by the high, trailing: stop moves from the next bar
        moves = self._threshold_moves(h)
        self.lowest = min(self.lowest, lo)
        self._see_low(lo)
        self.highest = max(self.highest, h)
        self._rearm(np.asarray([c]))
        self.last_close, self.last_ts = c, ts
        if moves:
            self._apply_moves(moves, ts + ONE_MINUTE, session)

    def _threshold_moves(self, h: float) -> dict[int, tuple[float, str]]:
        moves: dict[int, tuple[float, str]] = {}

        def propose(j: int, level: float, origin: str) -> None:
            if level > moves.get(j, (self.stops[j], ""))[0] + 1e-12:
                moves[j] = (level, origin)

        for i, rule in enumerate(self.plan.rules):
            if isinstance(rule, s.MoveStopsToBe):
                if rule.at_R is not None:
                    if h < mg.r_level(self.entry, self.r_price, rule.at_R) - 1e-9:
                        continue
                    self._touch(rule.at_R, self.day)
                elif rule.after not in self.fired:
                    continue
                if i in self.done or not self._in_days(rule) or self.layout not in rule.layouts:
                    continue
                self.done.add(i)
                for j in mg.be_targets(rule, self.stops, self.active):
                    propose(j, self.be, STOP_BE)
            elif isinstance(rule, s.TrailingAtr):
                self.trail_high = max(self.trail_high, h)
                atr = self.trail_atr.get(i)
                if atr is not None:
                    level = mg.floor_tick(self.trail_high - rule.multiple * atr)
                    for j in range(len(self.stops)):
                        if self.active[j]:
                            propose(j, level, STOP_TRAILING)
        return moves

    def _targets(self, o: float, h: float, ts: datetime, session: date, flag: bool) -> None:
        tick = mg.TICK
        sales: list[tuple[int, float, str, str, float, str]] = []
        for i, rule in enumerate(self.plan.rules):
            if isinstance(rule, s.PartialAtR) and self._in_days(rule):
                if i in self.done:
                    continue
                level = mg.r_level(self.entry, self.r_price, rule.at_R)
                if h >= level + rule.through_ticks * tick - 1e-9:
                    self.done.add(i)
                    sales.append(
                        (0, level, TARGET_R, f"{rule.at_R:g}R", rule.pct_of_remaining, rule.type)
                    )
            elif isinstance(rule, s.PartialAtExtension) and self._in_days(rule):
                for level in rule.levels:
                    price = self.ext_prices.get((i, level))
                    if price is None or (i, level) in self.consumed:
                        continue
                    if h >= price + rule.through_ticks * tick - 1e-9:
                        self.consumed.add((i, level))
                        sales.append(
                            (
                                1,
                                price,
                                EXTENSION,
                                f"EXT {level:g}",
                                rule.pct_of_remaining,
                                rule.type,
                            )
                        )
        for _, level, kind, detail, pct, rule_type in sorted(sales, key=lambda x: (x[0], x[1])):
            price = max(o, level)
            self._partial(
                pct, price, ts, session, kind, "limit", flagged=flag and price != o, detail=detail
            )
            self.fired.add(rule_type)

    def _earnings(self, day: Day, decision: float, price: float, ts: datetime) -> None:
        assert self.plan.hold is not None
        self.earnings_reviews += 1
        adr = day.previous.get(ADR_COLUMN)
        gain_pct = 100.0 * (decision - self.entry) / abs(self.entry)
        if holds(gain_pct, adr, self.plan.hold):
            self.earnings_held = True
            self._event(
                ts, day.session, EARNINGS_HOLD, price=decision, detail=f"gain {gain_pct:.2f} %"
            )
            return
        self._exit_all(price, ts, day.session, EARNINGS_EXIT, "market", f"gain {gain_pct:.2f} %")

    def _review(
        self, rule: s.ReviewOnDay, decision: float, price: float, ts: datetime, session: date
    ) -> None:
        values: dict[str, mg.Scalar] = {
            "GAIN_R": self._gain_r(decision),
            "GAIN_PCT": 100.0 * (decision - self.entry) / abs(self.entry),
            "STOPPED": self.stopped,
            "DAY": float(self.day),
        }
        action = mg.review_action(rule, values)
        self.fired.add("review_on_day")
        if action is None:
            return
        detail = f"J{self.day} {values['GAIN_R']:.2f}R"
        if action.exit:
            self._exit_all(price, ts, session, REVIEW_EXIT, "market", detail)
            return
        if action.partial_pct is not None:
            self._partial(
                action.partial_pct, price, ts, session, REVIEW_PARTIAL, "market", detail=detail
            )
        target = (self.be, STOP_BE) if action.stops_to_be else None
        if action.stops_to_day_low:
            low = self._under_day_low(action.buffer_ticks)
            target = None if low is None else (low, STOP_DAY_LOW)
        if target is not None:
            moves = {j: target for j in range(len(self.stops)) if self.active[j]}
            self._apply_moves(moves, ts, session)
            if any(a and st >= price - 1e-9 for st, a in zip(self.stops, self.active, strict=True)):
                # a stop at or above the current price sells at once (EXE-001)
                self._exit_all(price, ts, session, REVIEW_EXIT, "market", detail)

    def _end_of_day(self, day: Day) -> None:
        f1 = self.signal.factor
        close = self.sign * day.close / f1 if day.close is not None else self.last_close
        close_ts = day.close_ts
        if self.review_minute is not None and self.last_close is not None:
            # no bar at the review minute: decided and sold on the last close
            self.review_minute = None
            self._earnings(day, self.last_close, self.last_close, close_ts)
            if self.closed:
                return
        for i, rule in enumerate(self.plan.rules):
            if (
                isinstance(rule, s.ReviewOnDay)
                and rule.day == self.day
                and i not in self.done
                and self.last_close is not None
            ):
                self.done.add(i)
                self._review(rule, self.last_close, self.last_close, close_ts, day.session)
                if self.closed:
                    return
        self.follow = {
            i
            for i, rule in enumerate(self.plan.rules)
            if isinstance(rule, s.OpeningRangeStop)
            and self.free_ts is not None
            and day.at_close.get(f"exit_{i}")
        }
        for i, rule in enumerate(self.plan.rules):
            exit_kind: str | None = None
            execute: s.Execute = "next_open"
            if isinstance(rule, s.ExitOnCloseCondition) and self._in_days(rule):
                if day.at_close.get(f"exit_{i}"):
                    exit_kind, execute = CLOSE_EXIT, rule.execute
            elif isinstance(rule, s.TimeExit) and self.day >= rule.sessions:
                exit_kind, execute = TIME_EXIT, rule.execute
            if exit_kind is None:
                continue
            detail = getattr(rule, "expression", "") or f"{self.day} séances"
            if execute == "close" and close is not None:
                self._exit_all(close, close_ts, day.session, exit_kind, "close", detail)
                return
            if self.pending_exit is None:
                self.pending_exit = (exit_kind, detail)
        if day.last and close is not None:
            self._exit_all(close, close_ts, day.session, PERIOD_END, "close")

    def end_of_data(self, session: date) -> None:
        """The instrument has no data after this session: out at the last known price."""
        if self.closed:
            return
        price = self.last_close if self.last_close is not None else self.entry
        ts = self.last_ts if self.last_ts is not None else self.events[-1].ts
        self._exit_all(price, ts, session, DATA_END, "close")

    # --- results --------------------------------------------------------------------------

    def summary(self) -> dict[str, Any]:
        r = self.r_price if self.valid else None
        touch = self.first_touch

        def late(multiple: float) -> bool | None:
            limit = self._to_day(multiple)
            first = touch.get(multiple)
            if limit is None:
                return None
            return first is not None and first > limit

        return {
            "path_id": self.signal.path_id,
            "layout": self.layout,
            "n_stops": len(self.stops),
            "entry_ts": self.events[0].ts,
            "fill_price": self.signal.fill,
            "slippage_bps": self.bps,
            "j1_factor": self.signal.factor,
            "entry_price": self._out(self.entry),
            "initial_stop": self._out(self.initial_stop),
            "r_price": r,
            "tranche_stops": [self._out(x) for x in self._initial_tranche_stops()],
            "exit_ts": self.exit_ts,
            "exit_session": self.exit_session,
            "exit_type": self.exit_type,
            "days": self.day,
            "mae_r": None if r is None else (self.lowest - self.entry) / r,
            "mfe_r": None if r is None else (self.highest - self.entry) / r,
            "free_ts": self.free_ts,
            "first_day_1r": touch.get(1.0),
            "first_day_2r": touch.get(2.0),
            "late_1r": late(1.0),
            "late_2r": late(2.0),
            "earnings_reviews": self.earnings_reviews,
            "earnings_held": self.earnings_held,
            "follow_days": self.follow_days,
            "soft_stops": self.soft_stops,
            "flagged": self.flagged,
            "n_events": len(self.events),
        }

    def _initial_tranche_stops(self) -> list[float]:
        if self.layout == "tranches" and self.valid:
            return mg.tranche_stops(self.entry, self.initial_stop, self.plan.fractions)
        return [self.initial_stop]

    def _to_day(self, multiple: float) -> int | None:
        days = [
            r.to_day
            for r in self.plan.rules
            if isinstance(r, s.MoveStopsToBe) and r.at_R == multiple and r.to_day is not None
        ]
        return max(days) if days else None


def _weights(n: int) -> list[float]:
    """Shares of each tranche for fractional quantities (information): equal parts."""
    return [1.0 / n] * n


def bars_from_arrays(
    minute: Sequence[int],
    ts: Sequence[datetime],
    open_: Sequence[float],
    high: Sequence[float],
    low: Sequence[float],
    close: Sequence[float],
    flagged: Sequence[bool] | None = None,
    volume: Sequence[float | None] | None = None,
) -> Bars:
    return Bars(
        minute=np.asarray(minute, dtype=np.int64),
        ts=list(ts),
        open=np.asarray(open_, dtype=np.float64),
        high=np.asarray(high, dtype=np.float64),
        low=np.asarray(low, dtype=np.float64),
        close=np.asarray(close, dtype=np.float64),
        flagged=np.asarray(
            flagged if flagged is not None else [False] * len(minute), dtype=np.bool_
        ),
        volume=np.asarray(
            [np.nan if v is None else v for v in volume]
            if volume is not None
            else [np.nan] * len(minute),
            dtype=np.float64,
        ),
    )


def register_blocks(registry: Registry) -> None:
    """Management rules and slippage models run by the paths."""
    for name in MODELS["management"]:
        registry.register("management", name, Path)
    for name in MODELS["slippage"]:
        registry.register("slippage", name, mg.slippage_bps)


register_blocks(REGISTRY)
