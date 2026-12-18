"""Chart of one stock on any session of the training (D84, ADR 0105): the review goes from a
day to the next on the same stock.

The chart is the one of `noam.lab.review`, up to D-1: neither a bar of D or later, nor a result.
"""

from __future__ import annotations

import copy
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.lab.day import store_rows
from noam.lab.review import BARS, review_charts
from noam.lab.views import LabNotFound, LabTable

IDENTITY = ("instrument_id", "ticker")


def sides(table: LabTable, calendar: TradingCalendar, session: date) -> dict[str, date | None]:
    """The sessions before and after, null out of the training."""
    before, after = calendar.previous_session(session), calendar.next_session(session)
    return {
        "previous_session": before if before >= table.start else None,
        "next_session": after if after <= table.end else None,
    }


def setup_chart(
    table: LabTable,
    store: Path,
    strategies_root: Path,
    calendar: TradingCalendar,
    instrument_id: str,
    session: date,
) -> dict[str, Any]:
    """A day the funnel did not keep the stock has no measure nor verdict of the V2 base."""
    if not (table.start <= session <= table.end and calendar.is_session(session)):
        raise LabNotFound(f"le {session} n'est pas une séance de l'entraînement")
    known = table.rows.filter(pl.col("instrument_id") == instrument_id)
    if known.height == 0:
        raise LabNotFound(f"{instrument_id} n'est dans aucune séance du jeu de données")
    d1 = calendar.previous_session(session)
    if store_rows(store, [instrument_id], calendar.session_offset(d1, -BARS), d1).height == 0:
        raise LabNotFound(f"{instrument_id} : aucune séance récente avant le {session}")
    row = known.filter(pl.col("session") == session)
    candidate = row.height == 1
    if not candidate:
        # a row of the table that only says which stock and which day
        row = known.head(1).select(
            pl.lit(session, t).alias(c)
            if c == "session"
            else (pl.col(c) if c in IDENTITY else pl.lit(None, t).alias(c))
            for c, t in known.schema.items()
        )
    one = copy.copy(table)
    one.rows = row
    item: dict[str, Any] = review_charts(one, store, strategies_root, calendar, session)["items"][0]
    if not candidate:
        item["measures"] = {}
        item["verdicts"] = [v for v in item["verdicts"] if v["key"] != "v2_base"]
    return {**item, **sides(table, calendar, session)}
