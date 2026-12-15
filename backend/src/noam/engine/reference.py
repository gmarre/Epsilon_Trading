"""Reference mode (P1-12, ADR 0003, ADR 0027): one event loop, minute by minute.

It prefigures the live runtime and validates the decomposition into passes B and C. Every
session runs bar by bar with the same blocks:

1. at the end of bar k, the intraday state is computed again on the bars known so far
   (minutes 0 to k), never on the whole session;
2. a signal of minute k (`session_signals` on that state) posts its order; the order fills
   at the Open of bar k + 1 if that bar exists and its Open is within the limit (EXE-003),
   and the entry is decided at that instant (`Portfolio`, same checks and sizing as pass C),
   with the session note and the marks of the bars known at the fill (`note_rows`,
   `mark_rows`);
3. only the trades actually taken, and the shadow trades (D76), are followed: their path
   (`Path`, same automaton as pass B) receives each bar as it comes, and its events go to the
   portfolio as they are emitted.

Pass A (daily funnel, computed before the open) is shared with pass B. Every profile of the
strategy (D77) runs in the same loop, with its own portfolio and its own paths.

Conventions shared with passes B and C, kept identical so that the two can be compared:

- the participation cap reads the volume of the fill bar (known at the end of that bar);
- at one instant, the events of the trades held come before the new entries, and a new trade
  runs its fill bar before the next entry of that instant (EXE-005, ADR 0024);
- the bad-tick corrections of the minute bars (D63) are those of the data base.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path as FsPath
from typing import Any

import numpy as np
import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.base.quality import load_quality
from noam.data.ingest.runlog import human_duration
from noam.engine.funnel import FunnelPlan
from noam.engine.pass_a import run_pass_a
from noam.engine.pass_b import (
    ACTIONABLE,
    FACTOR,
    candidates_of,
    management_of,
    note_watchlist,
    sessions_minutes,
    signal_inputs,
)
from noam.engine.pass_c import (
    Profile,
    account_context,
    config_of,
    priority_sort,
    profiles,
    rows_frame,
)
from noam.engine.path_book import (
    PathBook,
    earnings_reviews,
    path_context,
    signal_key,
    signal_paths,
)
from noam.engine.paths import ENTRY, Bars, Day, Event, Path, bars_from_arrays
from noam.engine.portfolio import (
    Candidate,
    Inputs,
    Mark,
    NoteRow,
    PathEvent,
    PathInfo,
    Portfolio,
    Result,
    Trade,
    merge_stop_sales,
)
from noam.engine.session_note import (
    mark_rows,
    note_rows,
    spy_gaps,
)
from noam.engine.signals import FILLED, NOT_FILLED, EntryPlan, session_signals
from noam.features.intraday import session_state
from noam.research.periods import PeriodUse
from noam.strategy import schema as s
from noam.strategy.blocks import orders
from noam.strategy.blocks.regime import sa_params
from noam.strategy.validate import Loaded

Log = Callable[[str], None]
ONE_MINUTE = timedelta(minutes=1)


@dataclass
class _Followed:
    trade: Trade
    path: Path
    emitted: int  # events of the path already given to the portfolio


@dataclass
class _Account:
    """One profile: its portfolio, the paths of its trades and its marks."""

    profile: Profile
    portfolio: Portfolio
    book: PathBook
    marks: dict[tuple[date, int | None], dict[str, Mark]]
    waiting: dict[str, tuple[Path, dict[str, Any]]] = field(
        default_factory=dict[str, tuple[Path, dict[str, Any]]]
    )  # path_id -> (path started at the fill, meta), until the decision
    followed: dict[int, _Followed] = field(default_factory=dict[int, _Followed])
    bars: dict[str, Bars] = field(default_factory=dict[str, Bars])  # ticker -> bars of the day
    minute: int = -1  # last bar given to the paths

    def emit(self, f: _Followed) -> None:
        events = [path_event(e) for e in f.path.events[f.emitted :] if e.kind != ENTRY]
        if self.profile.strategy.risk.tranches.merge_equal_stops:
            events = merge_stop_sales(events)
        for e in events:
            self.portfolio.push_event(f.trade, e)
        f.emitted = len(f.path.events)


@dataclass(frozen=True)
class ReferenceRun:
    profile: str
    result: Result
    trades: pl.DataFrame
    decisions: pl.DataFrame
    equity: pl.DataFrame
    shadows: pl.DataFrame


@dataclass(frozen=True)
class Reference:
    runs: list[ReferenceRun]  # reference profile first (D77)
    candidates: int
    sessions: int
    states: int  # intraday states computed (one per bar known)
    non_executions: int  # orders posted and not filled (EXE-003)
    seconds: float


def path_event(e: Event) -> PathEvent:
    return PathEvent(
        ts=e.ts,
        session=e.session,
        seq=e.seq,
        kind=e.kind,
        tranche=e.tranche,
        pct=e.pct,
        price=e.price,
        scale=e.scale,
        stop=e.stop,
        volume=e.volume,
    )


def path_info(path: Path) -> PathInfo:
    row = path.summary()
    return PathInfo(
        path_id=row["path_id"],
        layout=row["layout"],
        entry_price=float(row["entry_price"]),
        tranche_stops=tuple(float(x) for x in row["tranche_stops"]),
        j1_factor=float(row["j1_factor"]),
        slippage_bps=float(row["slippage_bps"]),
        fill_price=float(row["fill_price"]),
    )


def _bars(state: pl.DataFrame, ticker: str) -> Bars:
    g = state.filter(pl.col("ticker") == ticker).sort("minute")
    return bars_from_arrays(
        g.get_column("minute").to_list(),
        g.get_column("ts").to_list(),
        g.get_column("open").to_list(),
        g.get_column("high").to_list(),
        g.get_column("low").to_list(),
        g.get_column("close").to_list(),
        g.get_column("flagged").to_list(),
        g.get_column("volume").to_list(),
    )


def run_reference(
    data_root: FsPath,
    loaded: Loaded,
    plan: FunnelPlan,
    entry: EntryPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    capital: float,
    *,
    instruments: Collection[str] | None = None,
    log: Log = print,
) -> Reference:
    assert loaded.strategy is not None
    strategy = loaded.strategy
    began = time.perf_counter()
    management = management_of(loaded)
    reviews = earnings_reviews(data_root, management, calendar)
    pass_a = run_pass_a(data_root, loaded, plan, calendar, start, end, use, log=log)
    cands = candidates_of(
        data_root, calendar, pass_a.result.log, plan, ghosts=False, instruments=instruments
    )
    keep = signal_inputs(plan)
    warmup = strategy.research.periods.warmup_sessions
    ids = cands.get_column("instrument_id").unique().to_list()
    context = path_context(data_root, calendar, ids, start, end, management, warmup)
    by_day = {
        k[0]: v
        for k, v in cands.partition_by("session", as_dict=True, maintain_order=True).items()  # pyright: ignore[reportUnknownVariableType]
    }
    last = end if calendar.is_session(end) else calendar.previous_session(end)
    sessions = calendar.sessions_in_range(start, last)
    previous = {d: calendar.previous_session(d) for d in sessions}
    regime = strategy.regime
    top_n = (
        int(sa_params(regime.params)["top_n"])
        if isinstance(regime, s.RegimeSituationalAwareness) and regime.enabled
        else None
    )
    gaps = spy_gaps(data_root, sessions) if top_n is not None else {}
    watchlist = note_watchlist(data_root, calendar, pass_a.result.log, plan, strategy, cands)
    quality = load_quality().minute_bad_ticks
    note: dict[tuple[date, int], NoteRow] = {}
    sessions_file = pass_a.out / "sessions.parquet"

    accounts: list[_Account] = []
    for profile in profiles(strategy):
        config = config_of(profile.strategy, capital)
        regime_days, macro, earnings, _ = account_context(
            data_root, sessions_file, config, calendar, start, end
        )
        marks: dict[tuple[date, int | None], dict[str, Mark]] = {}
        inputs = Inputs(
            candidates=[],
            events={},
            regime=regime_days,
            note=note,
            marks=marks,
            macro=macro,
            earnings=earnings,
            sessions=sessions,
        )
        portfolio = Portfolio(inputs, config, calendar)
        book = PathBook(management, calendar, context, reviews, end)
        account = _Account(profile, portfolio, book, marks)
        portfolio.on_open = _opener(account)
        for day in sessions:
            portfolio.push_close(day)
        accounts.append(account)

    def tickers(day: date) -> list[str]:
        day_cands = by_day.get(day)
        wanted: set[str] = (
            {str(x) for x in day_cands.get_column("ticker").to_list()}
            if day_cands is not None
            else set()
        )
        before = by_day.get(previous[day])
        extra = before.get_column("instrument_id").to_list() if before is not None else []
        for a in accounts:
            wanted |= a.book.held_tickers(day, extra)
        return sorted(wanted | watchlist.tickers(day))

    order = 0
    states = 0
    unfilled = 0
    for i, (day, minute) in enumerate(sessions_minutes(data_root, sessions, tickers)):
        open_ts = calendar.session_open(day)
        n_minutes = calendar.session_minutes(day)
        day_cands = by_day.get(day)
        opens = watchlist.opens(day, day_cands)
        full = (
            session_state(
                minute,
                open_ts,
                opens,
                exempt_open_bar=quality.exempt_open_bar,
                exempt_after_gap_minutes=quality.exempt_after_gap_minutes,
            )
            if minute is not None
            else None
        )
        raw = (
            minute.filter(~pl.col("is_close_bar")) if minute is not None else None
        )  # the bars, as they arrive
        if raw is not None:
            raw = raw.with_columns(
                ((pl.col("ts") - open_ts).dt.total_minutes()).alias("_minute")
            ).sort("_minute", "ticker")
        all_tickers = sorted(set(full.get_column("ticker").to_list())) if full is not None else []
        for a in accounts:
            a.bars = {t: _bars(full, t) for t in all_tickers} if full is not None else {}
            a.minute = -1
            first = {t: float(b.open[0]) for t, b in a.bars.items() if len(b)}
            a.book.begin_day(day, first)
            for f in list(a.followed.values()):
                a.emit(f)
        members = (
            watchlist.members(day, day_cands)
            if day_cands is not None and top_n is not None
            else None
        )
        bar_minutes = (
            sorted(set(raw.get_column("_minute").to_list()))
            if raw is not None and day_cands is not None
            else []
        )  # without candidates, the paths take the whole session at its close
        first_k = entry.first_minute
        last_k = n_minutes - entry.last_minute_before_close + 1
        pending: pl.DataFrame | None = None  # orders posted at the previous bar
        pending_minute = -2
        for k in bar_minutes:
            if k < 0 or k >= n_minutes:
                continue
            assert raw is not None
            ts_k = open_ts + k * ONE_MINUTE
            known = raw.filter(pl.col("_minute") <= k).drop("_minute")
            state_k: pl.DataFrame | None = None
            if first_k <= k <= last_k:  # signals of the entry window and their fills
                state_k = session_state(
                    known,
                    open_ts,
                    opens,
                    exempt_open_bar=quality.exempt_open_bar,
                    exempt_after_gap_minutes=quality.exempt_after_gap_minutes,
                )
                states += 1
            # 1. the paths held receive bar k
            for a in accounts:
                _feed(a, day, k)
            # 2. orders of bar k - 1 fill at the Open of bar k: entry decisions at that instant
            filled: list[dict[str, Any]] = []
            if pending is not None and pending_minute == k - 1 and state_k is not None:
                bar_k = state_k.filter(pl.col("minute") == k).select(
                    "ticker", pl.col("open").alias("_open"), pl.col("volume").alias("_volume")
                )
                for row in pending.join(bar_k, on="ticker", how="inner").iter_rows(named=True):
                    limit = row["_limit"]
                    if not orders.fills(entry.direction, limit, row["_open"]):
                        continue
                    filled.append(row)
            if pending is not None:
                unfilled += pending.height - len(filled)
            if filled:
                assert state_k is not None
                frame = pl.DataFrame(filled, infer_schema_length=None).with_columns(
                    pl.lit(ts_k).cast(pl.Datetime("us", "UTC")).alias("entry_ts")
                )
                frame = priority_sort(frame, strategy.risk.priority)
                if members is not None:
                    for r in note_rows(
                        day,
                        state_k,
                        members,
                        [k],
                        top_n or 0,
                        gaps.get(day),
                        watchlist.empty_share,
                    ):
                        note[(day, k)] = NoteRow(
                            spy_gap_pct=r["spy_gap_pct"],
                            wl_size=int(r["wl_size"]),
                            wl_priced=int(r["wl_priced"]),
                            wl_up=r["wl_up"],
                            top_up=r["top_up"],
                        )
                for a in accounts:
                    held = a.book.holdings(day, ACTIONABLE)
                    for r in mark_rows(day, state_k, held, [k]):
                        if r["minute"] is not None:
                            a.marks.setdefault((day, k), {})[r["instrument_id"]] = (
                                r["price"],
                                r["prev_close"],
                            )
                ctx = context.filter(
                    (pl.col("session") == day)
                    & pl.col("instrument_id").is_in(frame.get_column("instrument_id").to_list())
                )
                factors = dict(ctx.select("instrument_id", FACTOR).iter_rows())
                for row in frame.iter_rows(named=True):
                    factor = factors.get(row["instrument_id"])
                    if factor is None:
                        continue
                    row = {**row, "fill_price": float(row["_open"]), "outcome": FILLED}
                    iid, ticker = str(row["instrument_id"]), str(row["ticker"])
                    signal_id = signal_key(day, iid, int(row["minute"]))
                    for a in accounts:
                        infos: dict[str, PathInfo] = {}
                        for path in signal_paths(management, day, row, float(factor), open_ts):
                            info = path_info(path)
                            infos[info.layout] = info
                            a.waiting[info.path_id] = (
                                path,
                                {"signal_id": signal_id, "kind": ACTIONABLE},
                            )
                        limit = row["limit"]
                        a.portfolio.push_candidate(
                            Candidate(
                                signal_id=signal_id,
                                session=day,
                                instrument_id=iid,
                                ticker=ticker,
                                minute=int(row["minute"]),
                                ts=ts_k,
                                limit=float(limit if limit is not None else row["threshold"]),
                                stop=float(row["stop"]),
                                next_volume=None
                                if row["_volume"] is None
                                else float(row["_volume"]),
                                flagged=bool(row.get("flagged") or False),
                                order=order,
                                paths=infos,
                            )
                        )
                    order += 1
            for a in accounts:
                a.portfolio.run_until(ts_k)
                a.waiting.clear()
            # 3. signals of bar k post their orders for bar k + 1
            pending = None
            if day_cands is not None and state_k is not None:
                sig = session_signals(
                    day_cands.select(keep), state_k, entry, session_minutes=n_minutes
                )
                now = (
                    sig.filter((pl.col("minute") == k) & (pl.col("outcome") == NOT_FILLED))
                    if sig.height
                    else sig
                )
                if now.height:
                    limits = [
                        orders.Order(
                            float("inf") if entry.direction == "long" else float("-inf")
                        ).limit
                        if entry.market
                        else orders.entry_order(entry.direction, t, st, entry.band).limit
                        for t, st in now.select("threshold", "stop").iter_rows()
                    ]
                    pending = now.with_columns(pl.Series("_limit", limits, pl.Float64))
                    pending_minute = k
        if pending is not None:  # orders of the last bar: no next bar in the session
            unfilled += pending.height
        # close of the session
        close_ts = calendar.session_close(day)
        for a in accounts:
            _feed(a, day, n_minutes)
            held = a.book.holdings(day, ACTIONABLE)
            for r in mark_rows(day, full, held, []):
                a.marks.setdefault((day, None), {})[r["instrument_id"]] = (
                    r["price"],
                    r["prev_close"],
                )
            for f in list(a.followed.values()):
                a.emit(f)
            a.book.end_day(day)
            for key, f in list(a.followed.items()):
                a.emit(f)
                if f.path.closed:
                    del a.followed[key]
            a.portfolio.run_until(close_ts)
        if (i + 1) % 20 == 0:
            log(
                f"  séances : {i + 1} / {len(sessions)} "
                f"({human_duration(time.perf_counter() - began)})"
            )
    runs: list[ReferenceRun] = []
    for a in accounts:
        a.portfolio.run_until(None)
        result = a.portfolio.finish()
        runs.append(
            ReferenceRun(
                a.profile.name,
                result,
                rows_frame(result.trades),
                rows_frame(result.decisions),
                rows_frame(result.equity),
                rows_frame(result.shadows),
            )
        )
    return Reference(
        runs, cands.height, len(sessions), states, unfilled, time.perf_counter() - began
    )


def _feed(a: _Account, day: date, upto: int) -> None:
    """Give every path followed its bars of minutes (`a.minute`, `upto`], in order."""
    for f in list(a.followed.values()):
        if f.path.closed:
            continue
        ticker = _ticker_today(a, f, day) or f.trade.candidate.ticker
        bars = a.bars.get(ticker)
        info = _today(a, f.path)
        if bars is None or info is None:
            continue
        lo = int(np.searchsorted(bars.minute, a.minute, side="right"))
        hi = int(np.searchsorted(bars.minute, upto, side="right"))
        for k in range(lo, hi):
            f.path.on_bar(info, bars, k)
            if f.path.closed:
                break
        a.emit(f)
    a.minute = max(a.minute, upto)


def _today(a: _Account, path: Path) -> Day | None:
    for p, _, info in a.book.today:
        if p is path:
            return info
    return None


def _ticker_today(a: _Account, f: _Followed, day: date) -> str | None:
    """Ticker of the trade's instrument on `day` (a symbol can change)."""
    rows = a.book.by_day.get(day)
    if rows is None:
        return None
    hit = rows.filter(pl.col("instrument_id") == f.trade.candidate.instrument_id)
    return None if hit.height == 0 else hit.get_column("ticker")[0]


