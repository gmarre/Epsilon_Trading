"""Lines drawn by the owner on the charts to label, in SQLite (D84, ADR 0033, ADR 0106).

Two points (date, price) on a daily chart that ends at D-1: they will be compared with the
computed line (`noam.lab.lines`). Made by hand, they cannot be regenerated: they live in
`DATA_ROOT/db/noam.sqlite`, never in the repository. Prices are those of the chart, at the
scale of D. Each point records whether it was snapped to a candle (`snapped`, null for the
lines saved before the flag existed, ADR 0105 amendment of 21/12/2026).

Up to three lines per chart, one per slot (23/12/2026): the resistance, and two supports,
the low of the consolidation and a wider one (`kind`, `role`). A line drawn again or erased is
kept, with when and why it ended: which one was in view at each moment can be told. The table
`setup_lines` (one resistance per chart, before 23/12) is copied once into `drawn_lines` and
then left as it is, never written or erased.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from noam.api.setup_labels import TRAIN_END, TRAIN_START
from noam.core.clock import Clock

LineKind = Literal["resistance", "support"]
SupportRole = Literal["consolidation_low", "wider"]
RESISTANCE: LineKind = "resistance"
ROLES: tuple[SupportRole, ...] = ("consolidation_low", "wider")

lines_metadata = sa.MetaData()

# before 23/12/2026: one resistance per chart; kept as it is, read once (_copy_old_lines)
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
    sa.Column("start_snapped", sa.Boolean, nullable=True),
    sa.Column("end_snapped", sa.Boolean, nullable=True),
)
# columns added after setup_lines was first created: added in place, null for the old rows
ADDED_COLUMNS = ("start_snapped", "end_snapped")

drawn_table = sa.Table(
    "drawn_lines",
    lines_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("session", sa.String(10), nullable=False),
    sa.Column("instrument_id", sa.String(64), nullable=False),
    sa.Column("symbol", sa.String(16), nullable=False),
    sa.Column("kind", sa.String(12), nullable=False),
    sa.Column("role", sa.String(20), nullable=True),
    sa.Column("start_date", sa.String(10), nullable=False),
    sa.Column("start_price", sa.Float, nullable=False),
    sa.Column("start_snapped", sa.Boolean, nullable=True),
    sa.Column("end_date", sa.String(10), nullable=False),
    sa.Column("end_price", sa.Float, nullable=False),
    sa.Column("end_snapped", sa.Boolean, nullable=True),
    sa.Column("drawn_at", sa.String(32), nullable=False),
    sa.Column("ended_at", sa.String(32), nullable=True),
    sa.Column("ended", sa.String(10), nullable=True),  # replaced | deleted
    sa.Index("ix_drawn_lines_chart", "session", "instrument_id"),
)


class LineRefused(ValueError):
    """Not a line of a chart of the training, or a type the slots do not know."""


@dataclass(frozen=True)
class Point:
    date: date
    price: float
    snapped: bool | None = None  # on a candle (magnet) or free; None when not sent


@dataclass(frozen=True)
class DrawnLine:
    session: date
    instrument_id: str
    symbol: str
    start: Point
    end: Point
    drawn_at: datetime
    kind: LineKind = RESISTANCE
    role: SupportRole | None = None
    id: int | None = None
    ended_at: datetime | None = None
    ended: str | None = None


def check_slot(kind: str, role: str | None) -> None:
    """A resistance has no role; a support has one of ROLES."""
    if kind == RESISTANCE:
        if role is not None:
            raise LineRefused("une résistance n'a pas de rôle")
    elif kind == "support":
        if role not in ROLES:
            raise LineRefused(f"support : rôle {role!r} inconnu ({', '.join(ROLES)})")
    else:
        raise LineRefused(f"type de trait inconnu : {kind!r}")


class DrawnLineStore:
    def __init__(self, engine: Engine, clock: Clock) -> None:
        self.engine = engine
        self.clock = clock
        lines_metadata.create_all(engine)
        _add_missing_columns(engine)
        _copy_old_lines(engine)

    def list(self, session: date | None = None, *, history: bool = False) -> list[DrawnLine]:
        """The lines in view; with `history`, also those drawn again or erased."""
        query = sa.select(drawn_table).order_by(
            drawn_table.c.session, drawn_table.c.instrument_id, drawn_table.c.id
        )
        if session is not None:
            query = query.where(drawn_table.c.session == session.isoformat())
        if not history:
            query = query.where(drawn_table.c.ended.is_(None))
        with self.engine.begin() as conn:
            return [_line(r) for r in conn.execute(query).all()]

    def save(
        self,
        session: date,
        instrument_id: str,
        *,
        symbol: str,
        points: tuple[Point, Point],
        kind: str = RESISTANCE,
        role: str | None = None,
    ) -> DrawnLine:
        """One line per chart and slot: a new one replaces the one in view, which is kept. The
        points may come in any order."""
        check_slot(kind, role)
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
        now = self.clock.now()
        with self.engine.begin() as conn:
            self._end(conn, session, instrument_id, kind, role, now, "replaced")
            row_id = conn.execute(
                drawn_table.insert().values(
                    session=session.isoformat(),
                    instrument_id=instrument_id,
                    symbol=symbol,
                    kind=kind,
                    role=role,
                    start_date=start.date.isoformat(),
                    start_price=start.price,
                    start_snapped=start.snapped,
                    end_date=end.date.isoformat(),
                    end_price=end.price,
                    end_snapped=end.snapped,
                    drawn_at=now.isoformat(),
                )
            ).inserted_primary_key
        return DrawnLine(
            session,
            instrument_id,
            symbol,
            start,
            end,
            now,
            kind,  # pyright: ignore[reportArgumentType]
            role,  # pyright: ignore[reportArgumentType]
            None if row_id is None else int(row_id[0]),
        )

    def delete(
        self, session: date, instrument_id: str, kind: str = RESISTANCE, role: str | None = None
    ) -> bool:
        """The line of this slot is no longer in view (kept); False when there was none."""
        check_slot(kind, role)
        with self.engine.begin() as conn:
            return self._end(conn, session, instrument_id, kind, role, self.clock.now(), "deleted")

    @staticmethod
    def _end(
        conn: sa.Connection,
        session: date,
        instrument_id: str,
        kind: str,
        role: str | None,
        at: datetime,
        why: str,
    ) -> bool:
        role_is = drawn_table.c.role.is_(None) if role is None else drawn_table.c.role == role
        result = conn.execute(
            drawn_table.update()
            .where(
                (drawn_table.c.session == session.isoformat())
                & (drawn_table.c.instrument_id == instrument_id)
                & (drawn_table.c.kind == kind)
                & role_is
                & drawn_table.c.ended.is_(None)
            )
            .values(ended_at=at.isoformat(), ended=why)
        )
        return result.rowcount > 0


def _add_missing_columns(engine: Engine) -> None:
    """Migration of a setup_lines created before ADDED_COLUMNS: SQLite adds a nullable column in
    place, the existing rows get null."""
    with engine.begin() as conn:
        present = {c["name"] for c in sa.inspect(conn).get_columns(lines_table.name)}
        for name in ADDED_COLUMNS:
            if name not in present:
                column = lines_table.c[name]
                conn.execute(
                    sa.text(
                        f"ALTER TABLE {lines_table.name} ADD COLUMN {name} "
                        f"{column.type.compile(dialect=engine.dialect)}"
                    )
                )


def _copy_old_lines(engine: Engine) -> None:
    """The resistances of setup_lines, copied into drawn_lines with their instant, once: a line
    already there (same chart, same instant) is not copied again. setup_lines is not changed."""
    with engine.begin() as conn:
        old = conn.execute(sa.select(lines_table)).all()
        if not old:
            return
        done = {
            (r.session, r.instrument_id, r.drawn_at)
            for r in conn.execute(
                sa.select(
                    drawn_table.c.session, drawn_table.c.instrument_id, drawn_table.c.drawn_at
                ).where(drawn_table.c.kind == RESISTANCE)
            )
        }
        rows = [
            {
                "session": r.session,
                "instrument_id": r.instrument_id,
                "symbol": r.symbol,
                "kind": RESISTANCE,
                "role": None,
                "start_date": r.start_date,
                "start_price": r.start_price,
                "start_snapped": r.start_snapped,
                "end_date": r.end_date,
                "end_price": r.end_price,
                "end_snapped": r.end_snapped,
                "drawn_at": r.drawn_at,
            }
            for r in old
            if (r.session, r.instrument_id, r.drawn_at) not in done
        ]
        if rows:
            conn.execute(drawn_table.insert(), rows)


def _line(row: sa.Row[Any]) -> DrawnLine:
    return DrawnLine(
        session=date.fromisoformat(row.session),
        instrument_id=row.instrument_id,
        symbol=row.symbol,
        start=Point(date.fromisoformat(row.start_date), row.start_price, row.start_snapped),
        end=Point(date.fromisoformat(row.end_date), row.end_price, row.end_snapped),
        drawn_at=datetime.fromisoformat(row.drawn_at),
        kind=row.kind,
        role=row.role,
        id=row.id,
        ended_at=None if row.ended_at is None else datetime.fromisoformat(row.ended_at),
        ended=row.ended,
    )
