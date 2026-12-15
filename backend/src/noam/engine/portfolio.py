"""Pass C: the portfolio, sequential over the sorted events (P1-11, ADR 0024).

Inputs are those of pass B (paths without quantities, SA inputs, marks) and pass A (daily
part of the regime). Nothing here reads the disk: `engine.pass_c` builds the inputs.

Order of a step (EXE-005): at one instant, the events of the trades held (protections,
HR-05, trend exit, review, 3R, extensions: already ordered by pass B) come before the new
entries, ranked by `risk.priority` (Quality Growth, momentum rating, instrument_id). The
close of a session comes last (daily equity).

A new entry, at the instant of its fill (the decision of the signal bar), is checked in this
order; the first failure is its motive, every failure is logged:

1. one trade per symbol at a time (`already_held`);
2. HR-03 (`HR-03`; no macro calendar: `HR-03_calendar`) and HR-04 (`HR-04`; a symbol
   without any known announcement is flagged `earnings_unknown`, D52);
3. regime: a missing daily input (`regime_blocked`) or an unknown session note
   (`sa_unknown`, D75);
4. HR-01 (`HR-01`: risky trades, the new one would exceed) and HR-02 (`HR-02`);
5. sizing (`noam.strategy.blocks.sizing`): budget = equity x min(rate x SA, cap), rate of
   the defensive level (MM-004) or of MM-009, then the largest admissible quantity
   (`budget`, `cost_gate`, `cash`, `symbol_cap`, `gross_cap`, `aggregate_risk`,
   `participation`).

Equity = cash + positions at the last price known at the decision (marks of pass B; the
close of D-1, then the last price seen, when a symbol has not traded yet). Quantities are in
shares at the scale of J1 (a split multiplies the shares by the path's `scale`). Exits pay
the slippage of the entry's tier (ADR 0021) and a commission per executed order (EXE-004).

r = net PnL / R_monétaire, R_monétaire = sum q x (E - stop) at the fill + the estimated
costs of the plan, frozen (MM-001, MM-008, D75). The defensive levels and MM-009 count each
trade at its full close (MM-004, MM-008), with the neutral band of D76.

Shadow trades (MM-004, D76): a signal that passed every check and is refused only by the
budget or the cost gate of the current level (one share would meet participation, cash and
exposure) is followed without capital on its three-stop path, with a notional quantity of
`SHADOW_QTY` shares, exit slippage and no commission: r = (proceeds - Q x E) / sum q x
(E - stop). Its r feeds the defensive levels only (not MM-009), it never touches cash,
equity, HR-01, HR-02 or the exposure, and one shadow at a time per symbol.

Long only in P1: a short strategy is refused by `engine.pass_c`.
"""

from __future__ import annotations

import heapq
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from typing import Any

from noam.core.calendar import TradingCalendar
from noam.engine.paths import (
    DATA_END,
    ENTRY,
    PERIOD_END,
    SELL_KINDS,
    STOP_MOVE,
)
from noam.guards.entry import EarningsIndex, EntryRules
from noam.strategy import schema as s
from noam.strategy.blocks import regime as rb
from noam.strategy.blocks import sizing as sz
from noam.strategy.blocks.management import ceil_tick, floor_tick
from noam.strategy.blocks.orders import StopOrder, stop_orders
from noam.strategy.blocks.progressive import Exceptional, ExceptionalRule, Ladder

TRADE_EVENT, ENTRY_DECISION, SESSION_CLOSE = 0, 1, 2
EPS = 1e-9
SHADOW_QTY = 3000  # notional shares of a shadow trade (rounding of partial sales negligible)
SHADOW_KEY = 1_000_000_000  # heap key offset: at one instant, real trades before shadows

# refusal motives, in the order they are checked
ALREADY_HELD = "already_held"
HR03 = "HR-03"
HR03_CALENDAR = "HR-03_calendar"
HR04 = "HR-04"
REGIME_BLOCKED = "regime_blocked"
SA_UNKNOWN = "sa_unknown"
HR01 = "HR-01"
HR02 = "HR-02"
EQUITY = "equity"


@dataclass(frozen=True)
class PathInfo:
    path_id: str
    layout: str
    entry_price: float  # E, slippage x 1 included (scale of J1)
    tranche_stops: tuple[float, ...]
    j1_factor: float
    slippage_bps: float
    fill_price: float | None = None  # raw Open of the fill minute (entry slippage = E - fill)


