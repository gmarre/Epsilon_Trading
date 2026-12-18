"""`noam signals`: pass B (entry signals, P1-09, and trade paths, P1-10) on DATA_ROOT.

Pass A runs first (its outputs are written as by `noam funnel`). Its ACTIONNABLE rows, and
with `--ghosts` the rows refused by a single criterion (D65 ghost trajectories), go through
the entry of the strategy on the minute bars of their session (`engine.signals`).

Values frozen at D-1 (levels, `D1.<NAME>`) are quoted at the scale of D-1: they are brought
to the scale of D by (F(D) / F(D-1)) ** e, e being the split exponent of their program
(-1 for a price, +1 for a volume; F = adj_factor of base/daily_adj, adjusted = raw x F).
The minute bars are raw prices of D. The gap of D compares the official open of D to the
close of D-1, both adjusted (an equal open is not a gap, within a relative 1e-9).

Each filled signal then gets its paths until the exit (`engine.paths`, `engine.path_book`):
the loop runs over every session up to the end of the run, reading the minute bars of the
candidates of the session and of the instruments held by an open path.

Outputs (`DATA_ROOT/runs/signals/<strategy id>/<from>_<to>_<hash12>/`, regenerable):
`signals.parquet` (one row per signal), `paths.parquet` (one row per path),
`trade_paths.parquet` (events of the paths), `session_note.parquet` and `marks.parquet`
(inputs of the SA and of the marks of pass C, `engine.session_note`), `stats.md`,
`manifest.json`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.core.paths import stored_path
from noam.data.base.minute import minute_partition
from noam.data.base.quality import data_quality_version, load_quality, read_clean_minute
from noam.data.base.quality import read_corrections as read_year_corrections
from noam.data.ingest.runlog import human_duration
from noam.engine.funnel import RVOL_BASE, FunnelPlan
from noam.engine.pass_a import git_commit, run_pass_a, strategy_path
from noam.engine.path_book import PathBook, earnings_reviews, path_context
from noam.engine.paths import ManagementPlan, compile_management
from noam.engine.session_note import (
    MARK_SCHEMA,
    NOTE_SCHEMA,
    mark_rows,
    note_rows,
    open_scan_ids,
    spy_gaps,
    watchlist_expr,
)
from noam.engine.signals import FILLED, NOT_FILLED, REFUSED, EntryPlan, session_signals
from noam.features.intraday import session_state
from noam.features.report import inputs
from noam.guards.earnings import hold_rule
from noam.research.periods import PeriodUse
from noam.strategy import schema as s
from noam.strategy.blocks.regime import sa_params
from noam.strategy.hard_rules import load_hard_rules
from noam.strategy.validate import Loaded

Log = Callable[[str], None]
FACTOR = "adj_factor"
MINUTE_COLUMNS = ("ticker", "ts", "open", "high", "low", "close", "volume", "is_close_bar")
# signals of a session from its candidates (`signal_inputs`) and its minute bars
SignalSource = Callable[[pl.DataFrame, pl.DataFrame], pl.DataFrame]
ACTIONABLE, GHOST = "actionable", "ghost"


def signals_dir(data_root: Path, loaded: Loaded, start: date, end: date) -> Path:
    assert loaded.strategy is not None
    name = f"{start.isoformat()}_{end.isoformat()}_{loaded.content_hash[:12]}"
    return data_root / "runs" / "signals" / loaded.strategy.meta.id / name


def select_candidates(log: pl.DataFrame, ghosts: bool) -> pl.DataFrame:
    """ACTIONNABLE rows, and the rows refused by exactly one criterion (FALSE or UNKNOWN)."""
    kind = pl.when(pl.col("actionable")).then(pl.lit(ACTIONABLE))
    if ghosts:
        kind = kind.when(pl.col("n_failed") == 1).then(pl.lit(GHOST))
    out = log.with_columns(kind.otherwise(None).alias("kind")).filter(pl.col("kind").is_not_null())
    return out.with_columns(
        pl.when(pl.col("kind") == GHOST)
        .then(pl.concat_list("failed", "unknown").list.first())
        .otherwise(None)
        .alias("ghost_reason")
    )


def daily_context(data_root: Path, calendar: TradingCalendar, keys: pl.DataFrame) -> pl.DataFrame:
    """session, instrument_id, official_open (raw at D), gap_pct, f_ratio = F(D)/F(D-1) and
    d1_close (close of D-1, raw at the scale of D)."""
    sessions = sorted(keys.get_column("session").unique().to_list())
    if not sessions:
        return pl.DataFrame(
            schema={
                "session": pl.Date,
                "instrument_id": pl.String,
                "official_open": pl.Float64,
                "gap_pct": pl.Float64,
                "f_ratio": pl.Float64,
                "d1_close": pl.Float64,
            }
        )
    prev = pl.DataFrame(
        {"session": sessions, "prev": [calendar.previous_session(d) for d in sessions]},
        schema={"session": pl.Date, "prev": pl.Date},
    )
    years = sorted({d.year for d in sessions} | {calendar.previous_session(sessions[0]).year})
    daily = inputs(data_root).daily
    ids = keys.get_column("instrument_id").unique().to_list()
    rows = (
        pl.scan_parquet([daily[y] for y in years if y in daily])
        .select("session", "instrument_id", "open", "close", FACTOR)
        .filter(pl.col("instrument_id").is_in(ids))
        .collect()
    )
    before = rows.select(
        pl.col("session").alias("prev"),
        "instrument_id",
        pl.col("close").alias("prev_close"),
        pl.col(FACTOR).alias("prev_factor"),
    )
    ratio = pl.col("open") / pl.col("prev_close") - 1.0
    return (
        keys.select("session", "instrument_id")
        .unique()
        .join(prev, on="session", how="left")
        .join(rows, on=["session", "instrument_id"], how="left")
        .join(before, on=["prev", "instrument_id"], how="left")
        .select(
            "session",
            "instrument_id",
            (pl.col("open") / pl.col(FACTOR)).alias("official_open"),
            (100.0 * pl.when(ratio.abs() <= 1e-9).then(0.0).otherwise(ratio)).alias("gap_pct"),
            (pl.col(FACTOR) / pl.col("prev_factor")).alias("f_ratio"),
            (pl.col("prev_close") / pl.col(FACTOR)).alias("d1_close"),
        )
    )


def _exponent(plan: FunnelPlan, column: str) -> int:
    """Split exponent of a program's value (own adjustment factor only)."""
    return dict(plan.programs[column].scale).get(FACTOR, 0)


