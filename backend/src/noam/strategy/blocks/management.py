"""Pure blocks of trade management (section `management`, P1-10).

Prices are in the space of a long trade: a short is simulated on negated prices by the path
engine (`engine.paths`), so every rule here reads upwards (a stop below the price, targets
above). The tick is 0.01 USD (prices of the universe are >= 5 USD).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from noam.features.expr.syntax import Binary, Call, Compare, Name, Node, Number, Unary, parse
from noam.strategy import schema as s

TICK = 0.01
_EPS = 1e-9  # float noise on a price expressed in ticks


def floor_tick(price: float, tick: float = TICK) -> float:
    """Highest tick at or below `price` (a stop of a long)."""
    return round(math.floor(price / tick + _EPS) * tick, 10)


def ceil_tick(price: float, tick: float = TICK) -> float:
    """Lowest tick at or above `price` (a target or a threshold of a long)."""
    return round(math.ceil(price / tick - _EPS) * tick, 10)


def tranche_stops(entry: float, final_stop: float, fractions: Sequence[float]) -> list[float]:
    """MM-006: E - f x D for each fraction (D = E - final stop), rounded down to the tick;
    the last one is the final stop itself."""
    distance = entry - final_stop
    out = [floor_tick(entry - f * distance) for f in fractions[:-1]]
    return [*out, final_stop]


def r_level(entry: float, r_price: float, multiple: float) -> float:
    """E + multiple x R_prix, rounded up to the tick (TG-001: E = 100, stop 97, 1R = 103)."""
    return ceil_tick(entry + multiple * r_price)


def extension_price(level: float, average: float | None, atr: float | None) -> float | None:
    """Lowest tick P with EXT(P) = (P - A) x P / (A x ATR) >= level (DEC 01, TG-005).

    Positive root of P^2 - A P - level A ATR = 0. None without a positive A or ATR.
    TG-005: A = 100, ATR = 2, level 8 gives 114.04 (EXT50(114.03) = 7.9992, SPEC r7)."""
    if average is None or atr is None or average <= 0 or atr <= 0:
        return None
    root = (average + math.sqrt(average * average + 4.0 * level * average * atr)) / 2.0
    price = ceil_tick(root)
    # the root itself may round to a tick just under the level: move up one tick
    while (price - average) * price / (average * atr) < level - 1e-12:
        price = round(price + TICK, 10)
    return price


def extension(price: float, average: float, atr: float) -> float:
    """EXT50 of DEC 01: ((P - A) / A x 100) / ((ATR / P) x 100)."""
    return (price - average) * price / (average * atr)


def slippage_bps(model: s.SlippageTiers | s.SlippageFixed, dollar_volume: float | None) -> float:
    """Basis points of the liquidity tier of DVOL20 at D-1 (D24): the first tier whose lower
    bound is reached; an unknown volume takes the last (widest) tier."""
    if isinstance(model, s.SlippageFixed):
        return model.bps
    tiers = sorted(model.tiers_bps, key=lambda t: t[0], reverse=True)
    if dollar_volume is not None:
        for floor, bps in tiers:
            if dollar_volume >= floor:
                return bps
    return tiers[-1][1]


def slipped_buy(price: float, bps: float, min_usd: float) -> float:
    """Price paid with the slippage (at least `min_usd`), rounded up to the cent."""
    return ceil_tick(price + max(min_usd, price * bps / 10_000.0))


# --- review conditions (review_on_day.actions[].when) -----------------------------------

REVIEW_NAMES = frozenset({"GAIN_R", "GAIN_PCT", "STOPPED", "DAY"})
Scalar = float | bool


class ConditionError(ValueError):
    """A review condition uses something else than its names, numbers, comparisons and
    AND / OR / NOT."""


def check_condition(text: str) -> None:
    """Raise ExpressionError or ConditionError (French messages) when `text` is not a
    supported review condition."""
    value = _eval(parse(text), {"GAIN_R": 0.0, "GAIN_PCT": 0.0, "STOPPED": False, "DAY": 1.0})
    if not isinstance(value, bool):
        raise ConditionError("condition attendue (comparaison, AND, OR, NOT), pas une valeur")


def condition(text: str, values: Mapping[str, Scalar]) -> bool:
    value = _eval(parse(text), values)
    if not isinstance(value, bool):
        raise ConditionError("condition attendue (comparaison, AND, OR, NOT), pas une valeur")
    return value


def _num(value: Scalar) -> float:
    if isinstance(value, bool):
        raise ConditionError("STOPPED est un booléen : l'employer seul ou avec NOT")
    return value


def _bool(value: Scalar) -> bool:
    if not isinstance(value, bool):
        raise ConditionError("une condition est attendue de chaque côté de AND / OR / NOT")
    return value


def _eval(node: Node, values: Mapping[str, Scalar]) -> Scalar:
    match node:
        case Number(value=v):
            return v
        case Name(name=name) if name in REVIEW_NAMES:
            return values[name]
        case Name(name=name):
            raise ConditionError(
                f"réexamen : nom « {name} » inconnu ({', '.join(sorted(REVIEW_NAMES))})"
            )
        case Call(func=func):
            raise ConditionError(f"réexamen : fonction « {func}( » non prise en charge")
        case Unary(op="NOT", operand=operand):
            return not _bool(_eval(operand, values))
        case Unary(operand=operand):
            return -_num(_eval(operand, values))
        case Binary(op="AND", left=left, right=right):
            return _bool(_eval(left, values)) and _bool(_eval(right, values))
        case Binary(op="OR", left=left, right=right):
            return _bool(_eval(left, values)) or _bool(_eval(right, values))
        case Binary(op=op, left=left, right=right):
            a, b = _num(_eval(left, values)), _num(_eval(right, values))
            return {"+": a + b, "-": a - b, "*": a * b}[op] if op != "/" else a / b
        case Compare(ops=ops, operands=operands):
            nums = [_num(_eval(o, values)) for o in operands]
            return all(_compare(op, a, b) for op, a, b in zip(ops, nums, nums[1:], strict=False))
        case _:
            raise ConditionError("réexamen : expression non prise en charge")


def _compare(op: str, a: float, b: float) -> bool:
    match op:
        case "<":
            return a < b
        case "<=":
            return a <= b
        case ">":
            return a > b
        case ">=":
            return a >= b
        case "==":
            return a == b
        case _:
            return a != b


def review_action(rule: s.ReviewOnDay, values: Mapping[str, Scalar]) -> s.ReviewAction | None:
    """First action whose condition is TRUE, or None (keep the trade as it is)."""
    for action in rule.actions:
        if condition(action.when, values):
            return action
    return None


# --- stops moved to break-even ------------------------------------------------------------


def be_targets(rule: s.MoveStopsToBe, stops: Sequence[float], active: Sequence[bool]) -> list[int]:
    """Indexes (from 0, closest stop first) of the stops a `move_stops_to_be` rule raises.

    by_design (D73): the tranches named, if still active; nearest_active: the
    len(tranches) highest active stops; no `tranches`: every active stop."""
    live = [i for i, a in enumerate(active) if a]
    if rule.tranches is None:
        return live
    if rule.select == "by_design":
        return [t - 1 for t in sorted(rule.tranches) if t - 1 < len(stops) and active[t - 1]]
    ranked = sorted(live, key=lambda i: (-stops[i], i))
    return sorted(ranked[: len(rule.tranches)])
