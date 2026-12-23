"""Inputs of the session note and of the portfolio marks, computed in pass B (P1-11).

The SA of SPEC section 14 needs, at the instant of each entry decision, values that do not
depend on the portfolio. Pass B writes them for every minute where an ACTIONNABLE signal is
filled (`session_note.parquet`):

- the SPY gap of the session (official open of D against the close of D-1, base/market);
- the watchlist: the ACTIONNABLE list frozen before the open, without the candidates added
  by a scan run at the open (Gap, `at: open`) or declared `watchlist: false`: its size, the
  members with a price, the share of members up (last price strictly above the close of D-1;
  a member without any trade since the open is not up, D75);
- the Top10: the `top_n` members with the highest current RVOL (cumulated volume since the
  open / AVGV_RTH50 of D-1; ties by instrument_id; unknown RVOL last), and its share up.

The last price known at the signal of minute m is the close of the last bar before m, or the
Open of bar m when the member has no earlier bar (the state of D68). Holdings depends on
the positions held: pass C computes it from the marks (`marks.parquet`) that pass B writes
for every instrument of an open ACTIONNABLE path: at each decision minute (last price and
close of D-1) and at each close (official close), all adjusted (raw x F(D)).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.market.build import market_dir
from noam.strategy import schema as s

NOTE_SCHEMA: dict[str, Any] = {
    "session": pl.Date,
    "minute": pl.Int32,
    "spy_gap_pct": pl.Float64,
    "wl_size": pl.Int32,
    "wl_priced": pl.Int32,
    "wl_up": pl.Float64,  # share of the watchlist up, None when unknown
    "top_size": pl.Int32,
    "top_up": pl.Float64,
}
MARK_SCHEMA: dict[str, Any] = {
    "session": pl.Date,
    "minute": pl.Int32,  # None: the official close of the session
    "instrument_id": pl.String,
    "price": pl.Float64,  # adjusted (raw x F(D)); None without any bar yet
    "prev_close": pl.Float64,  # adjusted close of D-1
}


def open_scan_ids(strategy: s.Strategy) -> set[str]:
    """Ids of the scans whose candidates are not in the watchlist: those run at the open and
    those declared `watchlist: false` (titles found in session, D79)."""
    out = off_watchlist_ids(strategy)
    for stage in strategy.funnel.stages:
        if isinstance(stage, s.UnionStage):
            for branch in stage.branches:
                if (branch.at if branch.at is not None else stage.at) == "open":
                    out.add(branch.id)
    return out


def off_watchlist_ids(strategy: s.Strategy) -> set[str]:
    """Ids of the scans declared `watchlist: false`."""
    return {
        branch.id
        for stage in strategy.funnel.stages
        if isinstance(stage, s.UnionStage)
        for branch in stage.branches
        if not branch.watchlist
    }


def watchlist_expr(open_ids: set[str]) -> pl.Expr:
    """A candidate row belongs to the watchlist when one of its labels is not an open scan."""
    if not open_ids:
        return pl.lit(True)
    return pl.col("labels").list.eval(~pl.element().is_in(sorted(open_ids))).list.any()


def spy_gaps(data_root: Path, sessions: Sequence[date]) -> dict[date, float | None]:
    """SPY gap in % of each session (adjusted open of D / adjusted close of D-1 - 1)."""
    return proxy_gaps(data_root, sessions, "SPY")


def proxy_gaps(data_root: Path, sessions: Sequence[date], ticker: str) -> dict[date, float | None]:
    """Gap in % of a proxy of base/market (SPY, QQQ, IWM...) at each session (adjusted open
    of D / adjusted close of D-1 - 1)."""
    path = market_dir(data_root) / "proxies.parquet"
    if not sessions or not path.is_file():
        return dict.fromkeys(sessions)
    spy = (
        pl.read_parquet(path, columns=["session", "ticker", "open", "close"])
        .filter(pl.col("ticker") == ticker)
        .sort("session")
        .with_columns(pl.col("close").shift(1).alias("prev"))
    )
    gaps = {
        d: (None if o is None or p is None or p <= 0 else 100.0 * (o / p - 1.0))
        for d, o, p in spy.select("session", "open", "prev").iter_rows()
    }
    return {d: gaps.get(d) for d in sessions}


def last_prices(state: pl.DataFrame, minute: int) -> pl.DataFrame:
    """ticker, price (last close before `minute`, else the Open of bar `minute`), volume
    (shares traded before `minute`)."""
    before = (
        state.filter(pl.col("minute") < minute)
        .sort("ticker", "minute")
        .group_by("ticker")
        .agg(pl.col("close").last().alias("_close"), pl.col("volume").sum().alias("volume"))
    )
    at = state.filter(pl.col("minute") == minute).select("ticker", pl.col("open").alias("_open"))
    return (
        before.join(at, on="ticker", how="full", coalesce=True)
        .with_columns(pl.coalesce("_close", "_open").alias("price"))
        .select("ticker", "price", pl.col("volume").fill_null(0.0))
    )


def note_rows(
    session: date,
    state: pl.DataFrame | None,
    members: pl.DataFrame,
    minutes: Sequence[int],
    top_n: int,
    spy_gap_pct: float | None,
    empty_share: float | None = None,
) -> list[dict[str, Any]]:
    """One row per decision minute. `members`: ticker, instrument_id, prev_close (raw at
    the scale of D), rvol_base (AVGV_RTH50 of D-1 at the scale of D). `empty_share`: share of
    the watchlist and of the Top10 up when the watchlist has no member (None: unknown)."""
    rows: list[dict[str, Any]] = []
    size = members.height
    for m in sorted(set(minutes)):
        row: dict[str, Any] = {
            "session": session,
            "minute": m,
            "spy_gap_pct": spy_gap_pct,
            "wl_size": size,
            "wl_priced": 0,
            "wl_up": None if size else empty_share,
            "top_size": 0,
            "top_up": None if size else empty_share,
        }
        if size and state is not None and state.height:
            prices = last_prices(state, m)
            wl = members.join(prices, on="ticker", how="left").with_columns(
                (pl.col("price").is_not_null() & (pl.col("price") > pl.col("prev_close")))
                .fill_null(False)
                .alias("up"),
                pl.when(pl.col("rvol_base") > 0)
                .then(100.0 * pl.col("volume").fill_null(0.0) / pl.col("rvol_base"))
                .alias("rvol"),
            )
            priced = int(wl.get_column("price").is_not_null().sum())
            row["wl_priced"] = priced
            if priced:
                row["wl_up"] = float(wl.get_column("up").mean())  # pyright: ignore[reportArgumentType]
                top = wl.sort(
                    ["rvol", "instrument_id"], descending=[True, False], nulls_last=True
                ).head(top_n)
                row["top_size"] = top.height
                row["top_up"] = float(top.get_column("up").mean())  # pyright: ignore[reportArgumentType]
        rows.append(row)
    return rows


def mark_rows(
    session: date,
    state: pl.DataFrame | None,
    held: pl.DataFrame,
    minutes: Sequence[int],
) -> list[dict[str, Any]]:
    """Marks of the instruments held at each decision minute and at the close. `held`:
    instrument_id, ticker, factor (F(D)), close (adjusted official close of D, may be
    None), prev_close (adjusted close of D-1)."""
    rows: list[dict[str, Any]] = []
    if held.height == 0:
        return rows
    for m in sorted(set(minutes)):
        prices = (
            last_prices(state, m)
            if state is not None and state.height
            else pl.DataFrame(schema={"ticker": pl.String, "price": pl.Float64})
        )
        joined = held.join(prices.select("ticker", "price"), on="ticker", how="left")
        for iid, price, factor, prev in joined.select(
            "instrument_id", "price", "factor", "prev_close"
        ).iter_rows():
            rows.append(
                {
                    "session": session,
                    "minute": m,
                    "instrument_id": iid,
                    "price": None if price is None or factor is None else price * factor,
                    "prev_close": prev,
                }
            )
    for iid, close, prev in held.select("instrument_id", "close", "prev_close").iter_rows():
        rows.append(
            {
                "session": session,
                "minute": None,
                "instrument_id": iid,
                "price": close,
                "prev_close": prev,
            }
        )
    return rows
