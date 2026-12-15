"""Position sizing of pass C (MM-005 to MM-007, EXE-004, EXP-006, D75).

A plan is sized at the maximal limit price P of the entry order (MM-006: "préentrée au prix
limite maximal"), in the trade's long space (a short is sized on negated prices, like its
path). For Q shares:

- layout: one stop per tranche at P - f x D when Q >= `min_qty` and there are several
  fractions, else the final stop alone (MM-006, MM-007);
- quantities floor(Q / n) on each tranche and the remainder on the final stop;
- risk = sum q x (P - stop) (EXE-004: the planned initial risk);
- commissions = the planned commission of the entry order and of one sell order per stop
  (D75, D76), each by the commission model (`Commission`);
- estimated slippage = the tier's slippage per share on the entry and on each stop.

Constraints (the largest Q meeting all of them wins, MM-007):

- `budget`: risk + commissions + slippage <= budget (MM-005; D75: slippage in the budget);
- `cost_gate`: commissions <= max_cost_to_risk x risk (EXE-004, D75: commissions only); it
  is never met by taking more risk than the budget allows, so when the tranche plan fails it,
  only one or two shares on a single stop remain (EXE-004 example);
- `cash`: Q x (P + slippage) + entry commission <= cash available (leverage 1);
- `symbol_cap` and `gross_cap`: Q x P within the room left by EXP-006;
- `aggregate_risk`: risk within the room left by the aggregate stop-risk cap (EXP-006, D75);
- `participation`: Q <= the share of the fill bar's volume allowed (EXE-004, D75).

When the tranche plan fails the cost gate, the default fallback keeps one or two shares on
the final stop (MM-006, EXE-004 example). The `final_stop` fallback (profile REPLI_STOP_FINAL,
MM-007: a distinct profile) sizes the whole quantity on the final stop instead.

Pure functions: no I/O, no state.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from noam.strategy.blocks.management import tranche_stops

Layout = Literal["tranches", "single"]

# order in which a failing constraint is reported
PARTICIPATION = "participation"
CASH = "cash"
SYMBOL_CAP = "symbol_cap"
GROSS_CAP = "gross_cap"
BUDGET = "budget"
AGGREGATE_RISK = "aggregate_risk"
COST_GATE = "cost_gate"
INVALID_STOP = "invalid_stop"
CONSTRAINTS = (PARTICIPATION, CASH, SYMBOL_CAP, GROSS_CAP, BUDGET, AGGREGATE_RISK, COST_GATE)
EPS = 1e-9


@dataclass(frozen=True)
class Commission:
    """Commission of one order (EXE-004, D21, D76).

    fee = per_order_usd + max(min_usd, per_share_usd x shares), capped at max_pct_of_value %
    of the order's value when set; a sell also pays sec_fee_rate x value and
    finra_taf_per_share x shares. IBKR Fixed (D76): per_share 0.005, min 1.00, cap 1 %, SEC
    0.0000206, FINRA TAF 0.000195. Flat (D21, replaced): per_order 1.5. Not rounded.
    `multiplier`: cost stress (EXE-004, ADR 0029), applied to the whole fee.
    """

    per_order_usd: float = 0.0
    per_share_usd: float = 0.0
    min_usd: float = 0.0
    max_pct_of_value: float | None = None
    sec_fee_rate: float = 0.0
    finra_taf_per_share: float = 0.0
    multiplier: float = 1.0

    @classmethod
    def flat(cls, usd: float) -> Commission:
        return cls(per_order_usd=usd)

    def order(self, shares: float, price: float, *, sell: bool) -> float:
        """Commission of an order of `shares` real shares at `price` (0 for no share)."""
        if shares <= 0:
            return 0.0
        value = shares * abs(price)
        fee = self.per_order_usd + max(self.min_usd, self.per_share_usd * shares)
        if self.max_pct_of_value is not None:
            fee = min(fee, value * self.max_pct_of_value / 100.0)
        if sell:
            fee += self.sec_fee_rate * value + self.finra_taf_per_share * shares
        return fee * self.multiplier


@dataclass(frozen=True)
class Costs:
    commission: Commission
    bps: float  # slippage tier of the signal (DVOL20 of D-1)
    min_usd: float  # minimal slippage per share
    max_cost_to_risk: float  # EXE-004


@dataclass(frozen=True)
class Limits:
    budget: float  # USD: risk + estimated costs (MM-005)
    cash: float  # USD available for the entry
    symbol_value: float  # USD: largest position in one symbol (EXP-006)
    gross_room: float  # USD: gross cap minus the current gross exposure
    risk_room: float  # USD: aggregate stop-risk cap minus the current aggregate risk
    max_shares: int | None  # participation in the fill bar (None: no cap)


@dataclass(frozen=True)
class Plan:
    qty: int
    layout: Layout
    quantities: tuple[int, ...]
    stops: tuple[float, ...]
    risk: float
    commissions: float
    slippage: float
    # accepted: the constraint that stops Q + 1 (None if nothing does); refused: the motive
    binding: str | None = None

    @property
    def costs(self) -> float:
        return self.commissions + self.slippage


def slip_per_share(price: float, bps: float, min_usd: float) -> float:
    return max(min_usd, abs(price) * bps / 1e4)


def allocate(qty: int, n: int) -> tuple[int, ...]:
    """MM-006: floor(Q / n) on each of the first n - 1 tranches, the remainder on the last."""
    if n <= 1:
        return (qty,)
    part = qty // n
    return (*([part] * (n - 1)), qty - part * (n - 1))


def layout_for(qty: int, n_fractions: int, min_qty: int) -> Layout:
    return "tranches" if n_fractions > 1 and qty >= min_qty else "single"


def plan_for(
    qty: int,
    price: float,
    stop: float,
    fractions: Sequence[float],
    min_qty: int,
    costs: Costs,
) -> Plan:
    layout = layout_for(qty, len(fractions), min_qty)
    stops = tuple(tranche_stops(price, stop, fractions)) if layout == "tranches" else (stop,)
    quantities = allocate(qty, len(stops))
    risk = sum(q * (price - s) for q, s in zip(quantities, stops, strict=True))
    commissions = costs.commission.order(qty, price, sell=False) + sum(
        costs.commission.order(q, s, sell=True) for q, s in zip(quantities, stops, strict=True)
    )
    slippage = qty * slip_per_share(price, costs.bps, costs.min_usd) + sum(
        q * slip_per_share(s, costs.bps, costs.min_usd)
        for q, s in zip(quantities, stops, strict=True)
    )
    return Plan(
        qty=qty,
        layout=layout,
        quantities=quantities,
        stops=stops,
        risk=risk,
        commissions=commissions,
        slippage=slippage,
    )


def failing(
    plan: Plan, price: float, limits: Limits, costs: Costs, *, gate: bool = True
) -> str | None:
    """The first constraint the plan breaks (order of CONSTRAINTS), None if it meets them."""
    q = plan.qty
    if limits.max_shares is not None and q > limits.max_shares:
        return PARTICIPATION
    entry_slip = slip_per_share(price, costs.bps, costs.min_usd)
    if q * (price + entry_slip) + costs.commission.order(q, price, sell=False) > limits.cash + EPS:
        return CASH
    if q * price > limits.symbol_value + EPS:
        return SYMBOL_CAP
    if q * price > limits.gross_room + EPS:
        return GROSS_CAP
    if plan.risk + plan.costs > limits.budget + EPS:
        return BUDGET
    if plan.risk > limits.risk_room + EPS:
        return AGGREGATE_RISK
    if gate and plan.commissions > costs.max_cost_to_risk * plan.risk + EPS:
        return COST_GATE
    return None


def size(
    price: float,
    stop: float,
    fractions: Sequence[float],
    min_qty: int,
    costs: Costs,
    limits: Limits,
    *,
    final_stop_fallback: bool = False,
) -> Plan:
    """The largest admissible plan (MM-007); qty = 0 with the motive in `binding` if none."""

    def plan(q: int) -> Plan:
        return plan_for(q, price, stop, fractions, min_qty, costs)

    def single(q: int) -> Plan:
        return plan_for(q, price, stop, (1.0,), min_qty, costs)

    if not price - stop > EPS:
        return Plan(0, "single", (0,), (stop,), 0.0, 0.0, 0.0, INVALID_STOP)
    bound = _linear_bound(price, stop, fractions, costs, limits)
    tranches = len(fractions) > 1
    lowest_tranche = min_qty if tranches else 1
    if bound >= lowest_tranche:
        best = _largest(
            lowest_tranche,
            bound,
            lambda q: failing(plan(q), price, limits, costs, gate=False) is None,
        )
        if best is not None:
            chosen = plan(best)
            if failing(chosen, price, limits, costs) is None:
                return _with_binding(chosen, plan(best + 1), price, limits, costs)
    if tranches and final_stop_fallback and bound >= 1:
        # REPLI_STOP_FINAL: the whole quantity on the final stop (MM-007)
        best = _largest(
            1, bound, lambda q: failing(single(q), price, limits, costs, gate=False) is None
        )
        if best is not None:
            chosen = single(best)
            if failing(chosen, price, limits, costs) is None:
                return _with_binding(chosen, single(best + 1), price, limits, costs)
    # the tranche plan is out of reach or fails the cost gate: one or two shares, single stop
    if tranches:
        for q in range(min(bound, lowest_tranche - 1), 0, -1):
            chosen = plan(q)
            if failing(chosen, price, limits, costs) is None:
                return _with_binding(chosen, plan(q + 1), price, limits, costs)
    one = plan(1)
    motive = failing(one, price, limits, costs) or BUDGET
    return Plan(0, one.layout, (0,), one.stops, 0.0, 0.0, 0.0, motive)


def exposure_ok(price: float, stop: float, costs: Costs, limits: Limits) -> bool:
    """One share on the final stop meets participation, cash, exposure and aggregate risk
    (the budget and the cost gate aside): a refusal is then due to the level's budget only
    (shadow trades, D76)."""
    one = plan_for(1, price, stop, (1.0,), 1, costs)
    free = Limits(
        budget=math.inf,
        cash=limits.cash,
        symbol_value=limits.symbol_value,
        gross_room=limits.gross_room,
        risk_room=limits.risk_room,
        max_shares=limits.max_shares,
    )
    return failing(one, price, free, costs, gate=False) is None


def _with_binding(chosen: Plan, nxt: Plan, price: float, limits: Limits, costs: Costs) -> Plan:
    reason = failing(nxt, price, limits, costs)
    return Plan(
        chosen.qty,
        chosen.layout,
        chosen.quantities,
        chosen.stops,
        chosen.risk,
        chosen.commissions,
        chosen.slippage,
        reason,
    )


def _linear_bound(
    price: float, stop: float, fractions: Sequence[float], costs: Costs, limits: Limits
) -> int:
    """Upper bound of Q: cash, caps and participation, and the budget and the aggregate risk
    divided by the smallest risk of one share (the nearest tranche stop)."""
    entry_slip = slip_per_share(price, costs.bps, costs.min_usd)
    nearest = price - max(tranche_stops(price, stop, fractions)) if len(fractions) > 1 else 0.0
    smallest = min(price - stop, nearest) if nearest > EPS else price - stop
    bounds = [
        limits.cash / (price + entry_slip),
        limits.symbol_value / price,
        limits.gross_room / price,
        limits.budget / smallest,
        limits.risk_room / smallest,
    ]
    if limits.max_shares is not None:
        bounds.append(float(limits.max_shares))
    value = min(bounds)
    if math.isnan(value) or value < 1:
        return 0
    return math.floor(value + EPS)


def _largest(lo: int, hi: int, ok: Callable[[int], bool]) -> int | None:
    """Largest q in [lo, hi] with ok(q), ok being true then false as q grows (bisection)."""
    if hi < lo or not ok(lo):
        return None
    a, b = lo, hi
    while a < b:
        mid = (a + b + 1) // 2
        if ok(mid):
            a = mid
        else:
            b = mid - 1
    return a


def sale_quantity(pct: float, held: int) -> int:
    """Shares of a partial sale of `pct` % of the remaining shares: rounded down, at least
    one, at most the shares held (TG-003)."""
    if held <= 0:
        return 0
    return min(held, max(1, math.floor(held * pct / 100.0 + EPS)))


def distribute(qty: int, quantities: Sequence[int]) -> tuple[int, ...]:
    """Split a sale of `qty` shares over the tranches by the largest remainder (TG-003);
    ties go to the tranche of the farthest stop (the last). Never more than a tranche holds."""
    total = sum(quantities)
    if qty <= 0 or total <= 0:
        return tuple(0 for _ in quantities)
    qty = min(qty, total)
    ideal = [qty * q / total for q in quantities]
    base = [min(q, math.floor(x + EPS)) for x, q in zip(ideal, quantities, strict=True)]
    left = qty - sum(base)
    order = sorted(
        range(len(quantities)), key=lambda k: (-(ideal[k] - math.floor(ideal[k] + EPS)), -k)
    )
    out = list(base)
    while left > 0:
        moved = False
        for k in order:
            if left == 0:
                break
            if out[k] < quantities[k]:
                out[k] += 1
                left -= 1
                moved = True
        if not moved:
            break
    return tuple(out)