@dataclass(frozen=True)
class PathEvent:
    ts: datetime
    session: date
    seq: int
    kind: str
    tranche: int
    pct: float | None
    price: float | None
    scale: float
    stop: float | None
    volume: float | None
    tranches: tuple[int, ...] = ()  # merged stop sale: every tranche of the order (D80)


def merge_stop_sales(events: Sequence[PathEvent]) -> list[PathEvent]:
    """Stops at the same price are one order (D80): their sales at one instant become a single
    event. Stops at different prices opened through by a gap stay separate orders."""
    out: list[PathEvent] = []
    for e in events:
        last = out[-1] if out else None
        if (
            last is not None
            and e.tranche > 0
            and last.tranche > 0
            and e.kind == last.kind
            and e.kind in SELL_KINDS
            and e.ts == last.ts
            and e.price == last.price
            and e.stop is not None
            and e.stop == last.stop
        ):
            merged = (*(last.tranches or (last.tranche,)), e.tranche)
            out[-1] = replace(last, tranches=merged)
        else:
            out.append(e)
    return out


@dataclass(frozen=True)
class Candidate:
    signal_id: str
    session: date
    instrument_id: str
    ticker: str
    minute: int
    ts: datetime  # the fill instant (entry decision)
    limit: float  # maximal price of the entry order (MM-006)
    stop: float  # initial stop
    next_volume: float | None  # shares of the fill bar (EXE-004 participation)
    flagged: bool  # D63
    order: int  # rank among the candidates (EXE-005)
    paths: Mapping[str, PathInfo]

    @property
    def decision_minute(self) -> int:
        """Minute of the fill (the Open of minute + 1): key of the session note and marks."""
        return self.minute + 1


@dataclass(frozen=True)
class RegimeDay:
    unfavourable: int | None  # daily conditions of the SA (VIX, participation, extension)
    proxies_up: int | None
    blocked: bool  # a daily input is missing and the regime blocks
    multiplier: float | None  # rules regimes: size multiplier of pass A


@dataclass(frozen=True)
class NoteRow:
    spy_gap_pct: float | None
    wl_size: int
    wl_priced: int  # members with a price (D75: the others count as not up)
    wl_up: float | None
    top_up: float | None


Mark = tuple[float | None, float | None]  # (price, close of D-1), adjusted


@dataclass(frozen=True)
class Config:
    capital: float
    sizing: s.Sizing
    risk: s.Risk
    fractions: tuple[float, ...]
    min_qty: int
    caps: s.PortfolioCaps
    commission: sz.Commission
    min_usd: float
    max_cost_to_risk: float
    participation_pct: float | None
    sa: Mapping[str, float] | None  # SA parameters, None when the regime is not the SA
    rules: EntryRules
    # cost stress (EXE-004): `commission` and `min_usd` already carry it (`pass_c.config_of`),
    # the slippage tier of the path is multiplied here
    cost_multiplier: float = 1.0


@dataclass(frozen=True)
class Inputs:
    candidates: Sequence[Candidate]
    events: Mapping[str, Sequence[PathEvent]]  # path_id -> events in order
    regime: Mapping[date, RegimeDay]
    note: Mapping[tuple[date, int], NoteRow]
    marks: Mapping[tuple[date, int | None], Mapping[str, Mark]]
    macro: Mapping[date, str] | None  # HR-03 blocked sessions; None: calendar missing
    earnings: EarningsIndex | None
    sessions: Sequence[date]


@dataclass
class Trade:
    trade_id: int
    candidate: Candidate
    path: PathInfo
    entry: float  # E of the path: geometry of the stops and of the risk
    paid: float  # price paid per share: E, or the fill + the stressed slippage
    quantities: list[int]
    stops: list[float]
    qty0: int
    r_money: float
    est_costs: float
    planned_risk: float
    level: str
    rate_pct: float
    sa: float | None
    risk_pct: float
    budget: float
    equity: float
    binding: str | None
    exceptional: bool
    earnings_unknown: bool
    commissions: float = 0.0
    proceeds: float = 0.0
    slippage: float = 0.0
    last_price: float | None = None
    orders: int = 0
    over_participation: int = 0
    exit_ts: datetime | None = None
    exit_session: date | None = None
    exit_type: str | None = None
    net: float | None = None
    r: float | None = None
    level_after: str | None = None
    shadow: bool = False

    @property
    def qty(self) -> int:
        return sum(self.quantities)

    def stop_orders(self, software: float | None = None) -> list[StopOrder]:
        """Protective stops as orders: one per distinct price (D80)."""
        return stop_orders(self.stops, self.quantities, software)

    @property
    def risky(self) -> bool:
        return any(
            q > 0 and st < self.entry - EPS
            for q, st in zip(self.quantities, self.stops, strict=True)
        )

    @property
    def open_risk(self) -> float:
        return sum(
            q * max(0.0, self.entry - st) for q, st in zip(self.quantities, self.stops, strict=True)
        )


