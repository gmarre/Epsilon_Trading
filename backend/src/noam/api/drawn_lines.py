"""Resistance lines drawn by the owner on the charts to label, in SQLite (D84, ADR 0033).

Two points (date, price) on a daily chart that ends at D-1: they will be compared with the
computed line (`noam.lab.lines`). Made by hand, they cannot be regenerated: they live in
`DATA_ROOT/db/noam.sqlite`, never in the repository. Prices are those of the chart, at the
scale of D.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine

from noam.api.setup_labels import TRAIN_END, TRAIN_START
from noam.core.clock import Clock

lines_metadata = sa.MetaData()

lines_table = sa.Table(
    "setup_lines",
    lines_metadata,
    sa.Column("session", sa.String(10), primary_key=True),  # D, the day after the chart
    sa.Column("instrument_id", sa.String(64), primary_key=True),
    sa.Column("symbol", sa.String(16), nullable=False),
    sa.Column("start_date", sa.String(10), nullable=False),
    sa.Column("start_price", sa.Float, nullable=False),
    sa.Column("end_date", sa.String(10), nullable=False),
    sa.Column("end_price", sa.Float, nullable=False),
    sa.Column("drawn_at", sa.String(32), nullable=False),
)


class LineRefused(ValueError):
    """Not a line of a chart of the training."""


@dataclass(frozen=True)
class Point:
    date: date
    price: float


@dataclass(frozen=True)
class DrawnLine:
    session: date
    instrument_id: str
    symbol: str
    start: Point
    end: Point
    drawn_at: datetime


class DrawnLineStore:
    def __init__(self, engine: Engine, clock: Clock) -> None:
        self.engine = engine
        self.clock = clock
        lines_metadata.create_all(engine)

    def list(self, session: date | None = None) -> list[DrawnLine]:
        query = sa.select(lines_table).order_by(lines_table.c.session, lines_table.c.instrument_id)
        if session is not None:
            query = query.where(lines_table.c.session == session.isoformat())
        with self.engine.begin() as conn:
            return [_line(r) for r in conn.execute(query).all()]

    def save(
        self, session: date, instrument_id: str, *, symbol: str, points: tuple[Point, Point]
    ) -> DrawnLine:
        """One line per chart: a new one replaces the previous one. The points may come in any
        order."""
        if not TRAIN_START <= session <= TRAIN_END:
            raise LineRefused(
                f"traits sur l'entraînement seulement ({TRAIN_START} → {TRAIN_END}, D62) : "
                f"{session} refusé"
            )
        start, end = sorted(points, key=lambda p: p.date)
        if start.date == end.date:
            raise LineRefused("les deux points doivent être à des dates différentes")
        if end.date >= session:
            raise LineRefused(f"le graphique s'arrête avant la séance du {session}")
        line = DrawnLine(session, instrument_id, symbol, start, end, self.clock.now())
        values = {
            "symbol": symbol,
            "start_date": start.date.isoformat(),
            "start_price": start.price,
            "end_date": end.date.isoformat(),
            "end_price": end.price,
            "drawn_at": line.drawn_at.isoformat(),
        }
        statement = insert(lines_table).values(
            session=session.isoformat(), instrument_id=instrument_id, **values
        )
        with self.engine.begin() as conn:
            conn.execute(
                statement.on_conflict_do_update(
                    index_elements=[lines_table.c.session, lines_table.c.instrument_id],
                    set_=values,
                )
            )
        return line

    def delete(self, session: date, instrument_id: str) -> bool:
        """False when there was no line."""
        with self.engine.begin() as conn:
            result = conn.execute(
                lines_table.delete().where(
                    lines_table.c.session == session.isoformat(),
                    lines_table.c.instrument_id == instrument_id,
                )
            )
        return result.rowcount > 0


def _line(row: sa.Row[Any]) -> DrawnLine:
    return DrawnLine(
        session=date.fromisoformat(row.session),
        instrument_id=row.instrument_id,
        symbol=row.symbol,
        start=Point(date.fromisoformat(row.start_date), row.start_price),
        end=Point(date.fromisoformat(row.end_date), row.end_price),
        drawn_at=datetime.fromisoformat(row.drawn_at),
    )
