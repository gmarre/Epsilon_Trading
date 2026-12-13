"""Regime of a session, evaluated on the row of D-1 (STRATEGY_TEMPLATE §2).

`type: rules`:
- `count` mode: the number of unfavourable conditions that are TRUE selects an outcome
  ("0", "1", ..., "N+"); one unknown condition makes the outcome unknown;
- `activation` mode: the `activation` expression combines the named conditions; it is
  compiled by substituting each name with its expression (`activation_text`).

`type: noam_situational_awareness` (SPEC section 14): pass A computes the daily part, the
three conditions read at D-1: VIX, participation of the index proxies, SPY extension. The
session note (SPY gap, watchlist and Top10 up, Holdings) is intraday: SA itself is
completed minute by minute in passes B and C. Pass A blocks the session only when a daily
input is missing and `block_entries_if_unknown` is set ("absente ou périmée : bloquant").

Unprefixed names in regime expressions refer to SPY, the row the regime is evaluated on.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass

SA_DEFAULTS: dict[str, float] = {
    "vix_max": 20.0,  # VIX strictly above: unfavourable
    "participation_min": 2.0,  # fewer proxies above their SMA20: unfavourable
    "extension_max": 5.0,  # (SPY.C - SPY.AVGC50) / SPY.ATR14 at or above: unfavourable (D42)
}
PROXIES_UP = "(SPY.C > SPY.AVGC20) + (QQQ.C > QQQ.AVGC20) + (IWM.C > IWM.AVGC20)"
SPY_EXTENSION = "(SPY.C - SPY.AVGC50) / SPY.ATR14"
SA_CONDITIONS = ("vix", "participation", "extension")


@dataclass(frozen=True)
class Resolved:
    outcome: str | None  # key of `outcomes`; None when unknown
    unfavourable: int | None


def sa_params(params: Mapping[str, object]) -> dict[str, float]:
    unknown = sorted(set(params) - set(SA_DEFAULTS))
    if unknown:
        raise ValueError(
            f"paramètres SA inconnus : {', '.join(unknown)} (connus : {', '.join(SA_DEFAULTS)})"
        )
    out = dict(SA_DEFAULTS)
    for key, value in params.items():
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise ValueError(f"paramètre SA {key} : nombre attendu")
        out[key] = float(value)
    return out


def sa_expressions(params: Mapping[str, object]) -> dict[str, str]:
    """Daily SA inputs as expressions of the language (evaluated on the row of D-1)."""
    p = sa_params(params)
    return {
        "vix": f"VIX.C > {p['vix_max']:g}",
        "participation": f"{PROXIES_UP} < {p['participation_min']:g}",
        "extension": f"{SPY_EXTENSION} >= {p['extension_max']:g}",
        "proxies_up": PROXIES_UP,
        "spy_extension": SPY_EXTENSION,
    }


def count_outcome(values: Mapping[str, bool | None], outcomes: Mapping[str, object]) -> Resolved:
    """Outcome key of the count mode for the condition values of a session."""
    if any(v is None for v in values.values()):
        return Resolved(None, None)
    n = sum(1 for v in values.values() if v)
    if str(n) in outcomes:
        return Resolved(str(n), n)
    for key in outcomes:
        if key.endswith("+") and n >= int(key[:-1]):
            return Resolved(key, n)
    raise ValueError(f"aucun outcome pour {n} condition(s) défavorable(s)")  # schema forbids


def activation_outcome(active: bool | None) -> Resolved:
    if active is None:
        return Resolved(None, None)
    return Resolved("active" if active else "inactive", None)


def activation_text(activation: str, conditions: Mapping[str, str]) -> str:
    """The activation expression with each condition name replaced by its expression."""
    if not conditions:
        return activation
    by_lower = {name.lower(): text for name, text in conditions.items()}
    names = "|".join(re.escape(n) for n in sorted(by_lower, key=len, reverse=True))
    pattern = re.compile(rf"\b(?:{names})\b", re.IGNORECASE)
    # one pass: a substituted expression is never scanned again
    return pattern.sub(lambda m: f"({by_lower[m.group(0).lower()]})", activation)