@dataclass
class Result:
    trades: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    fills: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    decisions: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    equity: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    ladder_changes: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    shadows: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])


class Portfolio:
    def __init__(self, inputs: Inputs, config: Config, calendar: TradingCalendar) -> None:
        self.inputs = inputs
        self.cfg = config
        self.calendar = calendar
        self.cash = config.capital
        self.peak = config.capital
        self.open: dict[str, Trade] = {}  # instrument_id -> trade
        self.trades: list[Trade] = []
        self.shadow_open: dict[str, Trade] = {}  # instrument_id -> shadow trade
        self.shadows: list[Trade] = []
        self.ladder = Ladder.from_strategy(config.risk)
        self.exceptional = Exceptional(
            ExceptionalRule.from_strategy(config.risk),
            neutral_band_R=config.risk.drawdown_ladder.neutral_band_R,
        )
        self.shadow_enabled = self.ladder is not None and config.risk.drawdown_ladder.shadow_trades
        self.final_stop_fallback = config.risk.tranches.cost_fallback == "final_stop"
        self.session: date | None = None
        self.new_today = 0
        self.result = Result()
        self.queue: list[tuple[Any, ...]] = []
        self.counter = 0
        # reference mode (P1-12): called when a trade or a shadow opens, so that its path is
        # followed bar by bar and its events pushed as they come (`push_event`)
        self.on_open: Callable[[Trade], None] | None = None

    # --- loop ------------------------------------------------------------------------------

    def run(self) -> Result:
        """Pass C: every candidate and session close at once, then the whole queue."""
        for c in self.inputs.candidates:
            self.push_candidate(c)
        for day in self.inputs.sessions:
            self.push_close(day)
        self.run_until(None)
        return self.finish()

    # The same loop step by step (reference mode, P1-12): push what is known at an instant,
    # then `run_until` that instant; the queue keeps the order of EXE-005.

    def push_candidate(self, c: Candidate) -> None:
        self._push(c.ts, ENTRY_DECISION, c.order, c)

    def push_close(self, day: date) -> None:
        self._push(self.calendar.session_close(day), SESSION_CLOSE, 0, day)

    def push_event(self, trade: Trade, event: PathEvent) -> None:
        key = SHADOW_KEY + trade.trade_id if trade.shadow else trade.trade_id
        self._push(event.ts, TRADE_EVENT, key, (trade, event))

    def run_until(self, ts: datetime | None) -> None:
        """Process the queue up to the instant `ts` included (None: all of it)."""
        while self.queue and (ts is None or self.queue[0][0] <= ts):
            _, cls, _, _, item = heapq.heappop(self.queue)
            if cls == TRADE_EVENT:
                trade, event = item
                self._event(trade, event)
            elif cls == ENTRY_DECISION:
                self._decide(item)
            else:
                self._close_session(item)

    def finish(self) -> Result:
        assert not self.queue, "events left in the queue"
        assert not self.open, "trades still open after the last session"
        assert not self.shadow_open, "shadow trades still open after the last session"
        self.result.trades = [_trade_row(t) for t in self.trades]
        self.result.shadows = [_shadow_row(t) for t in self.shadows]
        return self.result

    def _push(self, ts: datetime, cls: int, key: int, item: Any) -> None:
        self.counter += 1
        heapq.heappush(self.queue, (ts, cls, key, self.counter, item))

    # --- valuation -------------------------------------------------------------------------

    def _price(self, trade: Trade, marks: Mapping[str, Mark]) -> float:
        """Last known price of a trade at the scale of J1."""
        mark = marks.get(trade.candidate.instrument_id)
        if mark is not None:
            price, prev = mark
            value = price if price is not None else prev
            if value is not None:
                trade.last_price = value / trade.path.j1_factor
        return trade.last_price if trade.last_price is not None else trade.entry

    def _valuation(self, marks: Mapping[str, Mark]) -> tuple[float, float, int, int]:
        """(equity, gross exposure, lines up on the session, lines held)."""
        gross = 0.0
        up = 0
        for trade in self.open.values():
            gross += trade.qty * self._price(trade, marks)
            mark = marks.get(trade.candidate.instrument_id)
            if (
                mark is not None
                and mark[0] is not None
                and mark[1] is not None
                and mark[0] > mark[1]
            ):
                up += 1
        return self.cash + gross, gross, up, len(self.open)

    # --- entries ---------------------------------------------------------------------------

    def _roll(self, day: date) -> None:
        if self.session != day:
            self.session = day
            self.new_today = 0

    def _sa(
        self, c: Candidate, up: int, held: int
    ) -> tuple[float | None, str | None, dict[str, Any]]:
        """(multiplier, motive when unknown, details) at the decision."""
        regime = self.inputs.regime.get(c.session)
        info: dict[str, Any] = {}
        if regime is None or regime.blocked:
            return None, REGIME_BLOCKED, info
        params = self.cfg.sa
        if params is None:
            return (regime.multiplier if regime.multiplier is not None else 1.0), None, info
        note_row = self.inputs.note.get((c.session, c.decision_minute))
        holdings = rb.holdings_state(up, held)
        gap = rb.gap_component(
            None if note_row is None else note_row.spy_gap_pct, params["gap_pct"]
        )
        note = rb.session_note(
            gap,
            None if note_row is None else note_row.wl_up,
            None if note_row is None else note_row.top_up,
            holdings,
        )
        info = {
            "wl_size": None if note_row is None else note_row.wl_size,
            "wl_priced": None if note_row is None else note_row.wl_priced,
            "spy_gap_pct": None if note_row is None else note_row.spy_gap_pct,
            "wl_up": None if note_row is None else note_row.wl_up,
            "top_up": None if note_row is None else note_row.top_up,
            "holdings": holdings,
            "note": note,
        }
        value = rb.sa_value(regime.unfavourable, regime.proxies_up, note, params)
        if value is None:
            return None, SA_UNKNOWN, info
        info["sa_unfavourable"] = value[1]
        return value[0], None, info

    def _decide(self, c: Candidate) -> None:
        cfg = self.cfg
        rules = cfg.rules
        self._roll(c.session)
        failed: list[str] = []
        record: dict[str, Any] = {
            "signal_id": c.signal_id,
            "session": c.session,
            "ts": c.ts,
            "instrument_id": c.instrument_id,
            "ticker": c.ticker,
            "minute": c.minute,
            "order": c.order,
            "flagged": c.flagged,
            "shadow": False,
        }
        if c.instrument_id in self.open:
            failed.append(ALREADY_HELD)
        if rules.macro_events is not None:
            if self.inputs.macro is None:
                failed.append(HR03_CALENDAR)
            elif c.session in self.inputs.macro:
                failed.append(HR03)
                record["macro"] = self.inputs.macro[c.session]
        unknown = False
        if rules.earnings is not None and self.inputs.earnings is not None:
            check = self.inputs.earnings.check(c.instrument_id, c.ts, c.session)
            unknown = check.unknown
            if check.blocked:
                failed.append(HR04)
                record["earnings"] = check.detail
        record["earnings_unknown"] = unknown
        marks = self.inputs.marks.get((c.session, c.decision_minute), {})
        equity, gross, up, held = self._valuation(marks)
        self.peak = max(self.peak, equity)
        sa, sa_motive, sa_info = self._sa(c, up, held)
        record.update(sa_info)
        record["sa"] = sa
        if sa_motive is not None:
            failed.append(sa_motive)
        risky = sum(1 for t in self.open.values() if t.risky)
        record["risky_open"] = risky
        record["new_today"] = self.new_today
        if rules.max_risky is not None and risky >= rules.max_risky:
            failed.append(HR01)
        if rules.max_new is not None and self.new_today >= rules.max_new:
            failed.append(HR02)
        level = self.ladder.name if self.ladder is not None else "START"
        rate = self.ladder.rate_pct() if self.ladder is not None else cfg.sizing.base_pct
        record.update({"equity": equity, "cash": self.cash, "level": level})
        record["failed"] = list(failed)
        if failed:
            self._refuse(record, failed[0])
            return
        if equity <= 0:
            self._refuse(record, EQUITY)
            return
        assert sa is not None
        multiplier = sa if cfg.sizing.apply_regime_multiplier else 1.0
        drawdown = 100.0 * (1.0 - equity / self.peak) if self.peak > 0 else 0.0
        exceptional = self.exceptional.usable(c.session, sa, drawdown, risky, 0)
        if exceptional:
            rate, cap = self.exceptional.rule.rate_pct, self.exceptional.rule.cap_pct
        else:
            cap = cfg.sizing.cap_pct
        risk_pct = min(rate * multiplier, cap)
        budget = equity * risk_pct / 100.0
        open_risk = sum(t.open_risk for t in self.open.values())
        path = next(iter(c.paths.values()))
        max_shares = (
            math.floor(c.next_volume * cfg.participation_pct / 100.0 + EPS)
            if cfg.participation_pct is not None and c.next_volume is not None
            else None
        )
        bps = path.slippage_bps * cfg.cost_multiplier
        costs = sz.Costs(cfg.commission, bps, cfg.min_usd, cfg.max_cost_to_risk)
        limits = sz.Limits(
            budget=budget,
            cash=self.cash,
            symbol_value=equity * cfg.caps.symbol_exposure_pct / 100.0,
            gross_room=equity * cfg.caps.gross_exposure_pct / 100.0 - gross,
            risk_room=equity * cfg.caps.aggregate_stop_risk_pct / 100.0 - open_risk,
            max_shares=max_shares,
        )
        plan = sz.size(
            c.limit,
            c.stop,
            cfg.fractions,
            cfg.min_qty,
            costs,
            limits,
            final_stop_fallback=self.final_stop_fallback,
        )
        record.update(
            {
                "rate_pct": rate,
                "risk_pct": risk_pct,
                "budget": budget,
                "exceptional": exceptional,
                "max_shares": max_shares,
                "qty": plan.qty,
                "layout": plan.layout if plan.qty else None,
                "binding": plan.binding,
                "planned_risk": plan.risk,
                "est_costs": plan.costs,
            }
        )
        if plan.qty == 0:
            if (
                self.shadow_enabled
                and plan.binding in (sz.BUDGET, sz.COST_GATE)
                and "tranches" in c.paths
                and c.instrument_id not in self.shadow_open
                and sz.exposure_ok(c.limit, c.stop, costs, limits)
            ):
                record["shadow"] = True
                self._open_shadow(c, c.paths["tranches"], record)
            self._refuse(record, plan.binding or sz.BUDGET)
            return
        if plan.layout not in c.paths:
            raise ValueError(f"{c.signal_id} : chemin {plan.layout} absent de la passe B")
        record["motive"] = None
        self.result.decisions.append(record)
        self._open(c, c.paths[plan.layout], plan, record, exceptional, unknown)

    def _refuse(self, record: dict[str, Any], motive: str) -> None:
        record["motive"] = motive
        self.result.decisions.append(record)

    def _open(
        self,
        c: Candidate,
        path: PathInfo,
        plan: sz.Plan,
        record: Mapping[str, Any],
        exceptional: bool,
        unknown: bool,
    ) -> None:
        trade = new_trade(
            len(self.trades) + 1,
            c,
            path,
            plan,
            self.cfg,
            record,
            exceptional=exceptional,
            unknown=unknown,
        )
        entry, paid, fee = trade.entry, trade.paid, trade.commissions
        self.trades.append(trade)
        self.open[c.instrument_id] = trade
        self.new_today += 1
        if exceptional:
            self.exceptional.consume()
        self.cash -= plan.qty * paid + fee
        self._fill(trade, c.ts, c.session, ENTRY, plan.qty, 1.0, entry, paid, c.next_volume, fee)
        for event in self.inputs.events.get(path.path_id, ()):
            if event.kind == ENTRY:
                continue
            self.push_event(trade, event)
        if self.on_open is not None:
            self.on_open(trade)

    def _open_shadow(self, c: Candidate, path: PathInfo, record: Mapping[str, Any]) -> None:
        entry = path.entry_price
        stops = list(path.tranche_stops)
        quantities = list(sz.allocate(SHADOW_QTY, len(stops)))
        risk = sum(q * max(0.0, entry - st) for q, st in zip(quantities, stops, strict=True))
        trade = Trade(
            trade_id=len(self.shadows) + 1,
            candidate=c,
            path=path,
            entry=entry,
            paid=entry_paid(path, self.cfg.min_usd, self.cfg.cost_multiplier),
            quantities=quantities,
            stops=stops,
            qty0=SHADOW_QTY,
            r_money=risk,
            est_costs=0.0,
            planned_risk=risk,
            level=str(record["level"]),
            rate_pct=float(record["rate_pct"]),
            sa=record.get("sa"),
            risk_pct=float(record["risk_pct"]),
            budget=float(record["budget"]),
            equity=float(record["equity"]),
            binding=None,
            exceptional=False,
            earnings_unknown=bool(record.get("earnings_unknown", False)),
            last_price=entry,
            shadow=True,
        )
        self.shadows.append(trade)
        self.shadow_open[c.instrument_id] = trade
        for event in self.inputs.events.get(path.path_id, ()):
            if event.kind == ENTRY:
                continue
            self.push_event(trade, event)
        if self.on_open is not None:
            self.on_open(trade)

    # --- trade events ----------------------------------------------------------------------

    def _event(self, trade: Trade, e: PathEvent) -> None:
        sale = apply_event(trade, e, self.cfg)
        if sale is None:
            return
        if trade.shadow:
            if trade.qty == 0:
                self._close_shadow(trade, e)
            return
        self.cash += sale.qty * sale.exec_price - sale.fee
        assert e.price is not None
        self._fill(
            trade,
            e.ts,
            e.session,
            e.kind,
            sale.qty,
            e.scale,
            e.price,
            sale.exec_price,
            e.volume,
            sale.fee,
            sale.over_participation,
        )
        if trade.qty == 0:
            self._close_trade(trade, e)

    def _fill(
        self,
        trade: Trade,
        ts: datetime,
        session: date,
        kind: str,
        qty: int,
        scale: float,
        price: float,
        exec_price: float,
        volume: float | None,
        commission: float,
        over: bool = False,
    ) -> None:
        self.result.fills.append(
            {
                "trade_id": trade.trade_id,
                "ts": ts,
                "session": session,
                "kind": kind,
                "qty": qty,
                "shares": qty * scale,
                "price": price,
                "exec_price": exec_price,
                "commission": commission,
                "bar_volume": volume,
                "over_participation": over,
            }
        )

    def _close_trade(self, trade: Trade, e: PathEvent) -> None:
        settle(trade, e)
        del self.open[trade.candidate.instrument_id]
        r = trade.r if trade.r is not None else 0.0
        before = self.ladder.level if self.ladder is not None else 0
        change = self.ladder.close_trade(r) if self.ladder is not None else None
        if trade.exceptional and r < 0 and self.ladder is not None:
            change = self.ladder.at_least(1) or change
        rule = self.exceptional.rule
        expiry = self.calendar.session_offset(
            e.session
            if self.calendar.is_session(e.session)
            else self.calendar.previous_session(e.session),
            rule.expiry_sessions,
        )
        created = self.exceptional.close_trade(r, trade.candidate.session, before, expiry)
        trade.level_after = self.ladder.name if self.ladder is not None else "START"
        if change is not None or created:
            self.result.ladder_changes.append(
                {
                    "ts": e.ts,
                    "trade_id": trade.trade_id,
                    "change": change,
                    "permission": created,
                    "shadow": False,
                }
            )

    def _close_shadow(self, trade: Trade, e: PathEvent) -> None:
        settle(trade, e)  # a shadow trade has no commission
        del self.shadow_open[trade.candidate.instrument_id]
        assert self.ladder is not None
        change = self.ladder.close_trade(trade.r if trade.r is not None else 0.0)
        trade.level_after = self.ladder.name
        if change is not None:
            self.result.ladder_changes.append(
                {
                    "ts": e.ts,
                    "trade_id": trade.trade_id,
                    "change": change,
                    "permission": False,
                    "shadow": True,
                }
            )

    # --- session close ---------------------------------------------------------------------

    def _close_session(self, day: date) -> None:
        marks = self.inputs.marks.get((day, None), {})
        equity, gross, _, _ = self._valuation(marks)
        self.peak = max(self.peak, equity)
        if self.exceptional.expires is not None and day >= self.exceptional.expires:
            self.exceptional.expires = None
        self.result.equity.append(
            {
                "session": day,
                "equity": equity,
                "cash": self.cash,
                "gross": gross,
                "open_trades": len(self.open),
                "risky_trades": sum(1 for t in self.open.values() if t.risky),
                "open_risk": sum(t.open_risk for t in self.open.values()),
                "level": self.ladder.name if self.ladder is not None else "START",
                "drawdown_pct": 100.0 * (1.0 - equity / self.peak) if self.peak > 0 else 0.0,
            }
        )


