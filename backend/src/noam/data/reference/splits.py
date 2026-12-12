"""Splits: mapping to instruments, check against raw prices, cumulative factors (ADR 0009).

A split of ratio r = split_to / split_from multiplies the share count by r and divides the
price by r from its execution date. Massive splits are keyed by symbol: each one is mapped
to the instrument trading under that symbol on its first session on or after the
execution date (within 7 days).

Status of each split:
- `validated`: previous close / open of the execution session is nearer r than 1 (log
  distance below half of |ln r|);
- `small`: |ln r| < ln 1.25 (stock dividends): cannot be told from a price move, applied;
- `rejected`: the raw prices contradict it (not applied, listed in the report);
- `unmapped`: no session of the symbol near the date, or a date outside the base.

The adjustment factor of a session is F(s) = product of 1 / r over the applied splits
executed after s, so that F = 1 on the last session: adjusted price = raw price x F(s),
adjusted volume = raw volume / F(s). Indicators at a date t use prices x F(s) / F(t),
which only involves splits known at t (EXE-006, "splits connus à la date").
"""

from __future__ import annotations

import math
from datetime import date, timedelta

import polars as pl

SMALL_LOG_RATIO = math.log(1.25)
MAPPING_WINDOW = timedelta(days=7)
APPLIED = ("validated", "small")

RAW_SPLIT_SCHEMA = {
    "ticker": pl.String,
    "execution_date": pl.Date,
    "split_from": pl.Float64,
    "split_to": pl.Float64,
    "adjustment_type": pl.String,
}


def raw_splits(rows: list[dict[str, object]]) -> pl.DataFrame:
    """Massive split rows, exact duplicates removed."""
    frame = pl.DataFrame(
        [{k: r.get(k) for k in RAW_SPLIT_SCHEMA} for r in rows],
        schema={**RAW_SPLIT_SCHEMA, "execution_date": pl.String},
    ).with_columns(pl.col("execution_date").str.to_date())
    return frame.unique(["ticker", "execution_date", "split_from", "split_to"]).sort(
        "execution_date", "ticker"
    )


def map_and_check(splits: pl.DataFrame, trades: pl.DataFrame) -> pl.DataFrame:
    """Map each split to an instrument and check it against raw prices.

    trades: attributed daily rows (session, ticker, instrument_id, open, close).
    """
    first, last = trades["session"].min(), trades["session"].max()
    ratio = (pl.col("split_to") / pl.col("split_from")).alias("ratio")
    tickers = splits["ticker"].unique().to_list()
    own = trades.filter(pl.col("ticker").is_in(tickers)).sort("instrument_id", "session")
    own = own.with_columns(prev_close=pl.col("close").shift(1).over("instrument_id"))
    mapped = (
        splits.with_columns(ratio)
        .sort("execution_date")
        .join_asof(
            own.select("session", "ticker", "instrument_id", "open", "prev_close").sort("session"),
            left_on="execution_date",
            right_on="session",
            by="ticker",
            strategy="forward",
            check_sortedness=False,  # sorted just above
            tolerance=MAPPING_WINDOW,
        )
    )
    log_r = pl.col("ratio").log().abs()
    log_q = (pl.col("prev_close") / pl.col("open")).log()
    status = (
        pl.when(
            pl.col("instrument_id").is_null()
            | (pl.col("execution_date") <= first)
            | (pl.col("execution_date") > last)
        )
        .then(pl.lit("unmapped"))
        .when(log_r < SMALL_LOG_RATIO)
        .then(pl.lit("small"))
        .when(pl.col("prev_close").is_null())
        .then(pl.lit("unmapped"))
        .when((log_q - pl.col("ratio").log()).abs() < 0.5 * log_r)
        .then(pl.lit("validated"))
        .otherwise(pl.lit("rejected"))
    )
    return mapped.with_columns(
        price_ratio=pl.col("prev_close") / pl.col("open"), status=status
    ).with_columns(applied=pl.col("status").is_in(APPLIED))


def factor_steps(checked: pl.DataFrame) -> pl.DataFrame:
    """(instrument_id, start, factor): F for sessions from `start` to the next step.

    The first step of an instrument starts at date.min and carries the product over all
    its applied splits; the step starting at a split session carries the product of the
    later ones.
    """
    applied = (
        checked.filter(pl.col("applied"))
        .group_by("instrument_id", "session")
        .agg(pl.col("ratio").product())
        .sort("instrument_id", "session")
    )
    rows: list[tuple[str, date, float]] = []
    for (instrument,), group in applied.group_by("instrument_id", maintain_order=True):
        sessions = group["session"].to_list()
        ratios = group["ratio"].to_list()
        later = 1.0
        steps: list[tuple[date, float]] = []
        for session, r in zip(reversed(sessions), reversed(ratios), strict=True):
            steps.append((session, later))
            later /= r
        steps.append((date.min, later))
        rows.extend((str(instrument), start, f) for start, f in steps)
    return pl.DataFrame(
        rows,
        schema={"instrument_id": pl.String, "start": pl.Date, "factor": pl.Float64},
        orient="row",
    ).sort("instrument_id", "start")


def with_factors(daily: pl.DataFrame, steps: pl.DataFrame) -> pl.DataFrame:
    """Add `adj_factor` F(s) (1.0 for instruments without applied split)."""
    return (
        daily.sort("instrument_id", "session")
        .join_asof(
            steps,
            left_on="session",
            right_on="start",
            by="instrument_id",
            strategy="backward",
            check_sortedness=False,  # both sorted by (instrument_id, date)
        )
        .with_columns(adj_factor=pl.col("factor").fill_null(1.0))
        .drop("start", "factor")
    )
