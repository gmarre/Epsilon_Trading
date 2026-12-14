"""Causal intraday state of a session, bar by bar (pass B, P1-09).

Input: the minute bars of one session (several tickers), as read by
`noam.data.base.quality.read_clean_minute` (corrections applied, column `corrected`). A bar
`m` starts `m` minutes after the official open and covers [m, m + 1). The closing-auction bar
(`is_close_bar`) is not a regular minute: it is dropped.

For a signal inside bar `m`, the state columns hold what is known at that instant (D68,
validated conventions):

- `cum_volume`, `vwap`: bars strictly before `m` (typical price (H + L + C) / 3);
- `lod`, `hod`: lows and highs of the bars before `m` and the Open of `m`;
- `prev_close`: close of the previous bar (`official_open` for the first bar of the day);
- `next_open`, `next_volume`: the bar of minute `m + 1` if it exists (fill proxy, EXE-003).

`flagged` marks a bar corrected by the bad-tick filter or exempt from it (09:30 bar,
reopening after a halt; D63); `lod_flagged` / `hod_flagged` say that the low (high) of the
day at `m` comes from such a bar and from no other one. The opening range of `or_minutes`
minutes (`opening_range`) is known from minute `or_minutes` on.
"""

from __future__ import annotations

from datetime import datetime

import polars as pl

T = "ticker"
STATE_COLUMNS = (
    "ticker",
    "minute",
    "ts",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "flagged",
    "cum_volume",
    "vwap",
    "lod",
    "hod",
    "lod_flagged",
    "hod_flagged",
    "prev_close",
    "next_open",
    "next_volume",
)


def _cum_before(expr: pl.Expr, op: str) -> pl.Expr:
    """Running sum / min / max of the bars strictly before each bar, per ticker."""
    running = {"sum": expr.cum_sum(), "min": expr.cum_min(), "max": expr.cum_max()}[op]
    return running.shift(1).over(T)


def session_state(
    minute: pl.DataFrame,
    session_open: datetime,
    official_open: pl.DataFrame | None = None,
    *,
    exempt_open_bar: bool = True,
    exempt_after_gap_minutes: int = 5,
) -> pl.DataFrame:
    """One row per regular bar with the causal state columns (see the module docstring).

    `official_open`: ticker, official_open (the session open of the daily base, at the scale
    of the session); it is the reference close of the first bar.
    """
    bars = minute
    if "is_close_bar" in bars.columns:
        bars = bars.filter(~pl.col("is_close_bar"))
    if "corrected" not in bars.columns:
        bars = bars.with_columns(pl.lit(False).alias("corrected"))
    bars = (
        bars.with_columns(
            pl.col(T).cast(pl.String),
            ((pl.col("ts") - session_open).dt.total_minutes()).cast(pl.Int32).alias("minute"),
        )
        .filter(pl.col("minute") >= 0)
        .sort(T, "minute")
    )
    gap = pl.coalesce(pl.col("minute") - pl.col("minute").shift(1).over(T), pl.col("minute") + 1)
    exempt = gap >= exempt_after_gap_minutes
    if exempt_open_bar:
        exempt = exempt | (pl.col("minute") == 0)
    inf = float("inf")
    bars = bars.with_columns(
        (pl.col("corrected").fill_null(False) | exempt).alias("flagged"),
        ((pl.col("high") + pl.col("low") + pl.col("close")) / 3 * pl.col("volume")).alias("_pv"),
    )
    low_ok = pl.when(pl.col("flagged")).then(inf).otherwise(pl.col("low"))
    low_bad = pl.when(pl.col("flagged")).then(pl.col("low")).otherwise(inf)
    high_ok = pl.when(pl.col("flagged")).then(-inf).otherwise(pl.col("high"))
    high_bad = pl.when(pl.col("flagged")).then(pl.col("high")).otherwise(-inf)
    bars = bars.with_columns(
        _cum_before(pl.col("volume").cast(pl.Float64), "sum").fill_null(0.0).alias("cum_volume"),
        _cum_before(pl.col("_pv"), "sum").fill_null(0.0).alias("_cum_pv"),
        # unflagged extremes include the Open of the bar (a body, never corrected)
        pl.min_horizontal(_cum_before(low_ok, "min"), pl.col("open")).alias("_low_ok"),
        _cum_before(low_bad, "min").fill_null(inf).alias("_low_bad"),
        pl.max_horizontal(_cum_before(high_ok, "max"), pl.col("open")).alias("_high_ok"),
        _cum_before(high_bad, "max").fill_null(-inf).alias("_high_bad"),
        pl.col("close").shift(1).over(T).alias("prev_close"),
        pl.col("open").shift(-1).over(T).alias("_next_open"),
        pl.col("volume").shift(-1).over(T).alias("_next_volume"),
        pl.col("minute").shift(-1).over(T).alias("_next_minute"),
    )
    if official_open is not None:
        bars = bars.join(official_open.select(T, "official_open"), on=T, how="left")
        bars = bars.with_columns(pl.coalesce("prev_close", "official_open").alias("prev_close"))
    next_ok = pl.col("_next_minute") == pl.col("minute") + 1
    bars = bars.with_columns(
        pl.when(pl.col("cum_volume") > 0)
        .then(pl.col("_cum_pv") / pl.col("cum_volume"))
        .otherwise(None)
        .alias("vwap"),
        pl.min_horizontal("_low_ok", "_low_bad").alias("lod"),
        pl.max_horizontal("_high_ok", "_high_bad").alias("hod"),
        (pl.col("_low_bad") < pl.col("_low_ok")).alias("lod_flagged"),
        (pl.col("_high_bad") > pl.col("_high_ok")).alias("hod_flagged"),
        pl.when(next_ok).then(pl.col("_next_open")).alias("next_open"),
        pl.when(next_ok).then(pl.col("_next_volume")).alias("next_volume"),
    )
    return bars.select(STATE_COLUMNS)


def opening_range(state: pl.DataFrame, or_minutes: int) -> pl.DataFrame:
    """ticker, or_high, or_low and their flags over the bars of minutes [0, or_minutes).

    A ticker without any bar in the range is absent (opening range unknown)."""
    inside = state.filter(pl.col("minute") < or_minutes)
    ok_high = pl.col("high").filter(~pl.col("flagged")).max()
    ok_low = pl.col("low").filter(~pl.col("flagged")).min()
    return (
        inside.group_by(T)
        .agg(
            pl.col("high").max().alias("or_high"),
            pl.col("low").min().alias("or_low"),
            ok_high.alias("_ok_high"),
            ok_low.alias("_ok_low"),
        )
        .with_columns(
            (pl.col("_ok_high").is_null() | (pl.col("or_high") > pl.col("_ok_high"))).alias(
                "or_high_flagged"
            ),
            (pl.col("_ok_low").is_null() | (pl.col("or_low") < pl.col("_ok_low"))).alias(
                "or_low_flagged"
            ),
        )
        .drop("_ok_high", "_ok_low")
        .sort(T)
    )


def five_minute_bars(state: pl.DataFrame) -> pl.DataFrame:
    """5-minute bars (09:30, 09:35, ...) of the regular minute bars, per ticker."""
    return (
        state.with_columns((pl.col("minute") // 5 * 5).alias("bucket"))
        .group_by(T, "bucket")
        .agg(
            pl.col("open").first(),
            pl.col("high").max(),
            pl.col("low").min(),
            pl.col("close").last(),
            pl.col("volume").sum(),
            pl.col("flagged").any(),
        )
        .rename({"bucket": "minute"})
        .sort(T, "minute")
    )