# --- one trade, without any portfolio state (also run alone by `noam.lab`) -------------------


@dataclass(frozen=True)
class Sale:
    qty: int  # shares at the scale of J1
    exec_price: float  # slippage included, at the scale of J1
    fee: float  # commission (0 for a shadow trade)
    over_participation: bool


def new_trade(
    trade_id: int,
    c: Candidate,
    path: PathInfo,
    plan: sz.Plan,
    cfg: Config,
    record: Mapping[str, Any],
    *,
    exceptional: bool = False,
    unknown: bool = False,
) -> Trade:
    """A trade at its fill, entry commission included; R_monétaire is frozen here (D75).
    `record`: level, rate_pct, sa, risk_pct, budget and equity of the decision."""
    entry = path.entry_price
    stops = list(path.tranche_stops)
    quantities = list(plan.quantities)
    if len(stops) == 1:  # `single`, or filled through the stop: one order, out at once (EXE-001)
        quantities = [plan.qty]
    if len(stops) != len(quantities):
        raise ValueError(f"{path.path_id} : {len(stops)} stops pour {len(quantities)} tranches")
    risk = sum(q * max(0.0, entry - st) for q, st in zip(quantities, stops, strict=True))
    paid = entry_paid(path, cfg.min_usd, cfg.cost_multiplier)
    return Trade(
        trade_id=trade_id,
        candidate=c,
        path=path,
        entry=entry,
        paid=paid,
        quantities=quantities,
        stops=stops,
        qty0=plan.qty,
        r_money=risk + plan.costs,
        est_costs=plan.costs,
        planned_risk=plan.risk,
        level=str(record["level"]),
        rate_pct=float(record["rate_pct"]),
        sa=record.get("sa"),
        risk_pct=float(record["risk_pct"]),
        budget=float(record["budget"]),
        equity=float(record["equity"]),
        binding=plan.binding,
        exceptional=exceptional,
        earnings_unknown=unknown,
        last_price=entry,
        commissions=cfg.commission.order(plan.qty, paid, sell=False),
        orders=1,
    )