def to_session_scale(cands: pl.DataFrame, plan: FunnelPlan) -> pl.DataFrame:
    """Levels (as `<name>`) and `D1.<NAME>` columns brought to the scale of D."""
    exprs: list[pl.Expr] = []
    for name, column in plan.levels.items():
        e = _exponent(plan, column)
        exprs.append((pl.col(f"level_{name}") * pl.col("f_ratio").pow(e)).alias(name))
    for name, column in plan.entry_inputs.items():
        e = _exponent(plan, column)
        value = pl.col(f"D1.{name}")
        exprs.append((value * pl.col("f_ratio").pow(e) if e else value).alias(f"D1.{name}"))
    return cands.with_columns(exprs)


@dataclass(frozen=True)
class PassB:
    signals: pl.DataFrame
    candidates: pl.DataFrame
    paths: pl.DataFrame
    events: pl.DataFrame
    note: pl.DataFrame
    marks: pl.DataFrame
    out: Path
    timing: dict[str, float]


def sessions_minutes(
    data_root: Path,
    sessions: Sequence[date],
    tickers: Callable[[date], list[str]],
) -> Iterator[tuple[date, pl.DataFrame | None]]:
    """Minute bars of each session (the tickers asked for it), the next one prefetched.

    `tickers(day)` is called just before the read of `day` is submitted, that is before the
    previous session is processed: it must return a superset of the tickers needed. A
    session without ticker or without minute partition gives None."""
    corrections: dict[int, pl.DataFrame] = {}

    def read(day: date, wanted: list[str]) -> pl.DataFrame | None:
        if not wanted or not minute_partition(data_root, day).is_file():
            return None
        if day.year not in corrections:
            corrections[day.year] = read_year_corrections(data_root, day.year)
        return read_clean_minute(
            data_root, day, corrections[day.year], columns=MINUTE_COLUMNS, tickers=wanted
        )

    with ThreadPoolExecutor(max_workers=1) as pool:
        pending: Future[pl.DataFrame | None] | None = None
        for i, day in enumerate(sessions):
            frame = pending.result() if pending is not None else read(day, tickers(day))
            if i + 1 < len(sessions):
                nxt = sessions[i + 1]
                pending = pool.submit(read, nxt, tickers(nxt))
            else:
                pending = None
            yield day, frame


