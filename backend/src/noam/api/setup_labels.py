"""Labels of the setup review, in SQLite (laboratory, ADR 0104).

The owner looks at daily charts that end at D-1 and answers yes, no or so-so: is it a
consolidation worth a breakout entry on D? The answers are made by hand and cannot be
regenerated: they live in `DATA_ROOT/db/noam.sqlite`, never in the repository.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal, cast

import sqlalchemy as sa
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import Engine

from noam.core.clock import Clock

SetupAnswer = Literal["yes", "no", "maybe"]

# D62: the labels feed the learning, so they are taken on the training only.
TRAIN_START = date(2018, 1, 1)
TRAIN_END = date(2022, 12, 31)

labels_metadata = sa.MetaData()

labels_table = sa.Table(
    "setup_labels",
    labels_metadata,
    sa.Column("session", sa.String(10), primary_key=True),  # D, the day after the chart
    sa.Column("instrument_id", sa.String(64), primary_key=True),
    sa.Column("symbol", sa.String(16), nullable=False),
    sa.Column("answer", sa.String(8), nullable=False),
    # the rules or the measures were visible when the answer was given: not a blind label
    sa.Column("rules_shown", sa.Boolean, nullable=False),
    sa.Column("labelled_at", sa.String(32), nullable=False),
)


class OutsideTraining(ValueError):
    """A label on the test or the validation period (D62)."""


@dataclass(frozen=True)
class SetupLabel:
    session: date
    instrument_id: str
    symbol: str
    answer: SetupAnswer
    rules_shown: bool
    labelled_at: datetime


class LabelStore:
    def __init__(self, engine: Engine, clock: Clock) -> None:
        self.engine = engine
        self.clock = clock
        labels_metadata.create_all(engine)

    def list(self, session: date | None = None) -> list[SetupLabel]:
        query = sa.select(labels_table).order_by(
            labels_table.c.session, labels_table.c.instrument_id
        )
        if session is not None:
            query = query.where(labels_table.c.session == session.isoformat())
        with self.engine.begin() as conn:
            return [_label(r) for r in conn.execute(query).all()]

    def save(
        self,
        session: date,
        instrument_id: str,
        *,
        symbol: str,
        answer: SetupAnswer,
        rules_shown: bool,
    ) -> SetupLabel:
        """One answer per chart: a new one replaces the previous one. A chart once labelled
        with the rules in sight never becomes a blind label again."""
        if not TRAIN_START <= session <= TRAIN_END:
            raise OutsideTraining(
                f"étiquettes sur l'entraînement seulement ({TRAIN_START} → {TRAIN_END}, D62) : "
                f"{session} refusé"
            )
        now = self.clock.now()
        statement = insert(labels_table).values(
            session=session.isoformat(),
            instrument_id=instrument_id,
            symbol=symbol,
            answer=answer,
            rules_shown=rules_shown,
            labelled_at=now.isoformat(),
        )
        statement = statement.on_conflict_do_update(
            index_elements=[labels_table.c.session, labels_table.c.instrument_id],
            set_={
                "symbol": statement.excluded.symbol,
                "answer": statement.excluded.answer,
                "rules_shown": sa.or_(labels_table.c.rules_shown, statement.excluded.rules_shown),
                "labelled_at": statement.excluded.labelled_at,
            },
        )
        with self.engine.begin() as conn:
            conn.execute(statement)
            row = conn.execute(
                sa.select(labels_table).where(
                    labels_table.c.session == session.isoformat(),
                    labels_table.c.instrument_id == instrument_id,
                )
            ).one()
        return _label(row)

    def delete(self, session: date, instrument_id: str) -> bool:
        """False when there was no label."""
        with self.engine.begin() as conn:
            result = conn.execute(
                labels_table.delete().where(
                    labels_table.c.session == session.isoformat(),
                    labels_table.c.instrument_id == instrument_id,
                )
            )
        return result.rowcount > 0


def _label(row: sa.Row[Any]) -> SetupLabel:
    return SetupLabel(
        session=date.fromisoformat(row.session),
        instrument_id=row.instrument_id,
        symbol=row.symbol,
        answer=cast(SetupAnswer, row.answer),
        rules_shown=bool(row.rules_shown),
        labelled_at=datetime.fromisoformat(row.labelled_at),
    )
