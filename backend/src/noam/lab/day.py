"""A candidate on its day, bar by bar, with its simulated trade (ADR 0104, ADR 0103).

The signals, their filters and the trade are computed again with the code and the inputs of the
dataset (`lab.trades`, `engine.path_book`, feature store named by the manifest): what the
screen shows is the trade of the row. The trade has the shape of the replay of a run (ADR
0103): timed events with quantities, stop orders with their duration, sessions followed under
the moving average (D80).

Prices of the day are at the scale of D. No session after the end of the dataset is read.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import cached_property
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.base.quality import load_quality
from noam.engine.funnel import ADR_D1, ATR_D1, FunnelPlan, compile_plan
from noam.engine.pass_b import (
    ACTIONABLE,
    EXIT_LABELS,
    daily_context,
    management_of,
    sessions_minutes,
    to_session_scale,
)
from noam.engine.pass_c import config_of
from noam.engine.path_book import PathBook, earnings_reviews, path_context
from noam.engine.paths import (
    ENTRY,
    SELL_KINDS,
    SOFT_STOP,
    STOP_INITIAL,
    STOP_MOVE,
    STOP_OPENING_RANGE,
)
from noam.engine.paths import Path as TradePath
from noam.engine.portfolio import PathEvent, Trade, apply_event, settle
from noam.engine.signals import FILLED, EntryPlan, compile_entry, thresholds
from noam.features.expr.compiler import Program
from noam.features.intraday import opening_range, session_state
from noam.features.store import bucket_of
from noam.lab.columns import LINE_PIVOTS
from noam.lab.trades import (
    Request,
    chosen,
    lab_config,
    open_trade,
    path_events,
    path_info,
    pivot_entries,
    pivot_signals,
    trade_request,
)
from noam.lab.views import LabNotFound, LabTable, Reading, strategy_copy
from noam.strategy import schema as s
from noam.strategy.validate import Loaded, load_strategy

BAR_MINUTES = 5
SESSIONS_BEFORE, SESSIONS_AFTER = 100, 10  # daily candles around the trade
FILTER_TEXT = {"ENT-002": "RVOL du jour selon l'heure", "ENT-003": "Distance au stop en ATR"}
UNKNOWN_CAP = "cap_unknown"


# --- one candidate --------------------------------------------------------------------------


class DayBuilder:
    """Days of the candidates of a dataset. Read-only; keeps the calendar of HR-05."""

    def __init__(self, data_root: Path, table: LabTable, calendar: TradingCalendar) -> None:
        self.data_root = data_root
        self.table = table
        self.calendar = calendar
        self.store = data_root / "features" / str(table.manifest["feature_store"])
        if not (self.store / "DONE.json").is_file():
            raise LabNotFound(
                "features du jeu de données absentes : relancez `noam lab dataset` pour revoir "
                "les journées"
            )
        self.loaded = self._strategy()
        assert self.loaded.strategy is not None
        self.strategy = self.loaded.strategy
        self.plan: FunnelPlan = compile_plan(self.strategy)
        self.entries: dict[str, EntryPlan] = pivot_entries(compile_entry(self.strategy, self.plan))
        self.management = management_of(self.loaded)
        self.config = lab_config(
            config_of(self.strategy, self.strategy.research.initial_capital_usd)
        )

    def _strategy(self) -> Loaded:
        loaded = load_strategy(strategy_copy(self.table.path.parent, self.table.path.stem))
        if not loaded.ok or loaded.content_hash != self.table.manifest["strategy"]["content_hash"]:
            raise LabNotFound("copie de la stratégie du jeu de données absente ou modifiée")
        return loaded

    @cached_property
    def _reviews(self) -> pl.DataFrame:
        return earnings_reviews(self.data_root, self.management, self.calendar)

    def daily_rows(self, instrument_ids: Sequence[str], first: date, last: date) -> pl.DataFrame:
        """Prepared daily rows (adjusted prices, factor), sorted; nothing after the dataset."""
        return store_rows(self.store, instrument_ids, first, min(last, self.table.end))

    # --- inputs of the signals --------------------------------------------------------------

    def _candidate(self, row: Mapping[str, Any]) -> pl.DataFrame:
        """The candidate row of pass B: levels and D1 values at the scale of D."""
        iid, d1 = str(row["instrument_id"]), row["d1"]
        columns = {f"level_{n}": c for n, c in self.plan.levels.items()}
        columns |= {f"D1.{n}": c for n, c in self.plan.entry_inputs.items()}
        path = self.store / "results" / f"bucket={bucket_of(iid):02d}.parquet"
        values = (
            pl.scan_parquet(path)
            .filter((pl.col("instrument_id") == iid) & (pl.col("session") == d1))
            .select("instrument_id", *[pl.col(c).alias(n) for n, c in columns.items()])
            .collect()
            .with_columns(
                pl.lit(row["session"], pl.Date).alias("session"),
                pl.lit(row["ticker"], pl.String).alias("ticker"),
                pl.lit(ACTIONABLE).alias("kind"),
            )
        )
        if values.height != 1:
            raise LabNotFound(f"valeurs de D-1 absentes pour {iid} le {d1}")
        context = daily_context(self.data_root, self.calendar, values)
        keys = ["session", "instrument_id"]
        scaled = to_session_scale(values.join(context, on=keys, how="left"), self.plan)
        # the lines of the laboratory are not in the store: the table holds their value at D
        return scaled.with_columns(pl.lit(row.get(p), pl.Float64).alias(p) for p in LINE_PIVOTS)

    # --- the day ----------------------------------------------------------------------------

    def day(self, instrument_id: str, session: date, reading: Reading) -> dict[str, Any]:
        self.table.check(reading)
        row = self.table.row(instrument_id, session)
        cands = self._candidate(row)
        entry = self.entries[reading.pivot]
        book = PathBook(
            self.management,
            self.calendar,
            path_context(
                self.data_root,
                self.calendar,
                [instrument_id],
                session,
                self.table.end,
                self.management,
                self.strategy.research.periods.warmup_sessions,
            ),
            self._reviews,
            self.table.end,
        )

        def tickers(day: date) -> list[str]:
            rows = book.by_day.get(day)
            return [] if rows is None else [str(t) for t in rows.get_column("ticker").drop_nulls()]

        quality = load_quality().minute_bad_ticks
        sessions = self.calendar.sessions_in_range(session, self.table.end)
        bars = _Intraday()
        request: Request | None = None
        signals: list[dict[str, Any]] = []
        head: dict[str, Any] = {}
        follow = _Follow(self.management.rules)
        for day, minute in sessions_minutes(self.data_root, sessions, tickers):
            opens = cands if day == session else cands.head(0)
            state = None
            if minute is not None and minute.height:
                state = session_state(
                    minute,
                    self.calendar.session_open(day),
                    opens.select("ticker", "official_open"),
                    exempt_open_bar=quality.exempt_open_bar,
                    exempt_after_gap_minutes=quality.exempt_after_gap_minutes,
                )
            if day == session:
                if state is None or minute is None:
                    raise LabNotFound(f"aucune barre minute pour la séance du {session}")
                head = self._head(cands, state, entry, reading.pivot)
                found = pivot_signals(
                    cands, state, entry, session_minutes=self.calendar.session_minutes(day)
                )
                kept = None
                if found.height:
                    first = chosen(found)[reading.signal]
                    if first.height and first.item(0, "free_outcome") == FILLED:
                        kept = first.row(0, named=True)
                signals = self._signals(found, entry, kept)
                bars.add(minute, 1.0)
                if kept is None:
                    break
                ts = self.calendar.session_open(day) + timedelta(minutes=int(kept["minute"]) + 1)
                request, opening = trade_request(
                    day,
                    reading.pivot,
                    reading.signal,
                    kept,
                    ts,
                    self.strategy.execution.slippage,
                    self.config,
                )
                book.open_paths(day, pl.DataFrame([opening]))
            elif minute is not None and minute.height:
                bars.add(minute, _ratio(book, day, session))
            path = book.open[0][0] if book.open else None
            follow.start(day, state, _ratio(book, day, session))
            book.advance(day, state)
            if path is not None and not path.closed:
                follow.end(day, path)
            if book.done:
                break
        replay = None
        if request is not None:
            path = book.done[0][0]
            if path.valid:  # filled at its stop or under it: no R, nothing to replay
                replay = self._replay(request, path, bars, follow)
        status = "trade" if request is not None else ("rejected" if signals else "no_breakout")
        return {
            "instrument_id": instrument_id,
            "ticker": row["ticker"],
            "session": session,
            "sa_d1": row["sa_d1"],
            "status": status,
            **head,
            "intraday_tf": f"{BAR_MINUTES}m",
            "intraday": bars.rows(session),
            "signals": signals,
            "replay": replay,
        }

    def _head(
        self, cands: pl.DataFrame, state: pl.DataFrame, entry: EntryPlan, pivot: str
    ) -> dict[str, Any]:
        trigger = entry.triggers[0]
        assert isinstance(trigger, s.OpeningRangeBreakout)
        ranges = opening_range(state, trigger.or_minutes)
        if ranges.height == 0:
            raise LabNotFound("aucune barre dans l'opening range : seuil inconnu ce jour-là")
        found = thresholds(cands, state, entry)
        return {
            "pivot": {"key": pivot, "price": cands.item(0, pivot)},
            "opening_range": {
                "minutes": trigger.or_minutes,
                "high": ranges.item(0, "or_high"),
                "low": ranges.item(0, "or_low"),
            },
            "threshold": None if found is None else found.item(0, "threshold"),
        }

    def _signals(
        self, found: pl.DataFrame, entry: EntryPlan, kept: Mapping[str, Any] | None
    ) -> list[dict[str, Any]]:
        programs = dict(entry.filters)
        out: list[dict[str, Any]] = []
        for r in found.iter_rows(named=True):
            rvol, atr = r["rvol_day"], r["D1.ATR14"]
            unknown = r.get("r:ENT-002") == UNKNOWN_CAP
            checks = [
                {
                    "id": "ENT-002",
                    "label": FILTER_TEXT["ENT-002"]
                    + (" (capitalisation inconnue)" if unknown else ""),
                    "verdict": r["f:ENT-002"],
                    "value": None if rvol is None else round(rvol, 1),
                    "unit": "%",
                    "when": rvol_condition(programs["ENT-002"], found, int(r["minute"])),
                },
                {
                    "id": "ENT-003",
                    "label": FILTER_TEXT["ENT-003"],
                    "verdict": r["f:ENT-003"],
                    "value": round(r["distance"] / atr, 3) if atr else None,
                    "unit": "ATR",
                    "when": distance_condition(programs["ENT-003"], found),
                },
                {
                    "id": "EXE-003",
                    "label": "Open de la minute suivante sous la limite de l'ordre",
                    "verdict": "TRUE" if r["free_outcome"] == FILLED else "FALSE",
                    "value": r["next_open"],
                    "unit": "$",
                    "when": None if r["free_limit"] is None else f"≤ {_french(r['free_limit'], 2)}",
                },
            ]
            out.append(
                {
                    "time": _utc(r["ts"]),
                    "price": r["threshold"],
                    "entered": kept is not None and r["minute"] == kept["minute"],
                    "filters": checks,
                }
            )
        return out

    # --- the trade --------------------------------------------------------------------------

    def _replay(
        self, request: Request, path: TradePath, bars: _Intraday, follow: _Follow
    ) -> dict[str, Any]:
        info = path_info(path)
        events = path_events(path, merge=self.strategy.risk.tranches.merge_equal_stops)
        origins = {e.seq: e.detail for e in path.events if e.kind == STOP_MOVE}
        trade = open_trade(request, info, self.config)
        orders = _Orders(
            trade, self.calendar, self.strategy.risk.tranches.merge_equal_stops, request
        )
        timeline: list[dict[str, Any]] = [
            _event(request.candidate.ts, ENTRY, trade, qty=trade.qty0, price=trade.paid,
                   tranches=range(len(trade.quantities)))
        ]  # fmt: skip
        for e in events:
            if e.kind == ENTRY:
                continue
            orders.until(e.session)
            before = list(trade.quantities)
            sale = apply_event(trade, e, self.config)
            if e.kind == STOP_MOVE:
                self._stop_move(timeline, trade, e)
                orders.kinds[e.tranche - 1] = origins[e.seq] or orders.kinds[e.tranche - 1]
            elif e.kind in SELL_KINDS:
                if sale is None:
                    continue
                sold = [k for k, (a, b) in enumerate(
                    zip(before, trade.quantities, strict=True)) if a > b]  # fmt: skip
                timeline.append(
                    _event(e.ts, e.kind, trade, qty=sale.qty, price=sale.exec_price, stop=e.stop,
                           tranches=sold)
                )  # fmt: skip
                if trade.qty == 0:
                    settle(trade, e)
            else:
                qty = trade.qty if e.kind == SOFT_STOP else None
                timeline.append(_event(e.ts, e.kind, trade, qty=qty, stop=e.stop))
                if e.kind == SOFT_STOP and e.stop is not None:
                    orders.software = (e.stop, e.session)
            orders.sync(e.ts)
            if trade.exit_type is not None:
                break
        assert trade.exit_session is not None and trade.exit_ts is not None
        held = self.calendar.sessions_in_range(request.row[0], trade.exit_session)
        average = follow.average
        return {
            "trade": {
                "trade_id": f"{request.row[0].isoformat()}-{request.candidate.ticker}",
                "instrument_id": request.row[1],
                "symbol": request.candidate.ticker,
                "setup": self.strategy.entry.triggers[0].type,
                "entry_time": _utc(request.candidate.ts),
                "entry_price": trade.entry,
                "initial_stop": info.tranche_stops[-1],
                "exit_time": _utc(trade.exit_ts),
                "exit_price": trade.proceeds / trade.qty0,
                "exit_reason": EXIT_LABELS.get(trade.exit_type or "", trade.exit_type),
                "holding_sessions": len(held),
                "shares": trade.qty0,
                "size_multiplier": 1.0,
                "result_r": trade.r,
                "pnl": trade.net,
                "fill_price": info.fill_price,
                "slippage_bps": info.slippage_bps,
            },
            "direction": self.management.direction,
            "r_price": path.r_price,
            "average": None
            if average is None
            else {"key": f"AVGC{average}", "label": f"MM{average}"},
            "daily": self._daily(request, path, trade.exit_session, average, follow),
            "intraday_tf": f"{BAR_MINUTES}m",
            "intraday": bars.rows(),
            "events": timeline,
            "stops": orders.out,
            "follow": follow.sessions(timeline),
        }

    @staticmethod
    def _stop_move(timeline: list[dict[str, Any]], trade: Trade, e: PathEvent) -> None:
        """The moves of several tranches to one level at one instant are one event."""
        last = timeline[-1]
        qty = trade.quantities[e.tranche - 1]
        if (
            last["kind"] == STOP_MOVE
            and last["time"] == _utc(e.ts)
            and last["stop"] == e.stop
            and e.tranche not in last["tranches"]
        ):
            last["tranches"].append(e.tranche)
            last["qty"] += qty
            return
        timeline.append(_event(e.ts, e.kind, trade, qty=qty, stop=e.stop, tranches=[e.tranche - 1]))

    def _daily(
        self,
        request: Request,
        path: TradePath,
        exit_session: date,
        average: int | None,
        follow: _Follow,
    ) -> list[dict[str, Any]]:
        cal, (entry, iid) = self.calendar, request.row
        warmup = average or 0
        first = cal.session_offset(entry, -SESSIONS_BEFORE)
        rows = self.daily_rows(
            [iid], cal.session_offset(first, -warmup - 5), exit_session + timedelta(days=30)
        )
        f1 = path.signal.factor
        mean = (
            pl.lit(None, pl.Float64) if average is None else pl.col("close").rolling_mean(average)
        )
        rows = rows.with_columns((mean / f1).alias("average")).filter(pl.col("session") >= first)
        after = rows.filter(pl.col("session") > exit_session).head(SESSIONS_AFTER)
        rows = pl.concat([rows.filter(pl.col("session") <= exit_session), after])
        out = daily_bars(rows, f1, ("average",))
        follow.closes = {b["time"]: (b["close"], b["average"]) for b in out}
        return out


# --- parts of the answer --------------------------------------------------------------------


class _Intraday:
    """5-minute bars of the sessions held, at the scale of the entry session."""

    def __init__(self) -> None:
        self.bars: list[tuple[date | None, dict[str, Any]]] = []

    def add(self, minute: pl.DataFrame, ratio: float) -> None:
        frame = minute
        if "is_close_bar" in frame.columns:
            frame = frame.filter(~pl.col("is_close_bar").fill_null(False))
        frame = (
            frame.sort("ts")
            .group_by_dynamic("ts", every=f"{BAR_MINUTES}m", closed="left", label="left")
            .agg(
                pl.col("open").first() * ratio,
                pl.col("high").max() * ratio,
                pl.col("low").min() * ratio,
                pl.col("close").last() * ratio,
                pl.col("volume").sum() / ratio,
                pl.col("corrected").any(),
            )
        )
        for ts, o, h, lo, c, v, k in frame.iter_rows():
            bar = {
                "time": _utc(ts),
                "open": round(o, 6),
                "high": round(h, 6),
                "low": round(lo, 6),
                "close": round(c, 6),
                "volume": round(v),
                "corrected": bool(k),
            }
            self.bars.append((_day_of(ts), bar))

    def rows(self, session: date | None = None) -> list[dict[str, Any]]:
        return [b for d, b in self.bars if session is None or d == session]


@dataclass
class _Orders:
    """Stop orders over time: those at the broker cover the shares held (D80: the stops at one
    price are one order), the software one stands over them until the close."""

    trade: Trade
    calendar: TradingCalendar
    merge: bool
    request: Request
    out: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    software: tuple[float, date] | None = None

    def __post_init__(self) -> None:
        self.kinds = [STOP_INITIAL] * len(self.trade.stops)
        self.live: dict[tuple[Any, ...], dict[str, Any]] = {}
        self.sync(self.request.candidate.ts)

    def _wanted(self) -> dict[tuple[Any, ...], dict[str, Any]]:
        groups: dict[Any, list[int]] = {}
        for k, (qty, stop) in enumerate(zip(self.trade.quantities, self.trade.stops, strict=True)):
            if qty > 0:
                groups.setdefault(stop if self.merge else (stop, k), []).append(k)
        orders = [
            (
                self.trade.stops[ks[0]],
                sum(self.trade.quantities[k] for k in ks),
                [k + 1 for k in ks],
                self.kinds[ks[0]],
                "broker",
            )
            for ks in groups.values()
        ]
        if self.software is not None and orders:
            every = sorted(t for o in orders for t in o[2])
            orders.append((self.software[0], self.trade.qty, every, STOP_OPENING_RANGE, "software"))
        return {
            (price, qty, tuple(tranches), kind, by): {
                "price": price,
                "qty": qty,
                "tranches": tranches,
                "kind": kind,
                "managed_by": by,
            }
            for price, qty, tranches, kind, by in orders
        }

    def sync(self, ts: datetime) -> None:
        """Orders after an event at `ts`: those that changed end, the new ones start."""
        wanted, at = self._wanted(), _utc(ts)
        for key in [k for k in self.live if k not in wanted]:
            order = self.live.pop(key)
            if order["from"] == at:  # replaced at once: never in place
                self.out.remove(order)
            else:
                order["to"] = at
        for key, order in wanted.items():
            if key not in self.live:
                self.live[key] = {"from": at, "to": None, **order}
                self.out.append(self.live[key])

    def until(self, session: date) -> None:
        """The software stop of an earlier session ended at its close."""
        if self.software is not None and self.software[1] < session:
            close = self.calendar.session_close(self.software[1])
            self.software = None
            self.sync(close)


class _Follow:
    """Sessions started after a close under the moving average, the trade being free (D80)."""

    def __init__(self, rules: Sequence[s.ManagementRule]) -> None:
        self.rule = next((r for r in rules if isinstance(r, s.OpeningRangeStop)), None)
        match = re.search(r"AVGC(\d+)", self.rule.expression) if self.rule is not None else None
        self.average = None if match is None else int(match.group(1))
        self.armed: date | None = None
        self.found: list[tuple[date, date, float | None]] = []  # session, signal session, low
        self.closes: dict[str, tuple[float, float | None]] = {}

    def start(self, day: date, state: pl.DataFrame | None, ratio: float) -> None:
        if self.rule is None or self.armed is None:
            return
        low = None
        if state is not None:
            opening = state.filter(pl.col("minute") < self.rule.or_minutes).get_column("low")
            low = None if opening.len() == 0 else round(float(opening.min()) * ratio, 6)  # pyright: ignore[reportArgumentType]
        self.found.append((day, self.armed, low))
        self.armed = None

    def end(self, day: date, path: TradePath) -> None:
        self.armed = day if path.follow else None

    def sessions(self, timeline: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for day, signal, low in self.found:
            close, average = self.closes.get(signal.isoformat(), (None, None))
            if close is None or average is None:
                continue
            events = [e for e in timeline if e["time"][:10] == day.isoformat()]
            stop = next((e["stop"] for e in events if e["kind"] == SOFT_STOP), None)
            hit = any(e["kind"] == STOP_OPENING_RANGE for e in events)
            out.append(
                {
                    "session": day,
                    "signal_session": signal,
                    "signal_close": close,
                    "signal_average": average,
                    "opening_low": low,
                    "stop": stop,
                    "outcome": "hit" if hit else ("held" if stop is not None else "not_set"),
                }
            )
        return out


def _event(
    ts: datetime,
    kind: str,
    trade: Trade,
    *,
    qty: int | None = None,
    price: float | None = None,
    stop: float | None = None,
    tranches: Sequence[int] = (),
) -> dict[str, Any]:
    return {
        "time": _utc(ts),
        "kind": kind,
        "qty": qty,
        "price": price,
        "stop": stop,
        "tranches": [k + 1 for k in tranches],
        "remaining": trade.qty,
    }


# --- daily rows -----------------------------------------------------------------------------


def store_rows(store: Path, instrument_ids: Sequence[str], first: date, last: date) -> pl.DataFrame:
    by_bucket: dict[int, list[str]] = {}
    for iid in instrument_ids:
        by_bucket.setdefault(bucket_of(iid), []).append(iid)
    parts = [
        pl.scan_parquet(store / "buckets" / f"bucket={bucket:02d}.parquet")
        .filter(pl.col("instrument_id").is_in(ids) & pl.col("session").is_between(first, last))
        .collect()
        for bucket, ids in sorted(by_bucket.items())
    ]
    if not parts:
        raise LabNotFound("aucun titre demandé")
    return pl.concat(parts).sort("instrument_id", "session")


def daily_bars(
    rows: pl.DataFrame, factor: float, extra: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """Daily bars at the scale of a session whose factor is `factor`; `extra`: other price
    columns, already at this scale."""
    out: list[dict[str, Any]] = []
    for r in rows.iter_rows(named=True):
        if r["open"] is None or r["close"] is None:
            continue
        bar: dict[str, Any] = {"time": r["session"].isoformat()}
        bar |= {k: round(r[k] / factor, 6) for k in ("open", "high", "low", "close")}
        bar["volume"] = round((r["volume"] or 0.0) * factor)
        bar |= {k: None if r[k] is None else round(r[k], 6) for k in extra}
        out.append(bar)
    return out


# --- conditions of the filters, read from the strategy ---------------------------------------


def _probe(program: Program, row: pl.DataFrame, values: Mapping[str, Any]) -> list[bool]:
    n = len(next(v for v in values.values() if isinstance(v, list)))
    frame = pl.concat([row.head(1)] * n).with_columns(
        pl.col("threshold").alias("price"),
        pl.col("minute").cast(pl.Float64).alias("minutes_since_open"),
        pl.col(f"D1.{ATR_D1}").alias("atr_d1"),
        pl.col(f"D1.{ADR_D1}").alias("adr_d1"),
    )
    columns = [
        pl.Series(k, v, pl.Float64) if isinstance(v, list) else pl.lit(v, pl.Float64).alias(k)
        for k, v in values.items()
    ]
    result = frame.with_columns(columns).select(program.expr.fill_null(False).alias("ok"))
    return [bool(v) for v in result.get_column("ok")]


def rvol_condition(program: Program, signals: pl.DataFrame, minute: int) -> str:
    """Smallest RVOL that passes at this minute (« > 60 % »), read by trying the filter."""
    tried = [float(v) for v in range(301)]
    ok = _probe(program, signals, {"rvol_day": tried, "minutes_since_open": float(minute)})
    if ok[0]:
        return "exempté (cap.)"
    return f"> {ok.index(True) - 1} %" if any(ok) else "—"


def distance_condition(program: Program, signals: pl.DataFrame) -> str:
    """Largest distance to the stop that passes, in ATR (« ≤ 0,60 »)."""
    tried = [k / 100 for k in range(301)]
    ok = _probe(program, signals, {"price": tried, "stop": 0.0, "atr_d1": 1.0})
    known = [v for v, k in zip(tried, ok, strict=True) if k]
    return f"≤ {_french(max(known), 2)}" if known else "—"


# --- small helpers --------------------------------------------------------------------------


def _ratio(book: PathBook, day: date, session: date) -> float:
    """Scale of the prices of `day` against those of `session` (F(t) / F(J1))."""

    def factor(d: date) -> float | None:
        rows = book.by_day.get(d)
        return None if rows is None or rows.height == 0 else rows.item(0, "adj_factor")

    a, b = factor(day), factor(session)
    return a / b if a is not None and b else 1.0


def _utc(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _day_of(ts: datetime) -> date:
    return ts.astimezone(UTC).date()  # a regular session never crosses midnight UTC


def _french(value: float, decimals: int) -> str:
    return f"{value:.{decimals}f}".replace(".", ",")