def candidates_of(
    data_root: Path,
    calendar: TradingCalendar,
    funnel_log: pl.DataFrame,
    plan: FunnelPlan,
    *,
    ghosts: bool,
    instruments: Collection[str] | None = None,
) -> pl.DataFrame:
    """Candidates of pass A with their daily context, at the scale of their session."""
    cands = select_candidates(funnel_log, ghosts)
    if instruments is not None:
        cands = cands.filter(pl.col("instrument_id").is_in(sorted(instruments)))
    context = daily_context(data_root, calendar, cands)
    return to_session_scale(
        cands.join(context, on=["session", "instrument_id"], how="left"), plan
    ).filter(pl.col("ticker").is_not_null())


def signal_inputs(plan: FunnelPlan) -> list[str]:
    """Columns of the candidates given to `session_signals` (carried to the signals)."""
    return [
        "session",
        "instrument_id",
        "ticker",
        "kind",
        "ghost_reason",
        "rank",
        "gap_pct",
        "f_ratio",
        *plan.levels,
        *[f"D1.{n}" for n in plan.entry_inputs],
    ]


@dataclass(frozen=True)
class NoteWatchlist:
    """Watchlist of the session note (SA). `scans`: the candidates of the scans on the
    sessions with an ACTIONNABLE, by session; None: the ACTIONNABLE rows themselves."""

    in_watchlist: pl.Expr
    scans: Mapping[date, pl.DataFrame] | None
    empty_share: float | None

    def members(self, day: date, day_cands: pl.DataFrame) -> pl.DataFrame:
        if self.scans is None:
            return watchlist_members(day_cands, self.in_watchlist)
        rows = self.scans.get(day)
        return _member_columns(day_cands.head(0) if rows is None else rows)

    def opens(self, day: date, day_cands: pl.DataFrame | None) -> pl.DataFrame:
        """Official opens of the candidates and of the members (bad-tick filter)."""
        frames = [
            f.select("ticker", "official_open")
            for f in (day_cands, self.scans.get(day) if self.scans is not None else None)
            if f is not None
        ]
        if not frames:
            return pl.DataFrame(schema={"ticker": pl.String, "official_open": pl.Float64})
        return pl.concat(frames).unique(subset="ticker", keep="first", maintain_order=True)

    def tickers(self, day: date) -> set[str]:
        rows = None if self.scans is None else self.scans.get(day)
        return set() if rows is None else {str(t) for t in rows.get_column("ticker").to_list()}


