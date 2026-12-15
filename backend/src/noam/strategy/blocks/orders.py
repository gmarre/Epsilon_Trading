"""Orders: entry limit and its minute-bar fill proxy (EXE-003), protective stops (D80).

After a new cross of the threshold T, the order is a limit at T + band for a long (T - band
for a short); the band is a formula of the strategy (`execution.entry_order.band`) in
`trigger` (T) and `D`, the distance between T and the initial stop. The backtest fills at
the Open of the next minute if it is within the limit (slippage is added in pass C);
otherwise no purchase. Without a bar in the next minute (no trade), there is no fill
either: the live order would expire after its timeout.

Protective stops: the stops of a position at the same price are one order (D80). The stops at
the broker always cover the quantity held; a software stop (`managed_by: software`) is
watched by the engine above them and has no order at the broker.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from noam.features.expr.syntax import Binary, Call, Compare, Name, Node, Number, Unary, parse

Direction = Literal["long", "short"]
BAND_NAMES = frozenset({"TRIGGER", "D"})
BAND_FUNCTIONS = frozenset({"min", "max"})


class BandError(ValueError):
    """The band formula uses something else than numbers, trigger, D, + - * / min max."""


def check_band(text: str) -> None:
    """Raise BandError (French message) when the band formula is not supported."""
    _evaluate(parse(text), 100.0, 1.0)


def band(text: str, trigger: float, distance: float) -> float:
    return _evaluate(parse(text), trigger, distance)


def _evaluate(node: Node, trigger: float, distance: float) -> float:
    match node:
        case Number(value=v):
            return v
        case Name(name=name) if name in BAND_NAMES:
            return trigger if name == "TRIGGER" else distance
        case Name(name=name):
            raise BandError(f"bande : nom « {name} » inconnu (trigger, D)")
        case Call(func=func, args=args) if func in BAND_FUNCTIONS and len(args) >= 2:
            values = [_evaluate(a, trigger, distance) for a in args]
            return min(values) if func == "min" else max(values)
        case Call(func=func):
            raise BandError(f"bande : fonction « {func}( » non prise en charge (min, max)")
        case Unary(op="-", operand=operand):
            return -_evaluate(operand, trigger, distance)
        case Binary(op=op, left=left, right=right) if op in ("+", "-", "*", "/"):
            a, b = _evaluate(left, trigger, distance), _evaluate(right, trigger, distance)
            return {"+": a + b, "-": a - b, "*": a * b}[op] if op != "/" else a / b
        case Unary() | Binary() | Compare():
            raise BandError("bande : une valeur est attendue, pas une condition")


@dataclass(frozen=True)
class Order:
    limit: float | None  # None: no order (distance to the stop not positive)
    reason: str = ""


def entry_order(direction: Direction, trigger: float, stop: float, band_text: str | None) -> Order:
    """Limit order after a cross of `trigger`, with the initial stop `stop`."""
    distance = trigger - stop if direction == "long" else stop - trigger
    if distance <= 0:
        return Order(None, "stop du mauvais côté du seuil")
    width = band(band_text, trigger, distance) if band_text else 0.0
    if width < 0:
        return Order(None, "bande négative")
    return Order(trigger + width if direction == "long" else trigger - width)


def fills(direction: Direction, limit: float, next_open: float | None) -> bool:
    """Minute proxy of EXE-003: the Open of the next minute within the limit."""
    if next_open is None:
        return False
    return next_open <= limit if direction == "long" else next_open >= limit


ManagedBy = Literal["broker", "software"]


@dataclass(frozen=True)
class StopOrder:
    price: float
    quantity: int
    tranches: tuple[int, ...]  # numbers from 1
    managed_by: ManagedBy = "broker"


def stop_orders(
    stops: Sequence[float], quantities: Sequence[int], software: float | None = None
) -> list[StopOrder]:
    """Protective stops of a position, highest first: one order per distinct price for the
    shares still held, then the software stop of the whole position, if any."""
    by_price: dict[float, list[int]] = {}
    for k, (price, qty) in enumerate(zip(stops, quantities, strict=True)):
        if qty > 0:
            by_price.setdefault(round(price, 6), []).append(k)
    out = [
        StopOrder(price, sum(quantities[k] for k in ks), tuple(k + 1 for k in ks))
        for price, ks in sorted(by_price.items(), reverse=True)
    ]
    if software is not None and out:
        held = tuple(k + 1 for k, qty in enumerate(quantities) if qty > 0)
        out.append(StopOrder(software, sum(quantities), held, "software"))
    return out


def broker_quantity(book: Sequence[StopOrder]) -> int:
    """Shares covered by the stops at the broker: always the quantity held (D80)."""
    return sum(o.quantity for o in book if o.managed_by == "broker")
