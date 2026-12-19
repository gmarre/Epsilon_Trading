"""Resistance lines on the bodies of the consolidation (D84, D86, ADR 0033).

**v0** (`pivot_line5`, `pivot_line10`): from the session of the last impulse top (scale n,
`lab.measures.last_leg`) to D-1, both included, the body top of a session is max(Open, Close).
The line is the least squares line through these tops, moved up until no body is above it, then
extended to D. The fit is made in ADR of D-1 around the close of D-1: a later split changes
nothing, and a straight line stays straight on a price axis.

**v1** (`pivot_line_v1`, D86): the last segment of the upper envelope (convex hull) of the
bodies of the last `ENVELOPE_WINDOW` sessions up to D-1. It ends on the last vertex of the
envelope, no body of the window is above it, and it touches two bodies at least. Same space as
v0 (ADR of D-1 around the close of D-1).

Only rows up to D-1 are read. A top is confirmed two sessions later (TEC-001): the v0 line always
has three points at least.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from noam.features import library as lib
from noam.lab.columns import ENVELOPE_WINDOW, LINE_SCALES, LINE_V1, Column, line_pivot
from noam.lab.measures import last_leg

TOUCH_ADR = 0.1  # a body closer than this to the line touches it (D84)
FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class BodyLine:
    """Prices in the space of the bodies given to `body_line`."""

    start: float  # at the top of the impulse
    end: float  # at D-1
    value: float  # at D
    slope_adr: float  # ADR per session
    touches: int  # bodies within TOUCH_ADR of the line
    first: int = 0  # index, in the bodies given, of the start of the line


def body_line(bodies: FloatArray, close: float, adr: float) -> BodyLine | None:
    """Line through `bodies` (top of the impulse to D-1); `close` and `adr` (%) are those of
    D-1. None when a value is missing."""
    n = bodies.size
    if n < 2 or not (close > 0 and adr > 0) or not np.isfinite(bodies).all():
        return None
    y = 100.0 * (bodies / close - 1.0) / adr
    x = np.arange(n, dtype=np.float64) - (n - 1) / 2.0
    slope = float((x * y).sum() / (x * x).sum())
    fitted = float(y.mean()) + slope * x
    line = fitted + float((y - fitted).max())

    def price(level: float) -> float:
        return close * (1.0 + level * adr / 100.0)

    return BodyLine(
        start=price(float(line[0])),
        end=price(float(line[-1])),
        value=price(float(line[-1]) + slope),
        slope_adr=slope,
        touches=int((line - y <= TOUCH_ADR + 1e-9).sum()),
    )


def _space(bodies: FloatArray, close: float, adr: float) -> FloatArray | None:
    """Bodies in ADR of D-1 around the close of D-1; None when a value is missing."""
    if bodies.size < 2 or not (close > 0 and adr > 0) or not np.isfinite(bodies).all():
        return None
    return 100.0 * (bodies / close - 1.0) / adr


def upper_hull(y: FloatArray) -> list[int]:
    """Indexes of the vertices of the upper convex hull of the points (i, y[i]), left to right.
    Three points on a line keep the middle one out."""
    hull: list[int] = []
    for i in range(y.size):
        while len(hull) >= 2:
            a, b = hull[-2], hull[-1]
            if (y[b] - y[a]) * (i - a) <= (y[i] - y[a]) * (b - a):
                hull.pop()
            else:
                break
        hull.append(i)
    return hull


def envelope_line(bodies: FloatArray, close: float, adr: float) -> BodyLine | None:
    """v1 (D86): last segment of the upper envelope of `bodies` (the window up to D-1);
    `close` and `adr` (%) are those of D-1. None when a value is missing."""
    y = _space(bodies, close, adr)
    if y is None:
        return None
    hull = upper_hull(y)
    a, b = hull[-2], hull[-1]
    slope = float((y[b] - y[a]) / (b - a))
    n = y.size
    x = np.arange(n, dtype=np.float64)
    line = y[a] + slope * (x - a)

    def price(level: float) -> float:
        return close * (1.0 + level * adr / 100.0)

    return BodyLine(
        start=price(float(line[a])),
        end=price(float(line[-1])),
        value=price(float(line[-1]) + slope),
        slope_adr=slope,
        touches=int((np.abs(line[a:] - y[a:]) <= TOUCH_ADR + 1e-9).sum()),
        first=a,
    )


def line_columns() -> list[Column]:
    out: list[Column] = []
    for n in LINE_SCALES:
        text = f"droite de résistance sur les corps depuis le sommet de l'impulsion d'échelle {n}"
        out += [
            Column(f"line{n}_slope_adr", "résistance", "ADR par séance", f"Pente de la {text}"),
            Column(
                f"line{n}_touches",
                "résistance",
                "nombre",
                f"Corps à {TOUCH_ADR:g} ADR ou moins de la {text}".replace("0.1", "0,1"),
            ),
        ]
    text = (
        f"droite de résistance v1 : dernier segment de l'enveloppe des corps des "
        f"{ENVELOPE_WINDOW} dernières séances (D86)"
    )
    out += [
        Column("line_v1_slope_adr", "résistance", "ADR par séance", f"Pente de la {text}"),
        Column(
            "line_v1_touches",
            "résistance",
            "nombre",
            f"Corps à {TOUCH_ADR:g} ADR ou moins de la {text}".replace("0.1", "0,1"),
        ),
    ]
    return out


def line_frame(rows: pl.DataFrame, keys: pl.DataFrame) -> pl.DataFrame:
    """Lines of each row of `keys` (session, d1, instrument_id, adr20 and imp{n}_age of D-1):
    the pivots at the scale of D, the slopes and the touches. `rows`: every session (session,
    instrument_id, open, close, adj_factor) of these instruments, D included."""
    series: dict[str, tuple[dict[Any, int], FloatArray, FloatArray, FloatArray]] = {}
    for part in rows.sort(lib.GROUP, lib.SESSION).partition_by(lib.GROUP):
        series[part.item(0, lib.GROUP)] = (
            {d: i for i, d in enumerate(part.get_column("session"))},
            part.select(pl.max_horizontal("open", "close")).to_series().to_numpy(),
            part.get_column("close").to_numpy(),
            part.get_column(lib.FACTOR).to_numpy(),
        )
    ages = [f"imp{n}_age" for n in LINE_SCALES]
    out: list[tuple[Any, ...]] = []
    for day, d1, iid, adr, *steps in keys.select(
        "session", "d1", lib.GROUP, "adr20", *ages
    ).iter_rows():
        at, bodies, closes, factors = series[iid]
        i, today = at[d1], at.get(day)
        values: list[Any] = []
        for age in steps:
            line = None
            if age is not None and adr is not None:
                line = body_line(bodies[i - int(age) : i + 1], float(closes[i]), adr)
            if line is None:
                values += [None, None, None]
                continue
            level = None if today is None else line.value / float(factors[today])
            values += [level, line.slope_adr, line.touches]
        line = None
        if adr is not None:
            first = max(0, i - ENVELOPE_WINDOW + 1)
            line = envelope_line(bodies[first : i + 1], float(closes[i]), adr)
        if line is None or today is None:
            values += [None, None, None]
        else:
            values += [line.value / float(factors[today]), line.slope_adr, line.touches]
        out.append((day, iid, *values))
    schema: dict[str, Any] = {"session": pl.Date, "instrument_id": pl.String}
    for n in LINE_SCALES:
        schema |= {
            line_pivot(n): pl.Float64,
            f"line{n}_slope_adr": pl.Float64,
            f"line{n}_touches": pl.Int32,
        }
    schema |= {LINE_V1: pl.Float64, "line_v1_slope_adr": pl.Float64, "line_v1_touches": pl.Int32}
    return pl.DataFrame(out, schema=schema, orient="row")


def lines_at_d1(rows: pl.DataFrame, factor: float) -> list[dict[str, Any]]:
    """Lines of one instrument, whose rows end at D-1, at the scale of D (`factor` = F(D));
    a scale without any known impulse is left out."""
    tops = [last_leg(n).top_at.alias(f"top{n}") for n in LINE_SCALES]
    frame = rows.sort(lib.SESSION).with_columns(*tops, lib.adr(20).alias("adr"))
    frame = frame.with_columns(pl.max_horizontal("open", "close").alias("body"))
    if frame.height == 0:
        return []
    last = frame.row(-1, named=True)
    days: Sequence[Any] = frame.get_column("session").to_list()
    bodies = frame.get_column("body").to_numpy()
    out: list[dict[str, Any]] = []
    for n in LINE_SCALES:
        top = last[f"top{n}"]
        if top is None or last["adr"] is None:
            continue
        line = body_line(bodies[int(top) :], float(last["close"]), float(last["adr"]))
        if line is None:
            continue
        out.append(
            {
                "key": line_pivot(n),
                "scale": n,
                "start": {"date": days[int(top)], "price": line.start / factor},
                "end": {"date": days[-1], "price": line.end / factor},
                "value": line.value / factor,
                "slope_adr": line.slope_adr,
                "touches": line.touches,
            }
        )
    if last["adr"] is not None:
        first = max(0, len(days) - ENVELOPE_WINDOW)
        line = envelope_line(bodies[first:], float(last["close"]), float(last["adr"]))
        if line is not None:
            out.append(
                {
                    "key": LINE_V1,
                    "scale": ENVELOPE_WINDOW,
                    "start": {"date": days[first + line.first], "price": line.start / factor},
                    "end": {"date": days[-1], "price": line.end / factor},
                    "value": line.value / factor,
                    "slope_adr": line.slope_adr,
                    "touches": line.touches,
                }
            )
    return out
