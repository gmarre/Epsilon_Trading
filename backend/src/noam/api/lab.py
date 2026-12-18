"""Views of the laboratory (ADR 0104): the dataset of the candidates, on the training only.

Nothing is computed for the application alone: `noam.lab.views` aggregates the table, and
`noam.lab.day` and `noam.lab.review` read the files the dataset was made from.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from datetime import date
from pathlib import Path
from threading import RLock
from typing import Any

import polars as pl

from noam.api.setup_charts import setup_chart, sides
from noam.core.calendar import xnys
from noam.lab.day import DayBuilder, store_rows
from noam.lab.lines import lines_at_d1
from noam.lab.review import review_charts, reviewed_sessions
from noam.lab.views import LabNotFound, LabTable, Reading, dataset_dir

DATASET = "candidates_v1"
CACHED = 32  # days and reviews kept


class LabViews:
    """One table and the last days asked for; read again when the dataset is rebuilt."""

    def __init__(self, data_root: Path, strategies_root: Path, name: str = DATASET) -> None:
        self.data_root = data_root
        self.strategies_root = strategies_root
        self.name = name
        self.calendar = xnys()
        self._lock = RLock()
        self._stamp: tuple[int, ...] = ()
        self._table: LabTable | None = None
        self._days: DayBuilder | None = None
        self._cache: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()

    def _load(self) -> LabTable:
        with self._lock:
            folder = dataset_dir(self.data_root)
            files = [folder / f"{self.name}{end}" for end in (".parquet", "_manifest.json")]
            stamp = tuple(f.stat().st_mtime_ns for f in files if f.is_file())
            if self._table is None or stamp != self._stamp:
                self._table = LabTable(folder, self.name)
                self._stamp, self._days = stamp, None
                self._cache.clear()
            return self._table

    def _store(self, table: LabTable) -> Path:
        return self.data_root / "features" / str(table.manifest["feature_store"])

    def _builder(self, table: LabTable) -> DayBuilder:
        with self._lock:
            if self._days is None or self._days.table is not table:
                self._days = DayBuilder(self.data_root, table, self.calendar)
            return self._days

    def _cached(
        self, table: LabTable, key: tuple[Any, ...], make: Callable[[], dict[str, Any]]
    ) -> dict[str, Any]:
        """Made out of the lock: a day held for weeks reads one file per session, and the
        other screens do not wait for it."""
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        value = make()
        with self._lock:
            if table is self._table:
                self._cache[key] = value
                if len(self._cache) > CACHED:
                    self._cache.popitem(last=False)
        return value

    def dataset(self) -> dict[str, Any]:
        return self._load().dataset(reviewed_sessions(self.data_root))

    def measure(
        self, key: str, reading: Reading, year: int | None, sa: float | None
    ) -> dict[str, Any]:
        return self._load().measure(key, reading, year=year, sa=sa)

    def correlations(self) -> dict[str, Any]:
        return self._load().correlations

    def months(self, reading: Reading) -> dict[str, Any]:
        return self._load().months(reading)

    def candidates(
        self, reading: Reading, session: date | None, month: str | None, status: str | None
    ) -> dict[str, Any]:
        return self._load().candidates(reading, session=session, month=month, status=status)

    def day(self, instrument_id: str, session: date, reading: Reading) -> dict[str, Any]:
        table = self._load()
        return self._cached(
            table,
            ("day", instrument_id, session, reading.prefix),
            lambda: self._builder(table).day(instrument_id, session, reading),
        )

    def lines(self, instrument_id: str, session: date) -> dict[str, Any]:
        """Resistance lines of a stock for D: rows up to D-1 only, at the scale of D, as on the
        charts of the review (D84, ADR 0033)."""
        table = self._load()
        if not (table.start <= session <= table.end and self.calendar.is_session(session)):
            raise LabNotFound(f"le {session} n'est pas une séance de l'entraînement")
        rows = store_rows(self._store(table), [instrument_id], date.min, session)
        before = rows.filter(pl.col("session") < session)
        if before.height == 0:
            raise LabNotFound(f"{instrument_id} : aucune séance avant le {session}")
        # only its split factor is read on D; without a row, the one of the last session
        factor = float(rows.item(-1, "adj_factor"))
        return {
            "instrument_id": instrument_id,
            "session": session,
            "lines": lines_at_d1(before, factor),
        }

    def review(self, session: date) -> dict[str, Any]:
        """The sessions drawn for the labels only."""
        table = self._load()
        if session not in reviewed_sessions(self.data_root):
            raise LabNotFound(f"la séance du {session} n'est pas à étiqueter (`noam lab sessions`)")

        def make() -> dict[str, Any]:
            charts = review_charts(
                table, self._store(table), self.strategies_root, self.calendar, session
            )
            beside = sides(table, self.calendar, session)
            return {**charts, "items": [{**item, **beside} for item in charts["items"]]}

        return self._cached(table, ("review", session), make)

    def chart(self, instrument_id: str, session: date) -> dict[str, Any]:
        """One stock on any session of the training, as in a review (D84, ADR 0105)."""
        table = self._load()
        return self._cached(
            table,
            ("chart", instrument_id, session),
            lambda: setup_chart(
                table,
                self._store(table),
                self.strategies_root,
                self.calendar,
                instrument_id,
                session,
            ),
        )
