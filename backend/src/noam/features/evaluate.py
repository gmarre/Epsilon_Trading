"""Evaluate compiled expressions on a daily frame.

The frame holds one row per (instrument, session) with the columns of `base/daily_adj`
(split-adjusted prices and volumes, factor F) and the MAR-001 membership of the session
(`in_universe`). Reference series (SPY, QQQ, IWM) are separate frames of one instrument.

Order of work: reference columns are computed on their own series then joined by session;
percentile arguments are materialised and ranked per session over the universe; the final
expressions run within each instrument.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.features import library as lib
from noam.features.expr.compiler import Program, RankStage

BASE_COLUMNS = (
    lib.SESSION,
    lib.GROUP,
    lib.OPEN,
    lib.HIGH,
    lib.LOW,
    lib.CLOSE,
    lib.VOLUME,
    lib.VOLUME_RTH,
    lib.FACTOR,
)


def prepare(frame: pl.DataFrame, calendar: TradingCalendar) -> pl.DataFrame:
    """Sort by instrument and session, add `next_open` (official open of the next XNYS
    session when the instrument trades it, for the `open` space) and `in_universe` (false
    when absent)."""
    missing = [c for c in BASE_COLUMNS if c not in frame.columns]
    if missing:
        raise ValueError(f"daily frame without columns {missing}")
    out = frame.sort(lib.GROUP, lib.SESSION)
    if lib.IN_UNIVERSE not in out.columns:
        out = out.with_columns(pl.lit(False).alias(lib.IN_UNIVERSE))
    sessions = out.get_column(lib.SESSION).unique().sort().to_list()
    following = pl.DataFrame(
        {
            lib.SESSION: sessions,
            "__next": [_next(calendar, s) for s in sessions],
        },
        schema={lib.SESSION: pl.Date, "__next": pl.Date},
    )
    nxt_session = pl.col(lib.SESSION).shift(-1).over(lib.GROUP)
    nxt_open = pl.col(lib.OPEN).shift(-1).over(lib.GROUP)
    return (
        out.join(following, on=lib.SESSION, how="left")
        .with_columns(pl.when(nxt_session == pl.col("__next")).then(nxt_open).alias(lib.NEXT_OPEN))
        .drop("__next")
    )


def _next(calendar: TradingCalendar, day: date) -> date | None:
    try:
        return calendar.next_session(day)
    except LookupError:
        return None


def percentile(arg: pl.Expr) -> pl.Expr:
    """100 x (mean ascending rank - 1) / (N - 1) over the valid values of the universe of the
    session; null outside the universe, for a missing value, or when N < 2 (SPEC section 2)."""
    valid = pl.when(pl.col(lib.IN_UNIVERSE) & arg.is_not_null() & arg.is_finite()).then(arg)
    rank = valid.rank("average").over(lib.SESSION)
    n = valid.count().over(lib.SESSION)
    return pl.when(n >= 2).then(100.0 * (rank - 1.0) / (n - 1.0))


def evaluate(
    frame: pl.DataFrame,
    programs: Mapping[str, Program],
    references: Mapping[str, pl.DataFrame] | None = None,
    *,
    keep: Sequence[str] = (),
) -> pl.DataFrame:
    """Add one column per program (named by the mapping key) to a prepared frame.

    `references` maps a symbol (SPY…) to its daily frame (same columns, one instrument).
    A percentile column already present in the frame (computed over the whole universe by
    the feature store) is used as is. Intermediate columns are dropped unless listed in
    `keep`.
    """
    out = frame
    # an optional input absent from the frame is unknown (MKT_CAP without shares, D69)
    wanted = set[str]().union(*(p.inputs for p in programs.values()))
    out = out.with_columns(
        pl.lit(None, dtype=pl.Float64).alias(c) for c in sorted(wanted) if c not in out.columns
    )
    ref_columns: dict[str, dict[str, pl.Expr]] = {}
    ranks: list[RankStage] = []
    for program in programs.values():
        if program.space == "intraday":
            raise ValueError("intraday programs run in the entry runtime, not on daily frames")
        for column, (symbol, expr) in program.references.items():
            ref_columns.setdefault(symbol, {})[column] = expr
        for stage in program.ranks:
            if all(s.pct_column != stage.pct_column for s in ranks):
                ranks.append(stage)
    temporary: list[str] = []
    for symbol, columns in ref_columns.items():
        if references is None or symbol not in references:
            raise ValueError(f"reference series {symbol} not provided")
        series = references[symbol].sort(lib.SESSION)
        joined = series.select(
            pl.col(lib.SESSION), *[expr.alias(name) for name, expr in columns.items()]
        )
        out = out.join(joined, on=lib.SESSION, how="left")
        temporary += list(columns)
    for stage in ranks:
        if stage.pct_column in out.columns:  # percentile computed beforehand (feature store)
            continue
        out = out.with_columns(stage.arg.over(lib.GROUP).alias(stage.arg_column))
        out = out.with_columns(percentile(pl.col(stage.arg_column)).alias(stage.pct_column))
        temporary += [stage.arg_column, stage.pct_column]
    out = out.with_columns(
        [program.expr.over(lib.GROUP).alias(name) for name, program in programs.items()]
    )
    drop = [c for c in dict.fromkeys(temporary) if c not in keep and c not in programs]
    return out.drop(drop)
