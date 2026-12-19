"""Which lines of the owner may tune the drawing rule (D86, ADR 0033).

Only a line drawn blind, for the day shown, is kept: it ends at most `END_GAP` sessions before
D-1, and no body from its start to D-1 rises above it by more than `TOUCH_ADR`. A line that
ends earlier or leaves bodies above was drawn for an earlier day.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from noam.lab.lines import TOUCH_ADR

END_GAP = 2  # sessions between the end of the line and D-1, at most

NOT_BLIND = "pas à l'aveugle"
ENDS_EARLY = f"finit plus de {END_GAP} séances avant D-1"
BODIES_ABOVE = "laisse des corps au-dessus"
UNREADABLE = "points hors des séances affichées"


@dataclass(frozen=True)
class DrawnLine:
    """Two points of a line, as indexes of the sessions up to D-1 (the last one is D-1)."""

    start: int
    start_price: float
    end: int
    end_price: float


def line_exclusion(
    line: DrawnLine, bodies: np.ndarray[Any, Any], adr: float, *, blind: bool
) -> str | None:
    """Why `line` may not tune the rule, None when it may. `bodies`: max(Open, Close) of the
    sessions up to D-1, at the scale of the chart; `adr`: ADR20 of D-1, in %."""
    if not blind:
        return NOT_BLIND
    first, last = sorted((line.start, line.end))
    n = bodies.size
    if first == last or first < 0 or last >= n or not adr > 0:
        return UNREADABLE
    if n - 1 - last > END_GAP:
        return ENDS_EARLY
    slope = (line.end_price - line.start_price) / (line.end - line.start)
    x = np.arange(first, n, dtype=np.float64)
    level = line.start_price + slope * (x - line.start)
    over = 100.0 * (bodies[first:] / level - 1.0) / adr
    if (over > TOUCH_ADR + 1e-9).any():
        return BODIES_ABOVE
    return None
