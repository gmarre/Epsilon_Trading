"""Pass B, part 1: entry signals of the candidates of a session (P1-09, D68).

For one session D, from the candidates of pass A (levels and daily values frozen at D-1,
already brought to the scale of D) and the causal state of the minute bars
(`noam.features.intraday`):

1. threshold of each trigger per candidate (`strategy.blocks.triggers`);
2. signals: bars that reach the threshold while armed, inside the entry window; one signal
   per bar and symbol, the first trigger of the list wins;
3. at each signal, the estimated entry is T (`price`), the initial stop is estimated with the
   state known at the signal, and the entry filters are evaluated in the intraday space:
   each one TRUE, FALSE or UNKNOWN (null), all TRUE to accept;
4. order of an accepted signal (EXE-003, `strategy.blocks.orders`): filled at the Open of
   minute m + 1 if within the limit; otherwise logged as not filled.

Every signal is kept, accepted or not: a signal refused or not filled disarms the trigger
like any other (D68), and pass C applies the portfolio rules (one trade per symbol at a
time, a new entry after an exit, hard rules).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

from noam.engine.funnel import ADR_D1, ATR_D1, RVOL_BASE, FunnelPlan
from noam.features.expr.compiler import Program, compile_expression
from noam.features.intraday import opening_range
from noam.strategy import schema as s
from noam.strategy.blocks import orders
from noam.strategy.blocks import triggers as tg
from noam.strategy.registry import REGISTRY, Registry

Direction = Literal["long", "short"]

# outcome of a signal
REFUSED = "refused"  # an entry filter is FALSE or UNKNOWN
NO_ORDER = "no_order"  # stop on the wrong side of the threshold, negative band
NOT_FILLED = "not_filled"  # next Open beyond the limit, or no bar in the next minute
FILLED = "filled"

SIGNAL_COLUMNS = (
    "ticker",
    "minute",
    "ts",
    "trigger",
    "trigger_type",
    "threshold",
    "stop",
    "distance",
    "high",
    "close",
    "vwap",
    "cum_volume",
    "rvol_day",
    "lod",
    "hod",
    "or_high",
    "or_low",
    "accepted",
    "failed",
    "outcome",
    "limit",
    "next_open",
    "next_volume",
    "fill_price",
    "flag_threshold",
    "flag_signal_bar",
    "flag_stop",
    "flagged",
)


class EntryError(ValueError):
    """The entry section cannot run in pass B yet."""


@dataclass(frozen=True)
class EntryPlan:
    direction: Direction
    triggers: tuple[tg.TriggerSpec, ...]
    filters: tuple[tuple[str, Program], ...]  # (filter id, intraday boolean program)
    # (filter id, ((note id, intraday boolean program), ...)): reason of a FALSE filter (D69)
    notes: tuple[tuple[str, tuple[tuple[str, Program], ...]], ...]
    first_minute: int
    last_minute_before_close: int
    stop: s.InitialStop
    stop_program: Program | None  # expression stop
    market: bool  # market order: no limit
    band: str | None
    levels: tuple[str, ...]  # level names, columns of the candidates

    @property
    def filter_ids(self) -> list[str]:
        return [fid for fid, _ in self.filters]

    @property
    def note_columns(self) -> list[str]:
        return [f"r:{fid}" for fid, _ in self.notes]


def compile_entry(strategy: s.Strategy, plan: FunnelPlan) -> EntryPlan:
    entry = strategy.entry
    triggers: list[tg.TriggerSpec] = []
    for t in entry.triggers:
        if isinstance(t, s.DailyNextOpen):
            raise EntryError("déclencheur daily_next_open : pas encore pris en charge (P2)")
        triggers.append(t)
    filters = tuple(
        (fid, compile_expression(c.when, "intraday", want="bool"))
        for fid, c in entry.named_filters()
    )
    notes = tuple(
        (fid, tuple((n.id, compile_expression(n.when, "intraday", want="bool")) for n in c.notes))
        for fid, c in entry.named_filters()
        if c.notes
    )
    stop = entry.initial_stop
    stop_program = (
        compile_expression(stop.expression, "intraday")
        if isinstance(stop, s.StopExpression)
        else None
    )
    order = strategy.execution.entry_order
    if order.band is not None:
        orders.check_band(order.band)
    return EntryPlan(
        direction=strategy.meta.direction,
        triggers=tuple(triggers),
        filters=filters,
        notes=notes,
        first_minute=entry.window.first_minute,
        last_minute_before_close=entry.window.last_minute_before_close,
        stop=stop,
        stop_program=stop_program,
        market=order.type == "market",
        band=order.band,
        levels=tuple(plan.levels),
    )


def _float(value: Any) -> float | None:
    return None if value is None else float(value)


def _thresholds(cands: pl.DataFrame, state: pl.DataFrame, entry: EntryPlan) -> pl.DataFrame | None:
    ranges = {
        n: {r["ticker"]: r for r in opening_range(state, n).iter_rows(named=True)}
        for n in {tg.or_minutes(t) for t in entry.triggers} - {None}
        if n is not None
    }
    rows: list[dict[str, Any]] = []
    for cand in cands.iter_rows(named=True):
        ticker = cand["ticker"]
        levels = {name: _float(cand.get(name)) for name in entry.levels}
        for j, trig in enumerate(entry.triggers):
            n = tg.or_minutes(trig)
            orr = ranges[n].get(ticker) if n is not None else None
            or_high = None if orr is None else _float(orr["or_high"])
            or_low = None if orr is None else _float(orr["or_low"])
            th = tg.threshold(
                trig,
                or_high=or_high,
                or_low=or_low,
                levels=levels,
                gap_pct=_float(cand.get("gap_pct")),
            )
            if th is None:
                continue
            or_flag = False
            if th.from_opening_range and orr is not None:
                or_flag = bool(orr["or_high_flagged" if th.side == "above" else "or_low_flagged"])
            rows.append(
                {
                    "ticker": ticker,
                    "trigger": j,
                    "trigger_type": trig.type,
                    "threshold": th.value,
                    "activation": th.activation,
                    "side": th.side,
                    "fresh": th.fresh,
                    "or_high": or_high,
                    "or_low": or_low,
                    "flag_threshold": or_flag,
                }
            )
    if not rows:
        return None
    return pl.DataFrame(
        rows,
        schema={
            "ticker": pl.String,
            "trigger": pl.Int32,
            "trigger_type": pl.String,
            "threshold": pl.Float64,
            "activation": pl.Int32,
            "side": pl.String,
            "fresh": pl.Boolean,
            "or_high": pl.Float64,
            "or_low": pl.Float64,
            "flag_threshold": pl.Boolean,
        },
    )


def _orders(frame: pl.DataFrame, entry: EntryPlan) -> pl.DataFrame:
    limits: list[float | None] = []
    outcomes: list[str] = []
    fills: list[float | None] = []
    for accepted, t, stop, nxt in frame.select(
        "accepted", "threshold", "stop", "next_open"
    ).iter_rows():
        if not accepted:
            limits.append(None)
            outcomes.append(REFUSED)
            fills.append(None)
            continue
        order = (
            orders.Order(float("inf") if entry.direction == "long" else float("-inf"))
            if entry.market
            else orders.entry_order(entry.direction, t, stop, entry.band)
        )
        if order.limit is None:
            limits.append(None)
            outcomes.append(NO_ORDER)
            fills.append(None)
            continue
        filled = orders.fills(entry.direction, order.limit, nxt)
        limits.append(None if entry.market else round(order.limit, 6))
        outcomes.append(FILLED if filled else NOT_FILLED)
        fills.append(nxt if filled else None)
    return frame.with_columns(
        pl.Series("limit", limits, pl.Float64),
        pl.Series("outcome", outcomes, pl.String),
        pl.Series("fill_price", fills, pl.Float64),
    )


def session_signals(
    cands: pl.DataFrame,
    state: pl.DataFrame,
    entry: EntryPlan,
    *,
    session_minutes: int,
) -> pl.DataFrame:
    """Signals of one session.

    `cands`: one row per candidate with `ticker`, `gap_pct` (%, official open of D against
    the close of D-1), one column per level name and the `D1.<NAME>` columns, all at the
    scale of D; other columns are carried to the output. `state`: `session_state` of the
    minute bars of D. Output: one row per signal, the candidate columns, SIGNAL_COLUMNS, one
    status column `f:<filter id>` per entry filter and one column `r:<filter id>` per filter
    with notes: the id of its first note that is TRUE when the filter is FALSE, else null.
    """
    th = _thresholds(cands, state, entry)
    status_cols = [f"f:{fid}" for fid in entry.filter_ids]
    note_cols = entry.note_columns
    if th is None:
        return _empty(cands, status_cols, note_cols)
    end_minute = session_minutes - entry.last_minute_before_close
    bars = state.join(th, on="ticker", how="inner")
    sig = (
        bars.filter(tg.signal_expr(entry.first_minute, end_minute, key=("ticker", "trigger")))
        .sort("ticker", "minute", "trigger")
        .unique(subset=["ticker", "minute"], keep="first", maintain_order=True)
    )
    if sig.height == 0:
        return _empty(cands, status_cols, note_cols)
    sig = sig.join(cands, on="ticker", how="left").with_columns(
        pl.col("threshold").alias("price"),
        pl.col("minute").cast(pl.Float64).alias("minutes_since_open"),
        (100.0 * pl.col("cum_volume") / pl.col(f"D1.{RVOL_BASE}")).alias("rvol_day"),
        pl.col(f"D1.{ATR_D1}").alias("atr_d1"),
        pl.col(f"D1.{ADR_D1}").alias("adr_d1"),
    )
    raw_stop = (
        tg.stop_expr(entry.stop, entry.direction)
        if entry.stop_program is None
        else entry.stop_program.expr
    )
    assert raw_stop is not None
    sig = sig.with_columns(tg.round_stop(raw_stop, entry.direction).alias("stop"))
    sign = 1.0 if entry.direction == "long" else -1.0
    sig = sig.with_columns((sign * (pl.col("threshold") - pl.col("stop"))).alias("distance"))
    sig = sig.with_columns(
        *[prog.expr.alias(f"_f:{fid}") for fid, prog in entry.filters],
    )
    statuses = [
        pl.when(pl.col(f"_f:{fid}").is_null())
        .then(pl.lit("UNKNOWN"))
        .when(pl.col(f"_f:{fid}"))
        .then(pl.lit("TRUE"))
        .otherwise(pl.lit("FALSE"))
        .alias(f"f:{fid}")
        for fid in entry.filter_ids
    ]
    sig = sig.with_columns(statuses)
    for fid, notes in entry.notes:
        reason: Any = pl.lit(None, dtype=pl.String)
        for nid, prog in reversed(notes):
            reason = pl.when(prog.expr.fill_null(False)).then(pl.lit(nid)).otherwise(reason)
        sig = sig.with_columns(
            pl.when(pl.col(f"f:{fid}") == "FALSE").then(reason).alias(f"r:{fid}")
        )
    if status_cols:
        accepted = pl.all_horizontal([pl.col(c) == "TRUE" for c in status_cols])
        failed = pl.concat_list(
            [pl.when(pl.col(c) != "TRUE").then(pl.lit(c[2:])) for c in status_cols]
        ).list.drop_nulls()
    else:
        accepted = pl.lit(True)
        failed = pl.lit([], dtype=pl.List(pl.String))
    stop_flag = {"lod": "lod_flagged", "hod": "hod_flagged"}.get(entry.stop.type)
    sig = sig.with_columns(
        accepted.alias("accepted"),
        failed.alias("failed"),
        pl.col("flagged").alias("flag_signal_bar"),
        (pl.col(stop_flag) if stop_flag else pl.lit(False)).alias("flag_stop"),
    ).with_columns(
        (pl.col("flag_threshold") | pl.col("flag_signal_bar") | pl.col("flag_stop")).alias(
            "flagged"
        )
    )
    sig = _orders(sig, entry)
    carried = [c for c in cands.columns if c not in SIGNAL_COLUMNS]
    return sig.select(*carried, *SIGNAL_COLUMNS, *status_cols, *note_cols)


def _empty(
    cands: pl.DataFrame, status_cols: Sequence[str], note_cols: Sequence[str] = ()
) -> pl.DataFrame:
    carried = [c for c in cands.columns if c not in SIGNAL_COLUMNS]
    schema: dict[str, Any] = {c: cands.schema[c] for c in carried}
    schema |= SIGNAL_SCHEMA
    schema |= dict.fromkeys(status_cols, pl.String)
    schema |= dict.fromkeys(note_cols, pl.String)
    return pl.DataFrame(schema=schema)


SIGNAL_SCHEMA: Mapping[str, Any] = {
    "ticker": pl.String,
    "minute": pl.Int32,
    "ts": pl.Datetime("us", "UTC"),
    "trigger": pl.Int32,
    "trigger_type": pl.String,
    "threshold": pl.Float64,
    "stop": pl.Float64,
    "distance": pl.Float64,
    "high": pl.Float64,
    "close": pl.Float64,
    "vwap": pl.Float64,
    "cum_volume": pl.Float64,
    "rvol_day": pl.Float64,
    "lod": pl.Float64,
    "hod": pl.Float64,
    "or_high": pl.Float64,
    "or_low": pl.Float64,
    "accepted": pl.Boolean,
    "failed": pl.List(pl.String),
    "outcome": pl.String,
    "limit": pl.Float64,
    "next_open": pl.Float64,
    "next_volume": pl.Float64,
    "fill_price": pl.Float64,
    "flag_threshold": pl.Boolean,
    "flag_signal_bar": pl.Boolean,
    "flag_stop": pl.Boolean,
    "flagged": pl.Boolean,
}


def register_blocks(registry: Registry) -> None:
    """Triggers and initial stops run by pass B."""
    for name in tg.INTRADAY_TRIGGERS:
        registry.register("trigger", name, session_signals)
    for name in ("lod", "hod", "atr_multiple", "swing_low", "swing_high", "expression"):
        registry.register("initial_stop", name, tg.stop_expr)


register_blocks(REGISTRY)
