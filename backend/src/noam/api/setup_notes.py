"""Quick labels and comments of the setup review, in SQLite (D84, ADR 0105).

What the owner says of a chart beside the answer (`setup_labels`) and the drawn resistance
(`drawn_lines`). Made by hand, they cannot be regenerated: they live in
`DATA_ROOT/db/noam.sqlite`, never in the repository.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal, cast, get_args

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine

from noam.api.setup_labels import TRAIN_END, TRAIN_START, OutsideTraining
from noam.core.clock import Clock

SetupTag = Literal["ascending_flag", "descending_flag", "flat_base", "triangle", "other"]
SeenWhen = Literal["too_early", "too_late"]
TAGS: tuple[str, ...] = get_args(SetupTag)

notes_metadata = sa.MetaData()

notes_table = sa.Table(
    "setup_notes",
    notes_metadata,
    sa.Column("session", sa.String(10), primary_key=True),  # D, the day after the chart
    sa.Column("instrument_id", sa.String(64), primary_key=True),
    sa.Column("symbol", sa.String(16), nullable=False),
    sa.Column("comment", sa.Text, nullable=False),
    sa.Column("tags", sa.Text, nullable=False),  # JSON list, in the order of TAGS
    sa.Column("seen", sa.String(16)),
    sa.Column("seen_sessions", sa.Integer),
    sa.Column("noted_at", sa.String(32), nullable=False),
)


@dataclass(frozen=True)
class Timing:
    """The right day comes `sessions` after D (`too_early`) or before it (`too_late`)."""

    seen: SeenWhen
    sessions: int


@dataclass(frozen=True)
class SetupNote:
    session: date
    instrument_id: str
    symbol: str
    comment: str
    tags: list[SetupTag]
    timing: Timing | None
    noted_at: datetime


class NoteStore:
    def __init__(self, engine: Engine, clock: Clock) -> None:
        self.engine = engine
        self.clock = clock
        notes_metadata.create_all(engine)

    def list(self, session: date | None = None) -> list[SetupNote]:
        query = sa.select(notes_table).order_by(notes_table.c.session, notes_table.c.instrument_id)
        if session is not None:
            query = query.where(notes_table.c.session == session.isoformat())
        with self.engine.begin() as conn:
            return [_note(r) for r in conn.execute(query).all()]

    def save(
        self,
        session: date,
        instrument_id: str,
        *,
        symbol: str,
        comment: str,
        tags: Sequence[SetupTag],
        timing: Timing | None,
    ) -> SetupNote:
        """One note per chart: a new one replaces the previous one as a whole."""
        if not TRAIN_START <= session <= TRAIN_END:
            raise OutsideTraining(
                f"notes sur l'entraînement seulement ({TRAIN_START} → {TRAIN_END}, D62) : "
                f"{session} refusé"
            )
        kept = sorted(set(tags), key=TAGS.index)
        note = SetupNote(session, instrument_id, symbol, comment, kept, timing, self.clock.now())
        values = {
            "symbol": symbol,
            "comment": comment,
            "tags": json.dumps(kept),
            "seen": None if timing is None else timing.seen,
            "seen_sessions": None if timing is None else timing.sessions,
            "noted_at": note.noted_at.isoformat(),
        }
        statement = insert(notes_table).values(
            session=session.isoformat(), instrument_id=instrument_id, **values
        )
        with self.engine.begin() as conn:
            conn.execute(
                statement.on_conflict_do_update(
                    index_elements=[notes_table.c.session, notes_table.c.instrument_id],
                    set_=values,
                )
            )
        return note

    def delete(self, session: date, instrument_id: str) -> bool:
        """False when there was no note."""
        with self.engine.begin() as conn:
            result = conn.execute(
                notes_table.delete().where(
                    notes_table.c.session == session.isoformat(),
                    notes_table.c.instrument_id == instrument_id,
                )
            )
        return result.rowcount > 0


def _note(row: sa.Row[Any]) -> SetupNote:
    return SetupNote(
        session=date.fromisoformat(row.session),
        instrument_id=row.instrument_id,
        symbol=row.symbol,
        comment=row.comment,
        tags=cast(list[SetupTag], json.loads(row.tags)),
        timing=None if row.seen is None else Timing(cast(SeenWhen, row.seen), row.seen_sessions),
        noted_at=datetime.fromisoformat(row.noted_at),
    )
