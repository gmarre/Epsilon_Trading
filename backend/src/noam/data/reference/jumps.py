"""Split-like jumps not explained by a validated split (permanent check of build-reference).

A session is a split-like jump when the raw close over the previous raw close of the
instrument is within PRICE_TOLERANCE of a split ratio k (2, 3, 4, 5, 10 or their inverses)
and the raw volume moves in the inverse ratio (volume ratio strictly within a factor
VOLUME_FACTOR of 1/k), with no validated split of the instrument within SPLIT_SESSIONS sessions.

- Rises (k > 1) look like a reverse split missing from the split table: the instrument is
  excluded from the universe, hence from the funnel, on the jump session and the
  `exclusion_sessions` sessions that follow (default 252). The jump is treated as the
  corporate action it most likely is: announced beforehand, only missing from our data.
- Falls (k < 1) are often real drops (failed trial, bank failure) or spin-offs: reported
  only.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

import polars as pl

SPLIT_LIKE_RATIOS = (2.0, 3.0, 4.0, 5.0, 10.0)
PRICE_TOLERANCE = 0.02
VOLUME_FACTOR = 2.0
SPLIT_SESSIONS = 2
EXCLUSION_SESSIONS = 252

JUMP_COLUMNS = {
    "instrument_id": pl.String,
    "ticker": pl.String,
    "session": pl.Date,
    "prev_session": pl.Date,
    "prev_close": pl.Float64,
    "close": pl.Float64,
    "price_ratio": pl.Float64,
    "volume_ratio": pl.Float64,
    "k": pl.Float64,
    "direction": pl.String,  # up | down
}


def session_index(sessions: Sequence[date]) -> pl.DataFrame:
    return pl.DataFrame(
        {"session": list(sessions), "k_session": list(range(len(sessions)))},
        schema={"session": pl.Date, "k_session": pl.Int32},
    )


def _ratio_match() -> pl.Expr:
    ratios = [*SPLIT_LIKE_RATIOS, *(1 / k for k in SPLIT_LIKE_RATIOS)]
    match = pl.lit(None, dtype=pl.Float64)
    for k in ratios:
        match = (
            pl.when((pl.col("price_ratio") / k - 1).abs() <= PRICE_TOLERANCE)
            .then(pl.lit(k))
            .otherwise(match)
        )
    return match


def detect(daily: pl.DataFrame, carry: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Split-like jumps of one year of raw daily rows (session, instrument_id, ticker, close,
    volume), `carry` being the last row of each instrument before the year.

    Returns the jumps (JUMP_COLUMNS, validated splits not yet filtered) and the new carry.
    """
    rows = daily.select("session", "instrument_id", "ticker", "close", "volume")
    both = pl.concat([carry, rows]) if carry.height else rows
    if not rows.height:
        return pl.DataFrame(schema=JUMP_COLUMNS), carry
    first = rows["session"].min()
    jumps = (
        both.sort("instrument_id", "session")
        .with_columns(
            prev_session=pl.col("session").shift(1).over("instrument_id"),
            prev_close=pl.col("close").shift(1).over("instrument_id"),
            price_ratio=pl.col("close") / pl.col("close").shift(1).over("instrument_id"),
            volume_ratio=pl.col("volume") / pl.col("volume").shift(1).over("instrument_id"),
        )
        .filter(pl.col("session") >= first)
        .with_columns(k=_ratio_match())
        .filter(
            pl.col("k").is_not_null()
            & (pl.col("volume_ratio") > 0)
            & ((pl.col("volume_ratio").log() + pl.col("k").log()).abs() < math.log(VOLUME_FACTOR))
        )
        .with_columns(
            direction=pl.when(pl.col("k") > 1).then(pl.lit("up")).otherwise(pl.lit("down"))
        )
        .select(list(JUMP_COLUMNS))
        .cast(JUMP_COLUMNS)  # type: ignore[arg-type]
    )
    new_carry = both.sort("session").group_by("instrument_id").last().select(rows.columns)
    return jumps, new_carry


def unexplained(jumps: pl.DataFrame, splits: pl.DataFrame, index: pl.DataFrame) -> pl.DataFrame:
    """Drop the jumps with a validated split of the instrument within SPLIT_SESSIONS sessions."""
    validated = (
        splits.filter((pl.col("status") == "validated") & pl.col("session").is_not_null())
        .select("instrument_id", "session")
        .join(index, on="session")
        .select("instrument_id", pl.col("k_session").alias("k_split"))
    )
    indexed = jumps.join(index, on="session", how="left")
    near = (
        indexed.join(validated, on="instrument_id")
        .filter((pl.col("k_session") - pl.col("k_split")).abs() <= SPLIT_SESSIONS)
        .select("instrument_id", "session")
        .unique()
    )
    return jumps.join(near, on=["instrument_id", "session"], how="anti")


def excluded_sessions(
    jumps: pl.DataFrame, index: pl.DataFrame, exclusion_sessions: int
) -> pl.DataFrame:
    """(instrument_id, session) pairs excluded by the rises: jump session and the
    `exclusion_sessions` sessions that follow."""
    rises = jumps.filter(pl.col("direction") == "up").join(index, on="session")
    if not rises.height:
        return pl.DataFrame(schema={"instrument_id": pl.String, "session": pl.Date})
    return (
        rises.select(
            "instrument_id",
            pl.int_ranges(
                pl.col("k_session"), pl.col("k_session") + exclusion_sessions + 1, dtype=pl.Int32
            ).alias("k_session"),
        )
        .explode("k_session")
        .join(index, on="k_session")
        .select("instrument_id", "session")
        .unique()
    )