def apply_event(trade: Trade, e: PathEvent, cfg: Config) -> Sale | None:
    """Apply an event of its path to a trade: a stop move, or a sale (returned) with its
    quantity, its price after slippage and its commission."""
    if trade.exit_type is not None:
        return None
    if e.kind == STOP_MOVE:
        if e.stop is not None and 1 <= e.tranche <= len(trade.stops):
            trade.stops[e.tranche - 1] = max(trade.stops[e.tranche - 1], e.stop)
        return None
    if e.kind not in SELL_KINDS or e.price is None:
        return None
    held = trade.quantities
    if e.tranche > 0:
        hit = e.tranches or (e.tranche,)
        sold = [q if k + 1 in hit else 0 for k, q in enumerate(held)]
    elif e.pct is None or e.pct >= 100.0 - EPS:
        sold = list(held)
    else:
        n = sz.sale_quantity(e.pct, trade.qty)
        sold = list(sz.distribute(n, held))
    qty = sum(sold)
    trade.last_price = e.price
    if qty == 0:
        return None
    bps = trade.path.slippage_bps * cfg.cost_multiplier
    exec_price = sell_price(e.price, e.scale, bps, cfg.min_usd)
    trade.quantities = [h - x for h, x in zip(held, sold, strict=True)]
    trade.proceeds += qty * exec_price
    trade.slippage += qty * (e.price - exec_price)
    trade.orders += 1
    if trade.shadow:
        return Sale(qty, exec_price, 0.0, False)
    # quantities at the scale of J1: real shares = qty x scale, value = qty x exec_price
    fee = cfg.commission.order(qty * e.scale, exec_price / e.scale, sell=True)
    trade.commissions += fee
    over = (
        cfg.participation_pct is not None
        and e.volume is not None
        and qty * e.scale > e.volume * cfg.participation_pct / 100.0 + EPS
    )
    if over:
        trade.over_participation += 1
    return Sale(qty, exec_price, fee, over)


