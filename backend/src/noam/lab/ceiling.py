"""Ceiling above a pivot (D86): the highest body of the last sessions, known at D-1.

For a candidate on D and one of its pivots (at the scale of D), over the `CEILING_SESSIONS`
sessions up to D-1: the highest body, max(Open, Close), its distance above the pivot in ADR20
of D-1 (negative when every body is under the pivot), its age in sessions (0 = D-1; the most
recent session when several share the top), and how many bodies are above the pivot. Only rows
up to D-1 are read; the factor of D only puts the bodies at the scale of the pivot.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import polars as pl

from noam.features import library as lib
from noam.lab.columns import CEILING_SESSIONS, ceiling_names


def ceiling_frame(rows: pl.DataFrame, keys: pl.DataFrame, pivots: Sequence[str]) -> pl.DataFrame:
    """One row per row of `keys` (session, d1, instrument_id, adr20 of D-1 and the `pivots` at
    the scale of D). `rows`: every session (session, instrument_id, open, close, adj_factor) of
    these instruments, D included when there is one."""
    series: dict[Any, tuple[dict[Any, int], np.ndarray[Any, Any], np.ndarray[Any, Any]]] = {}
    for part in rows.sort(lib.GROUP, lib.SESSION).partition_by(lib.GROUP):
        series[part.item(0, lib.GROUP)] = (
            {d: i for i, d in enumerate(part.get_column("session"))},
            part.select(pl.max_horizontal("open", "close")).to_series().to_numpy(),
            part.get_column(lib.FACTOR).to_numpy(),
        )
    out: list[tuple[Any, ...]] = []
    for day, d1, iid, adr, *levels in keys.select(
        "session", "d1", lib.GROUP, "adr20", *pivots
    ).iter_rows():
        at, bodies, factors = series.get(iid, ({}, np.empty(0), np.empty(0)))
        i, today = at.get(d1), at.get(day)
        values: list[Any] = []
        for level in levels:
            values += _ceiling(bodies, factors, i, today, level, adr)
        out.append((day, iid, *values))
    schema: dict[str, Any] = {"session": pl.Date, "instrument_id": pl.String}
    for pivot in pivots:
        dist, age, above = ceiling_names(pivot)
        schema |= {dist: pl.Float64, age: pl.Int32, above: pl.Int32}
    return pl.DataFrame(out, schema=schema, orient="row")


def _ceiling(
    bodies: np.ndarray[Any, Any],
    factors: np.ndarray[Any, Any],
    i: int | None,
    today: int | None,
    level: float | None,
    adr: float | None,
) -> list[Any]:
    if i is None or today is None or level is None or not level > 0 or adr is None or adr <= 0:
        return [None, None, None]
    window = bodies[max(0, i - CEILING_SESSIONS + 1) : i + 1] / float(factors[today])
    if window.size == 0 or not np.isfinite(window).all():
        return [None, None, None]
    top = float(window.max())
    last = int(np.flatnonzero(window == top)[-1])
    return [
        100.0 * (top / level - 1.0) / adr,
        window.size - 1 - last,
        int((window > level).sum()),
    ]