def _opener(a: _Account) -> Callable[[Trade], None]:
    """Portfolio hook: a trade (or a shadow) opens; its path is followed from the fill bar."""

    def on_open(trade: Trade) -> None:
        path, meta = a.waiting.pop(trade.path.path_id)
        day = trade.candidate.session
        info = a.book.add(path, trade.candidate.instrument_id, meta, day)
        f = _Followed(trade, path, 1)
        a.followed[id(path)] = f
        a.emit(f)  # an exit at the fill (filled through the stop)
        if info is None or path.closed:
            return
        bars = a.bars.get(trade.candidate.ticker)
        if bars is not None:
            lo = int(np.searchsorted(bars.minute, trade.candidate.minute + 1, side="left"))
            hi = int(np.searchsorted(bars.minute, a.minute, side="right"))
            for k in range(lo, hi):
                path.on_bar(info, bars, k)
                if path.closed:
                    break
        a.emit(f)

    return on_open


def compare(
    bc: Sequence[tuple[str, pl.DataFrame, pl.DataFrame, pl.DataFrame]],
    ref: Sequence[ReferenceRun],
    tolerance: float = 1e-6,
) -> list[dict[str, Any]]:
    """One row per profile: trades, equity and decisions (signal, motive, shadow) of passes
    B + C (name, trades, equity, decisions) against the reference mode."""
    rows: list[dict[str, Any]] = []
    by_name = {r.profile: r for r in ref}
    for name, trades, equity, decisions in bc:
        r = by_name[name]
        row = {"profile": name, **_diff(trades, r.trades, equity, r.equity, tolerance)}
        same = _decision_keys(decisions) == _decision_keys(r.decisions)
        row["decisions_bc"] = decisions.height
        row["decisions_ref"] = r.decisions.height
        row["same_decisions"] = same
        row["equivalent"] = bool(row["equivalent"]) and same
        rows.append(row)
    return rows