def note_watchlist(
    data_root: Path,
    calendar: TradingCalendar,
    funnel_log: pl.DataFrame,
    plan: FunnelPlan,
    strategy: s.Strategy,
    cands: pl.DataFrame,
) -> NoteWatchlist:
    in_watchlist = watchlist_expr(open_scan_ids(strategy))
    regime = strategy.regime
    if not isinstance(regime, s.RegimeSituationalAwareness) or not regime.enabled:
        return NoteWatchlist(in_watchlist, None, None)
    empty = 0.5 if regime.empty_watchlist == "neutral" else None
    if regime.note_watchlist == "actionable":
        return NoteWatchlist(in_watchlist, None, empty)
    sessions = cands.filter(pl.col("kind") == ACTIONABLE).get_column("session").unique()
    rows = funnel_log.filter(pl.col("session").is_in(sessions.implode()) & in_watchlist)
    rows = to_session_scale(
        rows.join(
            daily_context(data_root, calendar, rows), on=["session", "instrument_id"], how="left"
        ),
        plan,
    ).filter(pl.col("ticker").is_not_null())
    by_day = {
        k[0]: v
        for k, v in rows.partition_by("session", as_dict=True, maintain_order=True).items()  # pyright: ignore[reportUnknownVariableType]
    }
    return NoteWatchlist(in_watchlist, by_day, empty)


def watchlist_members(day_cands: pl.DataFrame, in_watchlist: pl.Expr) -> pl.DataFrame:
    """ACTIONNABLE rows of the SA watchlist of a session (`note_rows`)."""
    return _member_columns(day_cands.filter((pl.col("kind") == ACTIONABLE) & in_watchlist))


def _member_columns(rows: pl.DataFrame) -> pl.DataFrame:
    rvol_base = f"D1.{RVOL_BASE}"
    return rows.select(
        "ticker",
        "instrument_id",
        pl.col("d1_close").alias("prev_close"),
        pl.col(rvol_base).alias("rvol_base")
        if rvol_base in rows.columns
        else pl.lit(None, pl.Float64).alias("rvol_base"),
    )


def management_of(loaded: Loaded) -> ManagementPlan:
    """Management rules of the strategy and HR-05 (tightened by its account_rules)."""
    assert loaded.strategy is not None
    strategy = loaded.strategy
    overrides = strategy.account_rules.overrides() if strategy.account_rules.enabled else {}
    return compile_management(strategy, hold_rule(load_hard_rules(), overrides))


