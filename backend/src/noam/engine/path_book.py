"""Paths of the filled signals of pass B, session by session (P1-10).

`PathBook` opens one path per tranche layout for each filled signal and advances every open
path through each session with the minute bars of its instrument and the daily context of
`path_context` (base/daily_adj: ticker of the session, official open and close, split
factor, values of D-1 for the management rules and HR-05, exit conditions at the close).
Only sessions up to the end of the run are read.

Outputs: `paths` (one row per path: the signal, the entry, the exit, MAE / MFE in R, flags)
and `events` (`trade_paths.parquet`: timed events in % of the remaining shares, without
quantities; pass C converts them).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path as FsPath
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.events.earnings import earnings_path
from noam.engine.paths import (
    Bars,
    Day,
    ManagementPlan,
    Path,
    Signal,
    bars_from_arrays,
)
from noam.engine.signals import FILLED
from noam.features import library as lib
from noam.features.evaluate import evaluate, prepare
from noam.features.expr.compiler import compile_expression
from noam.features.report import inputs
from noam.guards.earnings import review_sessions

FACTOR = "adj_factor"
DVOL = "D1.DVOL20"
SIGNAL_KEYS = (
    "session",
    "instrument_id",
    "ticker",
    "kind",
    "ghost_reason",
    "rank",
    "minute",
    "trigger",
    "trigger_type",
    "threshold",
    "stop",
    "fill_price",
    "flagged",
)
EVENT_SCHEMA: dict[str, Any] = {
    "path_id": pl.String,
    "seq": pl.Int32,
    "ts": pl.Datetime("us", "UTC"),
    "session": pl.Date,
    "day": pl.Int32,
    "kind": pl.String,
    "tranche": pl.Int32,
    "pct": pl.Float64,
    "price": pl.Float64,
    "order": pl.String,
    "scale": pl.Float64,
    "stop": pl.Float64,
    "flagged": pl.Boolean,
    "detail": pl.String,
    "volume": pl.Float64,
}


class EarningsMissing(FileNotFoundError):
    """HR-05 is enabled and events/earnings.parquet does not exist."""


def path_context(
    data_root: FsPath,
    calendar: TradingCalendar,
    instruments: Iterable[str],
    start: date,
    end: date,
    plan: ManagementPlan,
    warmup_sessions: int,
) -> pl.DataFrame:
    """session, instrument_id, ticker, open, close (adjusted), adj_factor, `prev:<name>`
    (adjusted values of the previous row of the instrument) and `close:<name>` (exit
    conditions), for start <= session <= end. Rows after `end` are never read."""
    ids = sorted(set(instruments))
    first = calendar.session_offset(
        calendar.next_session(start - timedelta(days=1)), -warmup_sessions
    )
    daily = inputs(data_root).daily
    years = [y for y in range(first.year, end.year + 1) if y in daily]
    programs = {f"prev:{k}": compile_expression(t, "daily") for k, t in plan.previous.items()}
    programs |= {
        f"close:{k}": compile_expression(t, "daily", want="bool") for k, t in plan.at_close.items()
    }
    columns = ["session", "instrument_id", "ticker", "open", "close", FACTOR]
    out_cols = [*columns, *programs]
    if not ids or not years:
        schema: dict[str, Any] = dict.fromkeys(out_cols, pl.Float64)
        schema |= {"session": pl.Date, "instrument_id": pl.String, "ticker": pl.String}
        schema |= {c: pl.Boolean for c in programs if c.startswith("close:")}
        return pl.DataFrame(schema=schema)
    frame = (
        pl.scan_parquet([daily[y] for y in years])
        .filter(pl.col("instrument_id").is_in(ids) & pl.col("session").is_between(first, end))
        .collect()
        .with_columns(pl.col("ticker").cast(pl.String))
    )
    frame = evaluate(prepare(frame, calendar), programs)
    prev: list[pl.Expr] = []
    for name, program in programs.items():
        if not name.startswith("prev:"):
            continue
        e = dict(program.scale).get(FACTOR, 0)
        adjusted = pl.col(name) * pl.col(FACTOR).pow(-e) if e else pl.col(name)
        prev.append(adjusted.shift(1).over(lib.GROUP).alias(name))
    return (
        frame.sort("instrument_id", "session")
        .with_columns(prev)
        .filter(pl.col("session") >= start)
        .select(out_cols)
    )


def signal_key(day: date, instrument_id: str, minute: int) -> str:
    return f"{day.isoformat()}:{instrument_id}:{minute}"


def signal_paths(
    plan: ManagementPlan, day: date, row: Mapping[str, Any], factor: float, open_ts: datetime
) -> list[Path]:
    """One started path per layout for a filled signal (`fill_price`, `stop`, `minute`,
    `instrument_id`, `flagged` and the DVOL20 of D-1 in `row`); `factor`: F(J1). A `layouts`
    value in `row` keeps these layouts only (`noam.lab`: the size is known at the signal)."""
    signal_id = signal_key(day, row["instrument_id"], int(row["minute"]))
    out: list[Path] = []
    for layout in row.get("layouts") or plan.layouts:
        sig = Signal(
            path_id=f"{signal_id}:{layout}",
            session=day,
            minute=int(row["minute"]),
            fill=float(row["fill_price"]),
            stop=float(row["stop"]),
            factor=factor,
            dollar_volume=None if row.get(DVOL) is None else float(row[DVOL]),
            flagged=bool(row.get("flagged") or False),
        )
        path = Path(plan, sig, layout)
        path.start(open_ts)
        out.append(path)
    return out


class PathBook:
    def __init__(
        self,
        plan: ManagementPlan,
        calendar: TradingCalendar,
        context: pl.DataFrame,
        reviews: pl.DataFrame,
        end: date,
    ) -> None:
        self.plan = plan
        self.calendar = calendar
        # the last session of the run: `end` itself, or the session before it (a weekend,
        # a holiday): the remaining paths close there (`period_end`)
        self.end = end if calendar.is_session(end) else calendar.previous_session(end)
        self.by_day = {
            k[0]: v
            for k, v in context.partition_by("session", as_dict=True).items()  # pyright: ignore[reportUnknownVariableType]
        }
        last = context.group_by("instrument_id").agg(pl.col("session").max())
        self.last_row: dict[str, date] = dict(last.iter_rows())
        self.reviews: set[tuple[str, date]] = {
            (iid, d) for iid, d in reviews.select("instrument_id", "review_session").iter_rows()
        }
        self.open: list[tuple[Path, str]] = []  # (path, instrument_id)
        self.done: list[tuple[Path, dict[str, Any]]] = []
        self.meta: dict[int, dict[str, Any]] = {}
        self.j1: dict[int, date] = {}
        self.today: list[tuple[Path, str, Day | None]] = []  # paths of the current session

    # --- tickers to read ------------------------------------------------------------------

    def held_tickers(self, day: date, extra: Iterable[str] = ()) -> set[str]:
        """Tickers at `day` of the instruments of open paths and of `extra`."""
        frame = self.by_day.get(day)
        if frame is None:
            return set()
        ids = {iid for _, iid in self.open} | set(extra)
        if not ids:
            return set()
        rows = frame.filter(pl.col("instrument_id").is_in(sorted(ids)))
        return set(rows.get_column("ticker").drop_nulls().to_list())

    def holdings(self, day: date, kind: str) -> pl.DataFrame:
        """instrument_id, ticker, factor, close and prev_close (adjusted) at `day` of the
        instruments of the open paths of `kind` (marks of pass C)."""
        schema: dict[str, Any] = {
            "instrument_id": pl.String,
            "ticker": pl.String,
            "factor": pl.Float64,
            "close": pl.Float64,
            "prev_close": pl.Float64,
        }
        ids = sorted({iid for path, iid in self.open if self.meta[id(path)].get("kind") == kind})
        frame = self.by_day.get(day)
        if not ids or frame is None:
            return pl.DataFrame(schema=schema)
        rows = frame.filter(pl.col("instrument_id").is_in(ids)).select(
            "instrument_id", "ticker", pl.col(FACTOR).alias("factor"), "close"
        )
        prev = self.by_day.get(self.calendar.previous_session(day))
        before = (
            prev.filter(pl.col("instrument_id").is_in(ids)).select(
                "instrument_id", pl.col("close").alias("prev_close")
            )
            if prev is not None
            else pl.DataFrame(schema={"instrument_id": pl.String, "prev_close": pl.Float64})
        )
        return rows.join(before, on="instrument_id", how="left").select(list(schema))

    # --- one session ----------------------------------------------------------------------

    def open_paths(self, day: date, signals: pl.DataFrame) -> int:
        """One path per layout for each filled signal of `day`."""
        if signals.height == 0 or "outcome" not in signals.columns:
            return 0
        filled = signals.filter(pl.col("outcome") == FILLED)
        if filled.height == 0:
            return 0
        ctx = self._rows(day, filled.get_column("instrument_id").to_list())
        opened = 0
        open_ts = self.calendar.session_open(day)
        keys = [c for c in SIGNAL_KEYS if c in filled.columns]
        for row in filled.iter_rows(named=True):
            info = ctx.get(row["instrument_id"])
            if info is None or info[FACTOR] is None:
                continue
            signal_id = signal_key(day, row["instrument_id"], int(row["minute"]))
            for path in signal_paths(self.plan, day, row, float(info[FACTOR]), open_ts):
                meta = {"signal_id": signal_id, **{k: row[k] for k in keys}}
                if path.closed:
                    self.done.append((path, meta))
                else:
                    self.open.append((path, row["instrument_id"]))
                    self.meta[id(path)] = meta
                    self.j1[id(path)] = day
                opened += 1
        return opened

    def add(self, path: Path, instrument_id: str, meta: dict[str, Any], day: date) -> Day | None:
        """Follow a path started at its fill during the session `day` in progress (between
        `begin_day` and `end_day`; reference mode, P1-12): its Day, None when it is closed."""
        if path.closed:
            self.done.append((path, meta))
            return None
        self.open.append((path, instrument_id))
        self.meta[id(path)] = meta
        self.j1[id(path)] = day
        row = self._rows(day, [instrument_id]).get(instrument_id)
        info = self._day(
            day,
            row,
            instrument_id,
            self.calendar.session_open(day),
            self.calendar.session_close(day),
            self.calendar.session_minutes(day),
        )
        path.begin_day(info, None, day_number=1)
        self.today.append((path, instrument_id, info))
        return info

    def advance(self, day: date, state: pl.DataFrame | None) -> None:
        """Run every open path through `day` (its own bars; the fill day from the fill)."""
        if not self.open:
            return
        ctx = self._rows(day, [iid for _, iid in self.open])
        tickers = {str(r["ticker"]) for r in ctx.values() if r.get("ticker") is not None}
        bars = _bars_by_ticker(state, tickers)
        first = {t: float(b.open[0]) for t, b in bars.items() if len(b)}
        for path, day_info, ticker in self.begin_day(day, first):
            series = None if ticker is None else bars.get(ticker)
            if series is not None and len(series):
                path.run_bars(day_info, series)
        self.end_day(day)

    def begin_day(
        self, day: date, first_open: Mapping[str, float]
    ) -> list[tuple[Path, Day, str | None]]:
        """Open of `day` for every open path: (path, its Day, its ticker) of the paths that
        run this session; `first_open`: raw Open of the first bar of each ticker."""
        self.today = []
        if not self.open:
            return []
        ctx = self._rows(day, [iid for _, iid in self.open])
        open_ts = self.calendar.session_open(day)
        close_ts = self.calendar.session_close(day)
        minutes = self.calendar.session_minutes(day)
        running: list[tuple[Path, Day, str | None]] = []
        for path, iid in self.open:
            number = self._day_number(path, day)
            row = ctx.get(iid)
            info: Day | None = None
            ticker: str | None = None
            if row is None:
                last = self.last_row.get(iid)
                if last is not None and last < day:
                    path.end_of_data(last)
                elif day == self.end:
                    info = self._day(day, None, iid, open_ts, close_ts, minutes)
            else:
                info = self._day(day, row, iid, open_ts, close_ts, minutes)
                ticker = None if row.get("ticker") is None else str(row["ticker"])
            if info is not None:
                first = None if ticker is None else first_open.get(ticker)
                if path.begin_day(info, first, day_number=number):
                    running.append((path, info, ticker))
            self.today.append((path, iid, info))
        return running

    def end_day(self, day: date) -> None:
        """Close of `day`: end of the session of each path, end of data, closed paths out."""
        still: list[tuple[Path, str]] = []
        for path, iid, info in self.today:
            if info is not None:
                path.end_day(info)
                if not path.closed and self.last_row.get(iid) == day and day < self.end:
                    path.end_of_data(day)
            if path.closed:
                self.done.append((path, self.meta.pop(id(path))))
            else:
                still.append((path, iid))
        self.open = still
        self.today = []

    def _day_number(self, path: Path, day: date) -> int:
        j1 = self.j1[id(path)]
        return len(self.calendar.sessions_in_range(j1, day))

    def _rows(self, day: date, ids: Iterable[str]) -> dict[str, dict[str, Any]]:
        frame = self.by_day.get(day)
        if frame is None:
            return {}
        rows = frame.filter(pl.col("instrument_id").is_in(sorted(set(ids))))
        return {r["instrument_id"]: r for r in rows.iter_rows(named=True)}

    def _day(
        self,
        day: date,
        row: Mapping[str, Any] | None,
        iid: str,
        open_ts: Any,
        close_ts: Any,
        minutes: int,
    ) -> Day:
        row = row or {}
        previous = {k[5:]: _float(v) for k, v in row.items() if k.startswith("prev:")}
        at_close = {
            k[6:]: (None if v is None else bool(v))
            for k, v in row.items()
            if k.startswith("close:")
        }
        factor = _float(row.get(FACTOR))
        return Day(
            session=day,
            open_ts=open_ts,
            close_ts=close_ts,
            minutes=minutes,
            factor=factor if factor is not None else 1.0,
            open=_float(row.get("open")),
            close=_float(row.get("close")),
            previous=previous,
            at_close=at_close,
            earnings_review=(iid, day) in self.reviews,
            last=day == self.end,
        )

    # --- outputs --------------------------------------------------------------------------

    def results(self) -> tuple[pl.DataFrame, pl.DataFrame]:
        """(paths, events) of the closed paths, in a stable order."""
        assert not self.open, "paths still open after the last session"
        rows: list[dict[str, Any]] = []
        events: list[dict[str, Any]] = []
        for path, meta in self.done:
            summary = path.summary()
            rows.append({**meta, **summary})
            for e in path.events:
                events.append({"path_id": summary["path_id"], **asdict(e)})
        paths = pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()
        if paths.height:
            paths = paths.sort("session", "instrument_id", "minute", "layout")
        ev = (
            pl.DataFrame(events, schema=EVENT_SCHEMA)
            if events
            else pl.DataFrame(schema=EVENT_SCHEMA)
        )
        return paths, ev.sort("path_id", "seq")


def earnings_reviews(
    data_root: FsPath, plan: ManagementPlan, calendar: TradingCalendar
) -> pl.DataFrame:
    """HR-05 review sessions; EarningsMissing when HR-05 is on and the events are absent."""
    if plan.hold is None:
        return pl.DataFrame(schema={"instrument_id": pl.String, "review_session": pl.Date})
    path = earnings_path(data_root)
    if not path.is_file():
        raise EarningsMissing(
            f"HR-05 : {path} absent ; lancer `noam data events` (dates de résultats) d'abord"
        )
    return review_sessions(pl.read_parquet(path), plan.hold, calendar)


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def _bars_by_ticker(state: pl.DataFrame | None, tickers: set[str]) -> dict[str, Bars]:
    if state is None or state.height == 0 or not tickers:
        return {}
    part = state.filter(pl.col("ticker").is_in(sorted(tickers))).sort("ticker", "minute")
    out: dict[str, Bars] = {}
    for (ticker,), g in part.partition_by("ticker", as_dict=True).items():  # pyright: ignore[reportUnknownVariableType]
        out[str(ticker)] = bars_from_arrays(  # pyright: ignore[reportUnknownArgumentType]
            g.get_column("minute").to_list(),
            g.get_column("ts").to_list(),
            g.get_column("open").to_list(),
            g.get_column("high").to_list(),
            g.get_column("low").to_list(),
            g.get_column("close").to_list(),
            g.get_column("flagged").to_list(),
            g.get_column("volume").to_list() if "volume" in g.columns else None,
        )
    return out