def settle(trade: Trade, e: PathEvent) -> None:
    """Close a trade on its last sale: net result and r = net / R_monétaire (MM-008)."""
    trade.exit_ts = e.ts
    trade.exit_session = e.session
    trade.exit_type = e.kind
    trade.net = trade.proceeds - trade.qty0 * trade.paid - trade.commissions
    trade.r = trade.net / trade.r_money if trade.r_money > 0 else None


def entry_paid(path: PathInfo, min_usd: float, multiplier: float) -> float:
    """Price paid per share at the entry. The path holds E = fill + slippage x 1 (its stops
    and levels never move); under a cost stress the fill pays the multiplied slippage.
    `min_usd` is already multiplied."""
    if multiplier == 1.0:
        return path.entry_price
    if path.fill_price is None:
        raise ValueError(f"{path.path_id} : fill_price absent, stress des coûts impossible")
    slip = sz.slip_per_share(path.fill_price, path.slippage_bps * multiplier, min_usd)
    return ceil_tick(path.fill_price + slip)


def sell_price(price: float, scale: float, bps: float, min_usd: float) -> float:
    """Sell price after slippage, rounded down to the cent at the scale of the session."""
    real = price / scale
    slipped = floor_tick(real - sz.slip_per_share(real, bps, min_usd))
    return slipped * scale


