"""Signals and simulated trades of the dataset, session by session (D83, ADR 0032).

For each session D: the signals of every pivot on the minute bars of the candidates, the
session note at the minutes where an order is filled, then every open path. A path is dropped
as soon as its trades are settled, so the memory does not grow with the period.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.base.quality import load_quality
from noam.data.ingest.runlog import human_duration
from noam.engine.pass_b import NoteWatchlist, management_of, sessions_minutes
from noam.engine.pass_c import config_of
from noam.engine.path_book import PathBook, earnings_reviews, path_context
from noam.engine.portfolio import Config
from noam.engine.session_note import note_rows, proxy_gaps, spy_gaps
from noam.engine.signals import FILLED, EntryPlan
from noam.features.intraday import opening_range, session_state
from noam.guards.entry import EarningsIndex
from noam.lab.columns import fields_of, result_schema
from noam.lab.market import HOLDINGS_NEUTRAL
from noam.lab.opening import OPENING_MINUTES, OR_RANGE
from noam.lab.opening_market import DIRECTION_TICKERS, GAP_TICKERS, opening_row
from noam.lab.opening_market import SCHEMA as OPENING_SCHEMA
from noam.lab.trades import (
    Request,
    chosen,
    lab_config,
    outcome,
    path_events,
    path_info,
    pivot_signals,
    trade_request,
)
from noam.strategy.blocks import regime as rb
from noam.strategy.validate import Loaded

Log = Callable[[str], None]
Row = tuple[date, str]  # session, instrument_id
NoteSa = tuple[float | None, float | None]  # session note, SA
DAILY_SA = ("sa_vix", "sa_participation", "sa_extension")


class Simulation:
    def __init__(
        self,
        data_root: Path,
        loaded: Loaded,
        entries: Mapping[str, EntryPlan],
        calendar: TradingCalendar,
        start: date,
        end: date,
        params: Mapping[str, float],
        market: pl.DataFrame,
        watchlist: NoteWatchlist,
        earnings: EarningsIndex | None,
    ) -> None:
        assert loaded.strategy is not None
        self.data_root = data_root
        self.strategy = loaded.strategy
        self.entries = entries
        self.calendar = calendar
        self.start, self.end = start, end
        self.params = params
        self.watchlist = watchlist
        self.earnings = earnings
        self.management = management_of(loaded)
        self.config: Config = lab_config(
            config_of(self.strategy, self.strategy.research.initial_capital_usd)
        )
        # unfavourable daily conditions and proxies up, of the regime of D
        self.daily_sa: dict[date, tuple[int | None, int | None]] = {}
        for row in market.select("session", *DAILY_SA, "proxies_up").iter_rows(named=True):
            values = [row[c] for c in DAILY_SA]
            count = None if any(v is None for v in values) else sum(1 for v in values if v)
            self.daily_sa[row["session"]] = (count, row["proxies_up"])
        self.rows: dict[Row, dict[str, Any]] = {}
        self.opening: list[dict[str, Any]] = []  # OPENING_MARKET row of each session (D91)
        self.waiting: dict[str, list[Request]] = {}  # path id -> trades that follow this path

    def run(self, cands: pl.DataFrame, log: Log) -> pl.DataFrame:
        """Opening range and result columns of the candidates (none without minute bars)."""
        calendar, root = self.calendar, self.data_root
        self.book = PathBook(
            self.management,
            calendar,
            path_context(
                root,
                calendar,
                cands.get_column("instrument_id").unique().to_list(),
                self.start,
                self.end,
                self.management,
                self.strategy.research.periods.warmup_sessions,
            ),
            earnings_reviews(root, self.management, calendar),
            self.end,
        )
        by_day: dict[date, pl.DataFrame] = {}
        for part in cands.partition_by("session", maintain_order=True):
            by_day[part.item(0, "session")] = part
        sessions = calendar.sessions_in_range(min(by_day), self.end)
        self.gaps = spy_gaps(root, sessions)
        self.proxy_gaps = {t: proxy_gaps(root, sessions, t) for t in GAP_TICKERS}

        def column(day: date, name: str) -> list[str]:
            return by_day[day].get_column(name).to_list() if day in by_day else []

        def tickers(day: date) -> list[str]:
            # called before the session before `day` is run: its fills may open paths
            before = column(calendar.previous_session(day), "instrument_id")
            held = self.book.held_tickers(day, before)
            wanted = set(column(day, "ticker")) | held | self.watchlist.tickers(day)
            return sorted(wanted | set(DIRECTION_TICKERS) if day in by_day else wanted)

        quality = load_quality().minute_bad_ticks
        began = time.perf_counter()
        for i, (day, minute) in enumerate(sessions_minutes(root, sessions, tickers)):
            day_cands = by_day.get(day)
            state = None
            if minute is not None:
                state = session_state(
                    minute,
                    calendar.session_open(day),
                    self.watchlist.opens(day, day_cands),
                    exempt_open_bar=quality.exempt_open_bar,
                    exempt_after_gap_minutes=quality.exempt_after_gap_minutes,
                )
                if day_cands is not None:
                    self._session(day, day_cands, state)
            self.book.advance(day, state)
            self._settle()
            if (i + 1) % 100 == 0:
                spent = human_duration(time.perf_counter() - began)
                log(f"  séances : {i + 1} / {len(sessions)} ({spent})")
        assert not self.waiting, "trades without a closed path"
        return pl.DataFrame(
            [{"session": d, "instrument_id": iid, **v} for (d, iid), v in self.rows.items()],
            schema=result_schema(list(self.entries)) | {OR_RANGE.name: pl.Float64},
        )

    def opening_frame(self) -> pl.DataFrame:
        """OPENING_MARKET columns of the sessions run (D91), after `run`."""
        return pl.DataFrame(self.opening, schema=OPENING_SCHEMA)

    def _row(self, key: Row) -> dict[str, Any]:
        return self.rows.setdefault(key, {})

    def _session(self, day: date, cands: pl.DataFrame, state: pl.DataFrame) -> None:
        self.opening.append(
            opening_row(
                day,
                state,
                self.watchlist.members(day, cands),
                {t: g.get(day) for t, g in self.proxy_gaps.items()},
                self.daily_sa[day],
                self.params,
                self.watchlist.empty_share,
            )
        )
        ranges = cands.join(opening_range(state, OPENING_MINUTES), on="ticker", how="inner")
        for iid, high, low, atr in ranges.select(
            "instrument_id", "or_high", "or_low", "D1.ATR14"
        ).iter_rows():
            self._row((day, iid))[OR_RANGE.name] = (high - low) / atr if atr else None
        kept: list[tuple[str, str, dict[str, Any]]] = []  # pivot, which, signal
        minutes = self.calendar.session_minutes(day)
        for pivot, entry in self.entries.items():
            signals = pivot_signals(cands, state, entry, session_minutes=minutes)
            if signals.height == 0:
                continue
            for iid, n in signals.group_by("instrument_id").len().iter_rows():
                self._row((day, iid))[f"{pivot}_signals"] = n
            for which, frame in chosen(signals).items():
                kept += [(pivot, which, r) for r in frame.iter_rows(named=True)]
        fills = sorted({int(r["minute"]) + 1 for _, _, r in kept if r["free_outcome"] == FILLED})
        notes = self._notes(day, cands, state, fills)
        opened: dict[str, dict[str, Any]] = {}
        for pivot, which, r in kept:
            self._keep(day, pivot, which, r, notes, opened)
        if opened:
            self.book.open_paths(day, pl.DataFrame(list(opened.values()), infer_schema_length=None))

    def _notes(
        self, day: date, cands: pl.DataFrame, state: pl.DataFrame, minutes: Sequence[int]
    ) -> dict[int, NoteSa]:
        """Fill minute -> session note and SA, as pass C computes them without any position."""
        if not minutes:
            return {}
        members = self.watchlist.members(day, cands)
        bars = state.filter(pl.col("ticker").is_in(members.get_column("ticker").to_list()))
        unfavourable, proxies_up = self.daily_sa[day]
        out: dict[int, NoteSa] = {}
        for row in note_rows(
            day,
            bars,
            members,
            minutes,
            int(self.params["top_n"]),
            self.gaps.get(day),
            self.watchlist.empty_share,
        ):
            note = rb.session_note(
                rb.gap_component(row["spy_gap_pct"], self.params["gap_pct"]),
                row["wl_up"],
                row["top_up"],
                HOLDINGS_NEUTRAL,
            )
            value = rb.sa_value(unfavourable, proxies_up, note, self.params)
            out[row["minute"]] = (note, None if value is None else value[0])
        return out

    def _keep(
        self,
        day: date,
        pivot: str,
        which: str,
        r: Mapping[str, Any],
        notes: Mapping[int, NoteSa],
        opened: dict[str, dict[str, Any]],
    ) -> None:
        """Columns of one kept signal; a filled one opens (or shares) a path."""
        iid, minute = str(r["instrument_id"]), int(r["minute"])
        atr = r["D1.ATR14"]
        values: dict[str, Any] = {
            "minute": minute,
            "threshold": r["threshold"],
            "stop": r["stop"],
            "stop_atr": r["distance"] / atr if atr else None,
            "rvol": r["rvol_day"],
            "ent002": r["f:ENT-002"],
            "ent002_note": r.get("r:ENT-002"),
            "ent003": r["f:ENT-003"],
            "outcome": r["free_outcome"],
            "fill": r["free_fill"],
        }
        if r["free_outcome"] == FILLED:
            ts = self.calendar.session_open(day) + timedelta(minutes=minute + 1)
            values["note"], values["sa"] = notes.get(minute + 1, (None, None))
            if self.earnings is not None:
                values["hr04"] = self.earnings.check(iid, ts, day).blocked
            request, opening = trade_request(
                day, pivot, which, r, ts, self.strategy.execution.slippage, self.config
            )
            self.waiting.setdefault(request.path_id, []).append(request)
            path = opened.setdefault(request.candidate.signal_id, opening)
            if request.plan.layout not in path["layouts"]:
                path["layouts"].append(request.plan.layout)
        wanted = {f.name for f in fields_of(which)}
        self._row((day, iid)).update(
            {f"{pivot}_{which}_{k}": v for k, v in values.items() if k in wanted}
        )

    def _settle(self) -> None:
        """Results of the trades whose path closed."""
        merge = self.strategy.risk.tranches.merge_equal_stops
        for path, _ in self.book.done:
            info, events = path_info(path), path_events(path, merge=merge)
            for request in self.waiting.pop(path.signal.path_id):
                values = outcome(request, path, info, events, self.config)
                prefix = f"{request.pivot}_{request.which}_"
                self._row(request.row).update({prefix + k: v for k, v in values.items()})
        self.book.done.clear()
