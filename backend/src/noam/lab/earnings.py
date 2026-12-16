"""Earnings announcements around D-1 (D83, ADR 0032): EDGAR dates and their type.

- Last one: the announcement whose reaction session is D-1 or before, so accepted before the
  close of D-1. An approximate date (`10q_proxy`) is kept by `noam data events` only when no
  8-K 2.02 follows within PROXY_LOOKAHEAD: it counts once this delay is over, else D-1 would
  know the absence of a later filing.
- Next one: the first announcement whose reaction session is D or after. Its date is the one
  observed in EDGAR afterwards (D31, CR-06), as for HR-04: it is NOT known at D-1.

The dates are the filed ones: a 6-K is not moved one session earlier as the guards do (D59).
"""

from __future__ import annotations

import bisect
from collections.abc import Sequence
from datetime import date, timedelta
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.events.earnings import PROXY_LOOKAHEAD
from noam.lab.columns import Column

GROUP = "résultats"
TYPES = "`8k_202` (8-K, item 2.02), `6k_exhibit` (6-K) ou `10q_proxy` (10-Q ou 10-K, approchée)"

# (dtype, column)
EARNINGS: tuple[tuple[Any, Column], ...] = (
    (
        pl.Int32,
        Column(
            "earn_last_sessions",
            GROUP,
            "séances",
            "Séances depuis la première séance qui réagit à la dernière annonce de résultats "
            "connue ; 0 si c'est D-1",
        ),
    ),
    (pl.String, Column("earn_last_type", GROUP, "type", f"Type de cette date : {TYPES}")),
    # TODO(RULE?): may a model read the distance to the next announcement? EDGAR gives the date
    # afterwards; a live system would know the date the company announced, which we do not have.
    (
        pl.Int32,
        Column(
            "earn_next_sessions",
            GROUP,
            "séances",
            "Séances de D-1 à la première séance qui réagit à la prochaine annonce ; 1 si c'est "
            "D. Date constatée après coup dans EDGAR, pas connue à D-1",
            "after",
        ),
    ),
    (
        pl.String,
        Column("earn_next_type", GROUP, "type", f"Type de la prochaine date : {TYPES}", "after"),
    ),
)
EARNINGS_COLUMNS = tuple(c for _, c in EARNINGS)


def _known_on(reaction: date, filed: date, proxy: bool) -> date:
    """First day at whose close the announcement is known, with its type."""
    return max(reaction, filed + PROXY_LOOKAHEAD + timedelta(days=1)) if proxy else reaction


def earnings_frame(
    keys: pl.DataFrame, earnings: pl.DataFrame, calendar: TradingCalendar
) -> pl.DataFrame:
    """EARNINGS_COLUMNS of each row of `keys` (session, d1, instrument_id)."""
    wanted = earnings.filter(
        pl.col("instrument_id").is_in(keys.get_column("instrument_id").unique().to_list())
    )
    reactions: dict[str, list[tuple[date, str]]] = {}
    known: dict[str, list[tuple[date, date, str]]] = {}
    for iid, reaction, filed, source, proxy in wanted.select(
        "instrument_id", "reaction_session", "filing_date", "source", "proxy"
    ).iter_rows():
        reactions.setdefault(iid, []).append((reaction, source))
        known.setdefault(iid, []).append((_known_on(reaction, filed, proxy), reaction, source))
    for rows in (*reactions.values(), *known.values()):
        rows.sort()

    first = min([keys.get_column("d1").min(), *wanted.get_column("reaction_session")])  # pyright: ignore[reportArgumentType, reportCallIssue]
    last = max([keys.get_column("session").max(), *wanted.get_column("reaction_session")])  # pyright: ignore[reportArgumentType, reportCallIssue]
    number = {d: i for i, d in enumerate(calendar.sessions_in_range(first, last))}

    out: list[tuple[Any, ...]] = []
    for day, d1, iid in keys.select("session", "d1", "instrument_id").iter_rows():
        before = _last(known.get(iid, []), d1)
        after = _next(reactions.get(iid, []), day)
        out.append(
            (
                day,
                iid,
                None if before is None else number[d1] - number[before[0]],
                None if before is None else before[1],
                None if after is None else number[after[0]] - number[d1],
                None if after is None else after[1],
            )
        )
    schema = {"session": pl.Date, "instrument_id": pl.String}
    return pl.DataFrame(out, schema=schema | {c.name: t for t, c in EARNINGS}, orient="row")


def _last(known: Sequence[tuple[date, date, str]], d1: date) -> tuple[date, str] | None:
    """Latest reaction session among the announcements known at the close of `d1`."""
    end = bisect.bisect_right(known, d1, key=lambda x: x[0])
    return max(((r, s) for _, r, s in known[:end]), default=None)


def _next(reactions: Sequence[tuple[date, str]], day: date) -> tuple[date, str] | None:
    i = bisect.bisect_left(reactions, day, key=lambda x: x[0])
    return reactions[i] if i < len(reactions) else None