def _decision_keys(d: pl.DataFrame) -> list[tuple[Any, ...]]:
    if d.height == 0:
        return []
    return [tuple(r) for r in d.select("signal_id", "motive", "shadow").iter_rows()]


TRADE_KEYS = ("signal_id", "layout", "qty", "tranche_qty", "exit_ts", "exit_type")
TRADE_VALUES = ("entry_price", "commissions", "proceeds", "net", "r")


def _diff(
    t1: pl.DataFrame, t2: pl.DataFrame, e1: pl.DataFrame, e2: pl.DataFrame, tol: float
) -> dict[str, Any]:
    def keyed(t: pl.DataFrame) -> list[tuple[Any, ...]]:
        if t.height == 0:
            return []
        return [tuple(r) for r in t.select(TRADE_KEYS).iter_rows()]

    k1, k2 = keyed(t1), keyed(t2)
    same_trades = k1 == k2
    value_gap = 0.0
    if same_trades and t1.height:
        for col in TRADE_VALUES:
            a = t1.get_column(col).fill_null(0.0).to_list()
            b = t2.get_column(col).fill_null(0.0).to_list()
            value_gap = max(value_gap, *(abs(x - y) for x, y in zip(a, b, strict=True)))
    equity_gap = float("inf")
    if (
        e1.height == e2.height
        and e1.height
        and e1.get_column("session").to_list() == e2.get_column("session").to_list()
    ):
        equity_gap = max(
            abs(x - y)
            for x, y in zip(
                e1.get_column("equity").to_list(),
                e2.get_column("equity").to_list(),
                strict=True,
            )
        )
    first = next(
        (i for i, (x, y) in enumerate(zip(k1, k2, strict=False)) if x != y),
        min(len(k1), len(k2)) if len(k1) != len(k2) else None,
    )
    return {
        "trades_bc": t1.height,
        "trades_ref": t2.height,
        "same_trades": same_trades,
        "max_value_gap": value_gap,
        "max_equity_gap": equity_gap,
        "equivalent": same_trades and value_gap <= tol and equity_gap <= tol,
        "first_difference": None if first is None else first,
    }


def choose_instruments(candidates: pl.DataFrame, n: int) -> list[str]:
    """The n instruments most often ACTIONNABLE over the period (ties: instrument_id)."""
    per = (
        candidates.filter(pl.col("kind") == ACTIONABLE)
        .group_by("instrument_id")
        .agg(pl.len().alias("n"))
        .sort(["n", "instrument_id"], descending=[True, False])
        .head(n)
    )
    return per.get_column("instrument_id").to_list()
