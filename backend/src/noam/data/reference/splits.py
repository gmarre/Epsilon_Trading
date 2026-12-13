"""Splits: mapping to instruments, check against raw prices, cumulative factors (ADR 0009).

A split of ratio r = split_to / split_from multiplies the share count by r and divides the
price by r from its execution date. Massive splits are keyed by symbol: each one is mapped
to the instrument trading under that symbol on its first session on or after the
execution date (within 7 days).

Status of each split:
- `validated`: previous close / open of the execution session is nearer r than 1 (log
  distance below half of |ln r|). Massive dates are sometimes off (record or announcement
  date): when the execution session does not match, the jump is looked for within 2
  sessions (same test, best match), then within 15 sessions with a strict test (log
  distance below 0.2 |ln r|, a single matching session: HEI 5:4 of 2018 is dated
  2018-01-02 and executed 2018-01-18). `offset` is the shift in sessions and `session`
  the session where the split is applied;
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
import polars.selectors as cs

SMALL_LOG_RATIO = math.log(1.25)
MAPPING_WINDOW = timedelta(days=7)
NEAR_SESSIONS = 2
FAR_SESSIONS = 15
FAR_TOLERANCE = 0.2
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
    instruments = trades.filter(pl.col("ticker").is_in(tickers))["instrument_id"].unique()
    own = (
        trades.filter(pl.col("instrument_id").is_in(instruments.to_list()))
        .sort("instrument_id", "session")
        .with_columns(
            prev_close=pl.col("close").shift(1).over("instrument_id"),
            k=pl.int_range(pl.len()).over("instrument_id"),
        )
    )
    mapped = (
        splits.with_columns(ratio)
        .sort("execution_date")
        .join_asof(
            own.select("session", "ticker", "instrument_id", "open", "prev_close", "k").sort(
                "session"
            ),
            left_on="execution_date",
            right_on="session",
            by="ticker",
            strategy="forward",
            check_sortedness=False,  # sorted just above
            tolerance=MAPPING_WINDOW,
        )
        .with_row_index("_split")
    )
    log_r = pl.col("ratio").log().abs()
    fits = ((pl.col("prev_close") / pl.col("open")).log() - pl.col("ratio").log()).abs()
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
        .when(fits < 0.5 * log_r)
        .then(pl.lit("validated"))
        .otherwise(pl.lit("rejected"))
    )
    checked = mapped.with_columns(
        status=status, offset=pl.when(pl.col("k").is_not_null()).then(pl.lit(0, pl.Int32))
    )
    shifted = _shifted(checked.filter(pl.col("status") == "rejected"), own)
    if shifted.height:
        checked = (
            checked.join(shifted, on="_split", how="left")
            .with_columns(
                *[
                    pl.coalesce(f"_new_{c}", c).alias(c)
                    for c in ("session", "open", "prev_close", "offset")
                ],
                status=pl.when(pl.col("_new_offset").is_not_null())
                .then(pl.lit("validated"))
                .otherwise(pl.col("status")),
            )
            .drop(cs.starts_with("_new_"))
        )
    return (
        checked.drop("_split", "k")
        .with_columns(price_ratio=pl.col("prev_close") / pl.col("open"))
        .with_columns(applied=pl.col("status").is_in(APPLIED))
    )


def _shifted(rejected: pl.DataFrame, own: pl.DataFrame) -> pl.DataFrame:
    """Rejected splits whose price jump is a few sessions away from the Massive date."""
    if rejected.is_empty():
        return pl.DataFrame()
    log_r = pl.col("ratio").log().abs()
    near = (
        rejected.select("_split", "instrument_id", "k", "ratio")
        .join(
            own.select(
                "instrument_id",
                pl.col("k").alias("_k"),
                pl.col("session").alias("_new_session"),
                pl.col("open").alias("_new_open"),
                pl.col("prev_close").alias("_new_prev_close"),
            ),
            on="instrument_id",
        )
        .with_columns(_new_offset=(pl.col("_k") - pl.col("k")).cast(pl.Int32))
        .filter((pl.col("_new_offset") != 0) & (pl.col("_new_offset").abs() <= FAR_SESSIONS))
        .with_columns(
            _err=(
                (pl.col("_new_prev_close") / pl.col("_new_open")).log() - pl.col("ratio").log()
            ).abs()
        )
    )
    columns = ["_split", "_new_session", "_new_open", "_new_prev_close", "_new_offset"]
    close = (
        near.filter((pl.col("_new_offset").abs() <= NEAR_SESSIONS) & (pl.col("_err") < 0.5 * log_r))
        .sort("_split", "_err")
        .unique("_split", keep="first")
        .select(columns)
    )
    far = (
        near.filter(
            ~pl.col("_split").is_in(close["_split"].to_list())
            & (pl.col("_err") < FAR_TOLERANCE * log_r)
        )
        .filter(pl.len().over("_split") == 1)
        .select(columns)
    )
    return pl.concat([close, far])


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


RATIO_TOLERANCE = 1e-6


def adjustment_faults(adj: pl.DataFrame, checked: pl.DataFrame) -> pl.DataFrame:
    """Permanent check: the adjusted / raw price ratio of an instrument changes only at the
    session of an applied split, and equals F(s) everywhere.

    adj: daily_adj rows (instrument_id, session, close, close_raw, adj_factor).
    checked: the split table (`map_and_check`). One row per fault: (instrument_id, session,
    kind, ratio, prev_ratio) with kind `change_without_split`, `split_without_change` or
    `ratio_not_factor`.
    """
    applied = (
        checked.filter(pl.col("applied") & pl.col("instrument_id").is_not_null())
        .select("instrument_id", "session")
        .unique()
    )
    rows = (
        adj.select(
            "instrument_id", "session", "adj_factor", ratio=pl.col("close") / pl.col("close_raw")
        )
        .sort("instrument_id", "session")
        .with_columns(prev_ratio=pl.col("ratio").shift(1).over("instrument_id"))
    )
    moved = (pl.col("ratio") / pl.col("prev_ratio") - 1).abs() > RATIO_TOLERANCE
    changes = rows.filter(pl.col("prev_ratio").is_not_null() & moved)
    without_split = changes.join(applied, on=["instrument_id", "session"], how="anti").with_columns(
        kind=pl.lit("change_without_split")
    )
    # a split on an instrument's first session in the base cannot show as a change
    later = rows.filter(pl.col("prev_ratio").is_not_null())
    without_change = (
        applied.join(later, on=["instrument_id", "session"], how="inner")
        .join(
            changes.select("instrument_id", "session"), on=["instrument_id", "session"], how="anti"
        )
        .with_columns(kind=pl.lit("split_without_change"))
    )
    not_factor = rows.filter(
        (pl.col("ratio") / pl.col("adj_factor") - 1).abs() > RATIO_TOLERANCE
    ).with_columns(kind=pl.lit("ratio_not_factor"))
    columns = ["instrument_id", "session", "kind", "ratio", "prev_ratio"]
    return pl.concat([f.select(columns) for f in (without_split, without_change, not_factor)]).sort(
        "instrument_id", "session"
    )