def _trade_row(t: Trade) -> dict[str, Any]:
    c = t.candidate
    return {
        "trade_id": t.trade_id,
        "signal_id": c.signal_id,
        "path_id": t.path.path_id,
        "session": c.session,
        "instrument_id": c.instrument_id,
        "ticker": c.ticker,
        "minute": c.minute,
        "entry_ts": c.ts,
        "layout": t.path.layout,
        "qty": t.qty0,
        "tranche_qty": [int(x) for x in _initial_quantities(t)],
        "tranche_stops": list(t.path.tranche_stops),
        "limit": c.limit,
        "fill_price": t.path.fill_price,
        "entry_price": t.paid,
        "slippage_bps": t.path.slippage_bps,
        "initial_stop": c.stop,
        "planned_risk": t.planned_risk,
        "est_costs": t.est_costs,
        "r_money": t.r_money,
        "level": t.level,
        "rate_pct": t.rate_pct,
        "sa": t.sa,
        "risk_pct": t.risk_pct,
        "budget": t.budget,
        "equity_at_entry": t.equity,
        "binding": t.binding,
        "exceptional": t.exceptional,
        "earnings_unknown": t.earnings_unknown,
        "flagged": c.flagged,
        "exit_ts": t.exit_ts,
        "exit_session": t.exit_session,
        "exit_type": t.exit_type,
        "orders": t.orders,
        "commissions": t.commissions,
        "slippage": t.slippage,
        "proceeds": t.proceeds,
        "net": t.net,
        "r": t.r,
        "level_after": t.level_after,
        "over_participation": t.over_participation,
        "period_end": t.exit_type in (PERIOD_END, DATA_END),
    }


def _shadow_row(t: Trade) -> dict[str, Any]:
    c = t.candidate
    return {
        "shadow_id": t.trade_id,
        "signal_id": c.signal_id,
        "path_id": t.path.path_id,
        "session": c.session,
        "instrument_id": c.instrument_id,
        "ticker": c.ticker,
        "entry_ts": c.ts,
        "entry_price": t.paid,
        "initial_stop": c.stop,
        "level": t.level,
        "sa": t.sa,
        "budget": t.budget,
        "exit_ts": t.exit_ts,
        "exit_session": t.exit_session,
        "exit_type": t.exit_type,
        "r": t.r,
        "level_after": t.level_after,
    }


def _initial_quantities(t: Trade) -> tuple[int, ...]:
    return sz.allocate(t.qty0, len(t.path.tranche_stops))


def simulate(inputs: Inputs, config: Config, calendar: TradingCalendar) -> Result:
    return Portfolio(inputs, config, calendar).run()
