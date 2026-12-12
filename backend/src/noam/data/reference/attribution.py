"""Attribute each (session, symbol) of daily_raw to an instrument and its listing attributes.

For a session s, the governing snapshot rows of a symbol are the last snapshot taken on or
before s (`p`) and the first one on or after s (`n`):

- only `p` or `p` and `n` of the same instrument: `p` (known at s);
- only `n` (listing of the current month): `n`. Type, venue and identifiers are static
  facts of a listing, known when it starts trading: using the next snapshot does not leak
  prices or events from the future;
- `p` and `n` of two instruments (symbol reused within the month): `n` from the switch date
  (ticker-change event of `n`, else its list date), `p` before it; without a known switch
  date, `p` for the whole month (the count is reported);
- neither: the symbol is never in a snapshot near s (test symbols, when-issued, units of a
  day): not attributed, so never in the universe.
"""

from __future__ import annotations

from datetime import date

import polars as pl

ATTRIBUTES = (
    "instrument_id",
    "name",
    "type",
    "exchange",
    "cik",
    "composite_figi",
    "share_class_figi",
    "snap_date",
)
BOUNDARY_SCHEMA = {"ticker": pl.String, "n_date": pl.Date, "switch": pl.Date}


def snapshot_windows(sessions: pl.Series, snap_dates: list[date]) -> pl.DataFrame:
    """For each session: p_date (last snapshot <= session) and n_date (first >= session)."""
    snaps = pl.DataFrame({"snap": sorted(snap_dates)}, schema={"snap": pl.Date})
    frame = pl.DataFrame({"session": sessions.unique().sort()})
    backward = frame.join_asof(snaps, left_on="session", right_on="snap", strategy="backward")
    forward = frame.join_asof(snaps, left_on="session", right_on="snap", strategy="forward")
    return backward.rename({"snap": "p_date"}).with_columns(n_date=forward["snap"])


def switch_boundaries(
    snapshots: pl.DataFrame, events: pl.DataFrame, list_dates: pl.DataFrame
) -> pl.DataFrame:
    """Switch dates for symbols that change instrument between two consecutive snapshots.

    events: (composite_figi, ticker, date) of ticker-change events.
    list_dates: (ticker, share_class_figi, cik, list_date) from ticker details.
    """
    dates = snapshots.select(pl.col("snap_date").unique().sort()).to_series()
    previous = pl.DataFrame({"snap_date": dates.slice(1), "p_date": dates.slice(0, len(dates) - 1)})
    rows = snapshots.select(
        "snap_date", "ticker", "instrument_id", "composite_figi", "share_class_figi", "cik"
    )
    pairs = (
        rows.join(previous, on="snap_date")
        .join(
            rows.select("snap_date", "ticker", pl.col("instrument_id").alias("p_instrument")),
            left_on=["p_date", "ticker"],
            right_on=["snap_date", "ticker"],
        )
        .filter(pl.col("instrument_id") != pl.col("p_instrument"))
        .rename({"snap_date": "n_date"})
    )
    by_event = (
        pairs.join(events, on=["composite_figi", "ticker"])
        .filter((pl.col("date") > pl.col("p_date")) & (pl.col("date") <= pl.col("n_date")))
        .group_by("ticker", "n_date")
        .agg(pl.col("date").max().alias("event_switch"))
    )
    by_listing = (
        pairs.join(list_dates, on=["ticker", "share_class_figi", "cik"], nulls_equal=True)
        .filter(
            (pl.col("list_date") > pl.col("p_date")) & (pl.col("list_date") <= pl.col("n_date"))
        )
        .group_by("ticker", "n_date")
        .agg(pl.col("list_date").max().alias("list_switch"))
    )
    return (
        pairs.select("ticker", "n_date")
        .unique()
        .join(by_event, on=["ticker", "n_date"], how="left")
        .join(by_listing, on=["ticker", "n_date"], how="left")
        .select("ticker", "n_date", pl.coalesce("event_switch", "list_switch").alias("switch"))
        .cast(BOUNDARY_SCHEMA)  # type: ignore[arg-type]
    )


def attribute(
    daily: pl.DataFrame, snapshots: pl.DataFrame, boundaries: pl.DataFrame
) -> pl.DataFrame:
    """daily (session, ticker, ...) + the instrument attributes in force at the session."""
    windows = snapshot_windows(daily["session"], snapshots["snap_date"].unique().to_list())
    snap = snapshots.select("ticker", *ATTRIBUTES)

    def side(prefix: str) -> pl.DataFrame:
        return snap.rename({c: f"{prefix}{c}" for c in ATTRIBUTES})

    joined = (
        daily.join(windows, on="session", how="left")
        .join(
            side("p_"), left_on=["p_date", "ticker"], right_on=["p_snap_date", "ticker"], how="left"
        )
        .with_columns(
            p_snap_date=pl.when(pl.col("p_instrument_id").is_not_null()).then(pl.col("p_date"))
        )
        .join(
            side("n_"), left_on=["n_date", "ticker"], right_on=["n_snap_date", "ticker"], how="left"
        )
        .with_columns(
            n_snap_date=pl.when(pl.col("n_instrument_id").is_not_null()).then(pl.col("n_date"))
        )
        .join(boundaries, on=["ticker", "n_date"], how="left")
    )
    differ = pl.col("p_instrument_id") != pl.col("n_instrument_id")
    use_n = pl.col("p_instrument_id").is_null() | (
        differ & pl.col("switch").is_not_null() & (pl.col("session") >= pl.col("switch"))
    )
    unresolved = (
        pl.col("p_instrument_id").is_not_null()
        & pl.col("n_instrument_id").is_not_null()
        & differ
        & pl.col("switch").is_null()
    )
    return joined.select(
        *daily.columns,
        *[
            pl.when(use_n).then(pl.col(f"n_{c}")).otherwise(pl.col(f"p_{c}")).alias(c)
            for c in ATTRIBUTES
        ],
        unresolved.fill_null(False).alias("switch_unknown"),
    )
