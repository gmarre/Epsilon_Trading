"""The owner's confirmation of the breakouts of the inventory (D90, ADR 0108).

A sample of breakouts and counter-examples is written once (`noam lab breakouts --draw`) and
shown mixed, blind: no route says which rows the engine took for a breakout. For each one
the owner sees the daily bars up to the session D included, never after, and answers whether
D breaks out of a consolidation. A changed answer ends the previous one, never erased.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

import polars as pl
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from noam.core.calendar import TradingCalendar
from noam.core.clock import Clock
from noam.lab import replay as rp
from noam.lab.breakouts import CONSOLIDATION

Verdict = Literal["yes", "no", "unsure"]
SHOWN_SESSIONS = 60  # daily bars shown, D included

metadata = sa.MetaData()

samples_table = sa.Table(
    "breakout_samples",
    metadata,
    sa.Column("id", sa.String(16), primary_key=True),
    sa.Column("dataset", sa.String(64), nullable=False),
    sa.Column("seed", sa.Integer, nullable=False),
    sa.Column("instrument_id", sa.String(64), nullable=False),
    sa.Column("ticker", sa.String(16), nullable=False),
    sa.Column("session", sa.String(10), nullable=False),
    sa.Column("stratum", sa.String(24), nullable=False),  # never served
    sa.Column("shown", sa.Integer, nullable=False),
    sa.Column("created_at", sa.String(32), nullable=False),
)
verdicts_table = sa.Table(
    "breakout_verdicts",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("sample_id", sa.String(16), nullable=False, index=True),
    sa.Column("verdict", sa.String(8), nullable=False),
    sa.Column("note", sa.Text, nullable=True),
    sa.Column("created_at", sa.String(32), nullable=False),
    sa.Column("ended_at", sa.String(32), nullable=True),
)


class CheckNotFound(LookupError):
    pass


def sample_id(instrument_id: str, session: date) -> str:
    digest = hashlib.sha256(f"{instrument_id}|{session}".encode()).hexdigest()
    return f"c{digest[:10]}"


class BreakoutCheckStore:
    def __init__(
        self,
        engine: Engine,
        clock: Clock,
        calendar: TradingCalendar,
        store: Callable[[str], Path],
    ) -> None:
        """`store(dataset)`: folder of the feature store of a dataset (its daily bars)."""
        self.engine = engine
        self.clock = clock
        self.calendar = calendar
        self.store = store
        metadata.create_all(engine)

    def add_sample(self, sample: pl.DataFrame, dataset: str, seed: int) -> int:
        """Writes the rows not drawn yet (session, instrument_id, ticker, stratum, shown)."""
        now = self._now()
        with self.engine.begin() as conn:
            known = {r[0] for r in conn.execute(sa.select(samples_table.c.id))}
            start = conn.execute(sa.select(sa.func.count()).select_from(samples_table)).scalar()
            rows: list[dict[str, Any]] = []
            for r in sample.sort("shown").iter_rows(named=True):
                sid = sample_id(r["instrument_id"], r["session"])
                if sid in known:
                    continue
                rows.append(
                    {
                        "id": sid,
                        "dataset": dataset,
                        "seed": seed,
                        "instrument_id": r["instrument_id"],
                        "ticker": r["ticker"],
                        "session": r["session"].isoformat(),
                        "stratum": r["stratum"],
                        "shown": int(start or 0) + len(rows),
                        "created_at": now,
                    }
                )
            if rows:
                conn.execute(samples_table.insert(), rows)
        return len(rows)

    def list(self) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            rows = conn.execute(sa.select(samples_table).order_by(samples_table.c.shown)).all()
            current = self._current(conn)
        return [
            {
                "id": r.id,
                "ticker": r.ticker,
                "session": date.fromisoformat(r.session),
                "verdict": current.get(r.id, {}).get("verdict"),
            }
            for r in rows
        ]

    def state(self, check_id: str) -> dict[str, Any]:
        with self.engine.begin() as conn:
            row = conn.execute(
                sa.select(samples_table).where(samples_table.c.id == check_id)
            ).one_or_none()
            if row is None:
                raise CheckNotFound(f"cassure inconnue : {check_id}")
            current = self._current(conn, check_id).get(check_id)
        d = date.fromisoformat(row.session)
        first = self.calendar.session_offset(d, -(SHOWN_SESSIONS - 1))
        rows = rp.daily_rows(self.store(row.dataset), row.instrument_id, first, d)
        return {
            "id": row.id,
            "ticker": row.ticker,
            "session": d,
            "consolidation_first": self.calendar.session_offset(d, -CONSOLIDATION),
            "consolidation_last": self.calendar.previous_session(d),
            "bars": rp.chart_bars(rows, d),
            "verdict": None if current is None else current["verdict"],
            "note": None if current is None else current["note"],
        }

    def set_verdict(self, check_id: str, verdict: Verdict, note: str | None) -> dict[str, Any]:
        now = self._now()
        with self.engine.begin() as conn:
            known = conn.execute(
                sa.select(samples_table.c.id).where(samples_table.c.id == check_id)
            ).one_or_none()
            if known is None:
                raise CheckNotFound(f"cassure inconnue : {check_id}")
            conn.execute(
                verdicts_table.update()
                .where(
                    (verdicts_table.c.sample_id == check_id) & verdicts_table.c.ended_at.is_(None)
                )
                .values(ended_at=now)
            )
            conn.execute(
                verdicts_table.insert().values(
                    sample_id=check_id,
                    verdict=verdict,
                    note=(note or "").strip() or None,
                    created_at=now,
                )
            )
        return self.state(check_id)

    def _current(self, conn: sa.Connection, check_id: str | None = None) -> dict[str, Any]:
        q = sa.select(verdicts_table).where(verdicts_table.c.ended_at.is_(None))
        if check_id is not None:
            q = q.where(verdicts_table.c.sample_id == check_id)
        return {r.sample_id: {"verdict": r.verdict, "note": r.note} for r in conn.execute(q).all()}

    def _now(self) -> str:
        return self.clock.now().isoformat()