def run_pass_b(
    data_root: Path,
    loaded: Loaded,
    plan: FunnelPlan,
    entry: EntryPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    *,
    ghosts: bool,
    log: Log = print,
    instruments: Collection[str] | None = None,
    out: Path | None = None,
    source: SignalSource | None = None,
    manifest_extra: Mapping[str, object] | None = None,
) -> PassB:
    """Pass B over the period. `instruments`: only these candidates (equivalence test of the
    reference mode, P1-12), written to `out` instead of the folder of the strategy. `source`:
    the signals of a session in place of the triggers of the strategy (random entry, D67),
    also written to `out`; `manifest_extra` completes its manifest."""
    if source is not None and out is None:
        raise ValueError("une source de signaux s'écrit dans son propre dossier (out)")
    assert loaded.strategy is not None
    management = management_of(loaded)
    reviews = earnings_reviews(data_root, management, calendar)  # fails early without events
    timing: dict[str, float] = {}
    began = time.perf_counter()
    pass_a = run_pass_a(data_root, loaded, plan, calendar, start, end, use, log=log)
    timing["pass_a"] = time.perf_counter() - began
    log(f"Passe A : {human_duration(timing['pass_a'])}")

    began = time.perf_counter()
    cands = candidates_of(
        data_root, calendar, pass_a.result.log, plan, ghosts=ghosts, instruments=instruments
    )
    warmup = loaded.strategy.research.periods.warmup_sessions
    instruments = cands.get_column("instrument_id").unique().to_list()
    book = PathBook(
        management,
        calendar,
        path_context(data_root, calendar, instruments, start, end, management, warmup),
        reviews,
        end,
    )
    timing["context"] = time.perf_counter() - began

    quality = load_quality().minute_bad_ticks
    by_day = cands.partition_by("session", as_dict=True, maintain_order=True)
    days = sorted(key[0] for key in by_day)  # pyright: ignore[reportUnknownVariableType]
    cand_days: list[date] = [d for d in days if isinstance(d, date)]
    sessions = calendar.sessions_in_range(cand_days[0], end) if cand_days else []
    cand_tickers = {
        d: by_day[(d,)].get_column("ticker").unique().sort().to_list() for d in cand_days
    }
    cand_ids = {d: by_day[(d,)].get_column("instrument_id").unique().to_list() for d in cand_days}
    previous = {d: calendar.previous_session(d) for d in sessions}
    regime = loaded.strategy.regime
    top_n = (
        int(sa_params(regime.params)["top_n"])
        if isinstance(regime, s.RegimeSituationalAwareness) and regime.enabled
        else None
    )
    gaps = spy_gaps(data_root, sessions) if top_n is not None else {}
    watchlist = note_watchlist(data_root, calendar, pass_a.result.log, plan, loaded.strategy, cands)
    notes: list[dict[str, object]] = []
    marks: list[dict[str, object]] = []

    def tickers(day: date) -> list[str]:
        # candidates of the day, open paths, and the candidates of the session before (their
        # fills open paths before this session is read)
        held = book.held_tickers(day, cand_ids.get(previous[day], []))
        return sorted(set(cand_tickers.get(day, [])) | held | watchlist.tickers(day))

    keep = signal_inputs(plan)
    parts: list[pl.DataFrame] = []
    read_s = compute_s = paths_s = 0.0
    began = time.perf_counter()
    mark = began
    for i, (day, minute) in enumerate(sessions_minutes(data_root, sessions, tickers)):
        now = time.perf_counter()
        read_s += now - mark
        state = None
        minutes: list[int] = []
        if minute is not None:
            day_cands = by_day.get((day,))
            opens = watchlist.opens(day, day_cands)
            state = session_state(
                minute,
                calendar.session_open(day),
                opens,
                exempt_open_bar=quality.exempt_open_bar,
                exempt_after_gap_minutes=quality.exempt_after_gap_minutes,
            )
            if day_cands is not None:
                sig = (
                    source(day_cands.select(keep), state)
                    if source is not None
                    else session_signals(
                        day_cands.select(keep),
                        state,
                        entry,
                        session_minutes=calendar.session_minutes(day),
                    )
                )
                split = time.perf_counter()
                compute_s += split - now
                now = split
                if sig.height:
                    parts.append(sig)
                    book.open_paths(day, sig)
                    minutes = _decision_minutes(sig)
                    if minutes and top_n is not None:
                        members = watchlist.members(day, day_cands)
                        notes += note_rows(
                            day,
                            state,
                            members,
                            minutes,
                            top_n,
                            gaps.get(day),
                            watchlist.empty_share,
                        )
        held = book.holdings(day, ACTIONABLE)
        if held.height:
            marks += mark_rows(day, state, held, minutes)
        book.advance(day, state)
        mark = time.perf_counter()
        paths_s += mark - now
        if (i + 1) % 250 == 0:
            log(f"  séances : {i + 1} / {len(sessions)} ({human_duration(mark - began)})")
    timing["minute_read"] = read_s
    timing["signals"] = compute_s
    timing["paths"] = paths_s
    paths, events = book.results()
    note = pl.DataFrame(notes, schema=NOTE_SCHEMA) if notes else pl.DataFrame(schema=NOTE_SCHEMA)
    mark = pl.DataFrame(marks, schema=MARK_SCHEMA) if marks else pl.DataFrame(schema=MARK_SCHEMA)
    signals = (
        pl.concat(parts, how="diagonal_relaxed")
        if parts
        else pl.DataFrame(schema={"session": pl.Date})
    )
    out = out if out is not None else signals_dir(data_root, loaded, start, end)
    out.mkdir(parents=True, exist_ok=True)
    signals.write_parquet(out / "signals.parquet")
    paths.write_parquet(out / "paths.parquet")
    events.write_parquet(out / "trade_paths.parquet")
    note.write_parquet(out / "session_note.parquet")
    mark.write_parquet(out / "marks.parquet")
    text = stats_report(signals, cands, entry, ghosts, timing, paths)
    (out / "stats.md").write_text(text + "\n", encoding="utf-8", newline="\n")
    manifest = {
        "kind": "signals",
        "strategy": {
            "id": loaded.strategy.meta.id,
            "version": loaded.strategy.meta.version,
            "content_hash": loaded.content_hash,
            "path": strategy_path(loaded.path),
        },
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "periods_touched": list(use.touched),
        "validation_unlocked": use.unlocks_validation,
        "ghosts": ghosts,
        "funnel_run": stored_path(data_root, pass_a.out),
        "feature_store": pass_a.store_key,
        "data_quality_version": data_quality_version(),
        "hard_rules_version": load_hard_rules().version,
        "earnings_reviews": reviews.height,
        "git_commit": git_commit(),
        "rows": {
            "candidates": cands.height,
            "signals": signals.height,
            "paths": paths.height,
            "path_events": events.height,
            "session_note": note.height,
            "marks": mark.height,
        },
        "layouts": list(management.layouts),
        "timing_s": {k: round(v, 1) for k, v in timing.items()},
        **(manifest_extra or {}),
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return PassB(signals, cands, paths, events, note, mark, out, timing)


def _decision_minutes(signals: pl.DataFrame) -> list[int]:
    """Fill minutes (signal minute + 1) of the filled ACTIONNABLE signals: the entry
    decisions of pass C, taken at the Open of the fill minute (ADR 0024, P1-12)."""
    if signals.height == 0 or "outcome" not in signals.columns:
        return []
    rows = signals.filter((pl.col("kind") == ACTIONABLE) & (pl.col("outcome") == FILLED))
    return sorted({int(m) + 1 for m in rows.get_column("minute").to_list()})


def _table(df: pl.DataFrame) -> str:
    with pl.Config(
        tbl_rows=-1,
        tbl_cols=-1,
        tbl_width_chars=200,
        tbl_hide_dataframe_shape=True,
        tbl_hide_column_data_types=True,
        float_precision=2,
    ):
        return str(df)


def summary(signals: pl.DataFrame, cands: pl.DataFrame, kind: str) -> pl.DataFrame:
    """Per year: candidates, candidates with a signal, signals, accepted, filled, flagged."""
    c = cands.filter(pl.col("kind") == kind).with_columns(pl.col("session").dt.year().alias("year"))
    per_c = c.group_by("year").agg(
        pl.len().alias("candidats"), pl.col("session").n_unique().alias("séances")
    )
    if signals.height == 0 or "kind" not in signals.columns:
        return per_c.sort("year")
    s = signals.filter(pl.col("kind") == kind).with_columns(
        pl.col("session").dt.year().alias("year")
    )
    first = (
        s.group_by("session", "instrument_id")
        .agg(pl.len())
        .group_by(pl.col("session").dt.year().alias("year"))
        .agg(pl.len().alias("avec signal"))
    )
    per_s = s.group_by("year").agg(
        pl.len().alias("signaux"),
        (pl.col("outcome") != REFUSED).sum().alias("acceptés"),
        (pl.col("outcome") == FILLED).sum().alias("exécutés"),
        (pl.col("outcome") == NOT_FILLED).sum().alias("non exécutés"),
        (pl.col("flagged") & (pl.col("outcome") == FILLED)).sum().alias("exécutés marqués"),
        pl.struct("session", "instrument_id")
        .filter(pl.col("outcome") == FILLED)
        .n_unique()
        .alias("titres-jours exécutés"),
    )
    return (
        per_c.join(first, on="year", how="left")
        .join(per_s, on="year", how="left")
        .fill_null(0)
        .sort("year")
    )


def filter_counts(signals: pl.DataFrame, entry: EntryPlan, kind: str) -> pl.DataFrame:
    s = signals.filter(pl.col("kind") == kind) if "kind" in signals.columns else signals
    rows: list[dict[str, object]] = []
    for fid in entry.filter_ids:
        col = f"f:{fid}"
        if col not in s.columns:
            continue
        values = s.get_column(col)
        rows.append(
            {
                "filtre": fid,
                "VRAI": (values == "TRUE").sum(),
                "FAUX": (values == "FALSE").sum(),
                "INCONNU": (values == "UNKNOWN").sum(),
                "seul refus": s.filter(pl.col("failed") == [fid]).height,
            }
        )
    return pl.DataFrame(rows)


def note_counts(signals: pl.DataFrame, entry: EntryPlan, kind: str) -> pl.DataFrame:
    """FALSE filters by note (D69: RVOL insufficient with an unknown market cap)."""
    s = signals.filter(pl.col("kind") == kind) if "kind" in signals.columns else signals
    rows: list[dict[str, object]] = []
    for fid, notes in entry.notes:
        col = f"r:{fid}"
        if col not in s.columns:
            continue
        false = s.filter(pl.col(f"f:{fid}") == "FALSE")
        for nid, _ in notes:
            rows.append({"filtre": fid, "motif": nid, "FAUX": (false[col] == nid).sum()})
        rows.append({"filtre": fid, "motif": "(aucun)", "FAUX": false[col].is_null().sum()})
    return pl.DataFrame(rows)


MARKET_CAP = "D1.MKT_CAP"
LARGE_CAP = 10_000_000_000  # ENT-002: no RVOL filter at or above 10 B$


def market_cap_lines(signals: pl.DataFrame, kind: str) -> list[str]:
    """Coverage of the point-in-time market cap at the signals (D69)."""
    if MARKET_CAP not in signals.columns:
        return []
    s = signals.filter(pl.col("kind") == kind) if "kind" in signals.columns else signals
    if s.height == 0:
        return []
    cap = s.get_column(MARKET_CAP)
    known = int(cap.is_not_null().sum())
    large = int((cap >= LARGE_CAP).sum())
    return [
        f"Capitalisation connue à D-1 : {known} signaux sur {s.height} "
        f"({100 * known / s.height:.1f} %) ; au moins 10 Md$ : {large}.",
    ]


EXIT_LABELS = {
    "stop_initial": "stop initial",
    "stop_be": "stop au BE",
    "stop_trailing": "stop suiveur",
    "stop_day_low": "stop au plus bas du réexamen",
    "stop_opening_range": "stop suiveur sous MM",
    "target_r": "objectif en R",
    "extension": "palier d'extension",
    "review_partial": "réexamen (partiel)",
    "review_exit": "J4 temps",
    "close_exit": "sortie sous MM",
    "time_exit": "sortie temporelle",
    "earnings_exit": "earnings HR-05",
    "period_end": "fin de période",
    "data_end": "fin de données",
}


def path_lines(paths: pl.DataFrame) -> list[str]:
    """Counts of the paths by exit type, without any result (D66: no gain looked at)."""
    if paths.height == 0:
        return ["Aucun chemin (aucun signal exécuté)."]
    lines: list[str] = []
    for (kind,), part in sorted(
        paths.partition_by("kind", as_dict=True).items(),  # pyright: ignore[reportUnknownArgumentType]
        key=lambda kv: str(kv[0][0]),  # pyright: ignore[reportUnknownLambdaType]
    ):
        by_exit = (
            part.group_by("exit_type", "layout")
            .agg(pl.len().alias("n"))
            .pivot(on="layout", index="exit_type", values="n")
            .fill_null(0)
            .with_columns(
                pl.col("exit_type").replace_strict(EXIT_LABELS, default=pl.col("exit_type"))
            )
            .rename({"exit_type": "sortie"})
            .sort("sortie")
        )
        by_exit = by_exit.select("sortie", *sorted(c for c in by_exit.columns if c != "sortie"))
        per = part.group_by("layout").agg(
            pl.len().alias("chemins"),
            pl.col("days").median().alias("séances (médiane)"),
            pl.col("days").quantile(0.9).alias("séances (p90)"),
            pl.col("free_ts").is_not_null().sum().alias("libres avant sortie"),
            (pl.col("follow_days") > 0).sum().alias("suivi sous MM"),
            (pl.col("soft_stops") > 0).sum().alias("stop logiciel posé"),
            pl.col("late_1r").fill_null(False).sum().alias("1R après J3"),
            pl.col("late_2r").fill_null(False).sum().alias("2R après J3"),
            (pl.col("earnings_reviews") > 0).sum().alias("revues HR-05"),
            pl.col("earnings_held").sum().alias("gardés HR-05"),
            pl.col("flagged").sum().alias("marqués D63"),
        )
        label = "ACTIONNABLES" if kind == ACTIONABLE else "fantômes"
        lines += [f"### {label}", "", _table(per.sort("layout")), "", _table(by_exit), ""]
    return lines


def stats_report(
    signals: pl.DataFrame,
    cands: pl.DataFrame,
    entry: EntryPlan,
    ghosts: bool,
    timing: dict[str, float],
    paths: pl.DataFrame | None = None,
) -> str:
    lines = [
        "# Passe B (1) : signaux d'entrée",
        "",
        "Un signal = un nouveau franchissement du seuil dans la fenêtre d'entrée. Accepté : "
        "tous les filtres d'entrée VRAIS ; exécuté : Open de la minute suivante dans la "
        "limite (EXE-003). Marqué : seuil, barre du signal ou stop issus d'une barre corrigée "
        "ou exemptée du filtre de bad ticks (D63).",
        "",
        "## Candidats ACTIONNABLES",
        "",
        _table(summary(signals, cands, ACTIONABLE)),
        "",
        "## Filtres d'entrée (signaux des ACTIONNABLES)",
        "",
        _table(filter_counts(signals, entry, ACTIONABLE)),
    ]
    if entry.notes:
        lines += ["", "Motifs des refus :", "", _table(note_counts(signals, entry, ACTIONABLE))]
    cap_lines = market_cap_lines(signals, ACTIONABLE)
    if cap_lines:
        lines += ["", *cap_lines]
    if ghosts:
        lines += [
            "",
            "## Fantômes (refusés par un seul critère de la passe A)",
            "",
            _table(summary(signals, cands, GHOST)),
        ]
        if signals.height and "kind" in signals.columns:
            g = signals.filter((pl.col("kind") == GHOST) & (pl.col("outcome") == FILLED))
            by = (
                g.group_by("ghost_reason")
                .agg(pl.len().alias("exécutés"))
                .sort("exécutés", descending=True)
            )
            lines += ["", "Exécutés par critère manqué :", "", _table(by)]
    if paths is not None:
        lines += [
            "",
            "# Passe B (2) : chemins des trades",
            "",
            "Un chemin par signal exécuté et par montage : `tranches` (trois stops, MM-006) et "
            "`single` (stop final unique, sous 3 actions). Comptes par type de sortie, sans "
            "aucun résultat en R ni en dollars (D66) ; « libre » : tous les stops au BE ou "
            "au-dessus avant la sortie (HR-01) ; « suivi sous MM » : au moins une séance sous "
            "`opening_range_stop` (D80), « stop logiciel posé » : plus bas de l'ouverture "
            "au-dessus du BE ; « 1R / 2R après J3 » : seuil atteint pour la "
            "première fois après J3 (D71) ; marqué D63 : entrée, stop ou objectif sur une barre "
            "corrigée ou exemptée.",
            "",
            *path_lines(paths),
        ]
    lines += [
        "",
        "## Chronométrage",
        "",
        *[f"- {k} : {human_duration(v)}" for k, v in timing.items()],
    ]
    return "\n".join(lines)
