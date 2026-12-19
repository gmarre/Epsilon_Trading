"""When the server first showed what ends a blind review of a chart (D85, ADR 0105).

An answer, a drawn line or a note on the chart of a stock for a day D is blind only if it was
saved before the server first showed, for that stock, either the lines of the engine for D
(`GET /lab/lines`, the horizontal pivots appear with them) or the bar of D (any chart that
goes up to D or beyond: `/lab/charts`, `/lab/review`, `/lab/days`). The server records these
instants itself, the first time only: the mark does not depend on what the application says
and survives a reload. Kept in `DATA_ROOT/db/noam.sqlite` with the labels.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, datetime
from typing import Literal

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine

from noam.core.clock import Clock

RevealKind = Literal["lines", "bars"]

reveals_metadata = sa.MetaData()

reveals_table = sa.Table(
    "setup_reveals",
    reveals_metadata,
    sa.Column("instrument_id", sa.String(64), primary_key=True),
    # `lines`: the session D of the lines; `bars`: the last bar shown
    sa.Column("session", sa.String(10), primary_key=True),
    sa.Column("kind", sa.String(8), primary_key=True),
    sa.Column("shown_at", sa.String(32), nullable=False),
)

Chart = tuple[date, str]
"""A chart to label: (D, instrument_id)."""


class RevealStore:
    def __init__(self, engine: Engine, clock: Clock) -> None:
        self.engine = engine
        self.clock = clock
        reveals_metadata.create_all(engine)

    def lines_shown(self, instrument_id: str, session: date) -> None:
        """The lines of the engine for D were served (the pivots are shown with them)."""
        self._record([(instrument_id, session, "lines")])

    def bars_shown(self, shown: Iterable[tuple[str, date]]) -> None:
        """Charts were served: for each stock, its bars up to the given session."""
        self._record([(iid, last, "bars") for iid, last in shown])

    def _record(self, rows: list[tuple[str, date, RevealKind]]) -> None:
        if not rows:
            return
        at = self.clock.now().isoformat()
        values = [
            {"instrument_id": iid, "session": day.isoformat(), "kind": kind, "shown_at": at}
            for iid, day, kind in rows
        ]
        with self.engine.begin() as conn:
            conn.execute(insert(reveals_table).values(values).on_conflict_do_nothing())

    def first_shown(self, charts: Iterable[Chart]) -> dict[Chart, datetime]:
        """For each chart, when its blind review ended; absent while it has not."""
        wanted = set(charts)
        ids = sorted({iid for _, iid in wanted})
        if not ids:
            return {}
        query = sa.select(reveals_table).where(reveals_table.c.instrument_id.in_(ids))
        with self.engine.begin() as conn:
            rows = conn.execute(query).all()
        lines: dict[Chart, datetime] = {}
        bars: dict[str, list[tuple[date, datetime]]] = defaultdict(list)
        for row in rows:
            day, at = date.fromisoformat(row.session), datetime.fromisoformat(row.shown_at)
            if row.kind == "lines":
                lines[(day, row.instrument_id)] = at
            else:
                bars[row.instrument_id].append((day, at))
        out: dict[Chart, datetime] = {}
        for chart in wanted:
            day, iid = chart
            seen = [at for last, at in bars.get(iid, []) if last >= day]
            if chart in lines:
                seen.append(lines[chart])
            if seen:
                out[chart] = min(seen)
        return out


def is_blind(saved_at: datetime, shown_at: datetime | None) -> bool:
    """Saved strictly before the server showed anything that ends the blind review."""
    return shown_at is None or saved_at < shown_at
