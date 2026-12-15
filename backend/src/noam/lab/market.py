"""Market context of a session D, known at the close of D-1 (D83, ADR 0032).

- The three daily conditions of the SA (VIX, participation, SPY extension) are those pass A
  reads on the row of D-1 (`engine.funnel.regime_sessions`).
- The fourth one is the session note, which the strategy computes in session at each entry. The
  value known at D-1 is the note of the session D-1 at its close, from the daily rows: SPY gap
  of D-1, share up of the watchlist of D-1 (candidates of the scans, D81) and of its Top10 by
  RVOL (V_RTH of D-1 / AVGV_RTH50 of D-2), Holdings neutral (a dataset holds no position).
- `breadth50`: share of the universe of D-1 whose close is above its SMA50.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.lab.columns import Column
from noam.strategy.blocks import regime as rb

HOLDINGS_NEUTRAL = rb.holdings_state(0, 0)
GROUP = "marché"

# (dtype, column)
MARKET: tuple[tuple[Any, Column], ...] = (
    (pl.Float64, Column("vix_close", GROUP, "points", "Clôture du VIX à D-1")),
    (
        pl.Int32,
        Column("proxies_up", GROUP, "0 à 3", "Proxys (SPY, QQQ, IWM) au-dessus de leur SMA20"),
    ),
    (
        pl.Float64,
        Column("spy_extension", GROUP, "ATR14", "Extension du SPY : (C - SMA50) / ATR14 (D42)"),
    ),
    (
        pl.Boolean,
        Column("sa_vix", GROUP, "vrai/faux", "Condition SA défavorable : VIX au-dessus de 20"),
    ),
    (
        pl.Boolean,
        Column(
            "sa_participation",
            GROUP,
            "vrai/faux",
            "Condition SA défavorable : moins de 2 proxys au-dessus de leur SMA20",
        ),
    ),
    (
        pl.Boolean,
        Column(
            "sa_extension",
            GROUP,
            "vrai/faux",
            "Condition SA défavorable : SPY étendu de 5 ATR ou +",
        ),
    ),
    (
        pl.Float64,
        Column(
            "note_d1",
            GROUP,
            "points",
            "Note de la séance D-1 à sa clôture (watchlist des scans, Holdings neutre)",
        ),
    ),
    (
        pl.Boolean,
        Column("sa_note", GROUP, "vrai/faux", "Condition SA défavorable : note_d1 sous 1,5"),
    ),
    (pl.Int32, Column("sa_unfavourable", GROUP, "0 à 4", "Nombre de conditions SA défavorables")),
    (
        pl.Float64,
        Column(
            "sa_d1",
            GROUP,
            "multiplicateur",
            "SA connu à D-1 : 0,25, 0,5, 1 ou 1,5 ; inconnu si une entrée manque",
        ),
    ),
    (
        pl.Float64,
        Column(
            "breadth50",
            GROUP,
            "part",
            "Largeur du marché : part des titres de l'univers au-dessus de leur SMA50",
        ),
    ),
)
MARKET_COLUMNS = tuple(c for _, c in MARKET)


def closing_note(
    members: pl.DataFrame,
    spy_gaps: Mapping[date, float | None],
    params: Mapping[str, float],
    empty_share: float | None,
) -> dict[date, float | None]:
    """Note of each session at its close. `members`: one row per session and member of its
    watchlist (session, instrument_id, up, rvol); the sessions are the keys of `spy_gaps`.
    A member without a close that session, or of D-2, counts as not up (D75)."""
    up = pl.col("up").fill_null(False)
    shares = {
        day: (float(wl), float(top))
        for day, wl, top in members.sort(
            ["session", "rvol", "instrument_id"], descending=[False, True, False], nulls_last=True
        )
        .group_by("session", maintain_order=True)
        .agg(up.mean().alias("wl"), up.head(int(params["top_n"])).mean().alias("top"))
        .iter_rows()
    }
    out: dict[date, float | None] = {}
    for day, gap in spy_gaps.items():
        wl, top = shares.get(day, (empty_share, empty_share))
        component = rb.gap_component(gap, params["gap_pct"])
        out[day] = rb.session_note(component, wl, top, HOLDINGS_NEUTRAL)
    return out


def market_frame(
    regime: pl.DataFrame,
    notes: Mapping[date, float | None],
    breadth: Mapping[date, float | None],
    params: Mapping[str, float],
    calendar: TradingCalendar,
) -> pl.DataFrame:
    """One row per session D (`regime`: rows of `regime_sessions`) with MARKET_COLUMNS; `notes`
    and `breadth` are keyed by D-1."""
    rows: list[dict[str, Any]] = []
    for r in regime.iter_rows(named=True):
        before = calendar.previous_session(r["session"])
        note = notes.get(before)
        proxies = None if r["sa_proxies_up"] is None else round(float(r["sa_proxies_up"]))
        value = rb.sa_value(r["regime_unfavourable"], proxies, note, params)
        rows.append(
            {
                "session": r["session"],
                "vix_close": r["sa_vix_close"],
                "proxies_up": proxies,
                "spy_extension": r["sa_spy_extension"],
                "sa_vix": r["sa_vix"],
                "sa_participation": r["sa_participation"],
                "sa_extension": r["sa_extension"],
                "note_d1": note,
                "sa_note": None if note is None else note < params["note_min"] - 1e-12,
                "sa_unfavourable": None if value is None else value[1],
                "sa_d1": None if value is None else value[0],
                "breadth50": breadth.get(before),
            }
        )
    return pl.DataFrame(rows, schema={"session": pl.Date} | {c.name: t for t, c in MARKET})
