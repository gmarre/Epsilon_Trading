"""Market at the open of D: the SA known at 09:30 and at 09:35 (D91).

Each value uses only what is known at its time (`known_at` of its column):

- 09:30 (`open`): the daily part of the SA, read at the close of D-1 (VIX, participation, SPY
  extension: `lab.market`), and the opening gaps of SPY, QQQ and IWM (official open of D /
  close of D-1, base/market). The session note of 09:30 takes the SPY gap component and, for
  the shares of the watchlist and of the Top10 not known yet, the neutral share.
- 09:35 (`09:35`): plus the first five minutes (bars 09:30 to 09:34): the direction of SPY and
  QQQ (close of 09:34 / open of 09:30 - 1), and the note of the strategy at the first possible
  entry (`engine.session_note.note_rows` at minute 5: share of the watchlist and of its Top10
  up, last price strictly above the close of D-1), as the lab simulation computes it at a fill,
  except that only the bars before 09:35 are read: a member without any of them is not up
  (the strategy would take the Open of the 09:35 bar).

Holdings is neutral (a dataset holds no position).
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

import polars as pl

from noam.engine.session_note import note_rows
from noam.lab.columns import Column
from noam.lab.market import HOLDINGS_NEUTRAL
from noam.strategy.blocks import regime as rb

GROUP = "marché à l'ouverture"
OPEN_MINUTES = 5  # bars 09:30 to 09:34: their closes are known at 09:35
GAP_TICKERS = ("SPY", "QQQ", "IWM")
DIRECTION_TICKERS = ("SPY", "QQQ")
# TODO(RULE?): share of the watchlist and of its Top10 up at 09:30, before any trade: neutral
# (0.5, as an empty watchlist, D81) in the note of 09:30; proposed to the owner on 23/12.
NEUTRAL_SHARE = 0.5

OPENING_MARKET: tuple[tuple[Any, Column], ...] = (
    *[
        (
            pl.Float64,
            Column(
                f"{t.lower()}_gap",
                GROUP,
                "%",
                f"Gap d'ouverture du {t} : Open officiel de D / clôture de D-1 - 1",
                "open",
            ),
        )
        for t in GAP_TICKERS
    ],
    (
        pl.Float64,
        Column(
            "note_0930",
            GROUP,
            "points",
            "Note de séance connue à 09:30 : composante de gap du SPY, parts de la watchlist et "
            "du Top10 neutres (0,5), Holdings neutre",
            "open",
        ),
    ),
    (
        pl.Float64,
        Column(
            "sa_0930",
            GROUP,
            "multiplicateur",
            "SA connu à 09:30 (D91) : conditions journalières de D-1 et note_0930 ; inconnu si "
            "une entrée manque",
            "open",
        ),
    ),
    *[
        (
            pl.Float64,
            Column(
                f"{t.lower()}_dir5",
                GROUP,
                "%",
                f"Direction du {t} sur 09:30-09:35 : clôture de 09:34 / Open de 09:30 - 1",
                "09:35",
            ),
        )
        for t in DIRECTION_TICKERS
    ],
    (
        pl.Float64,
        Column(
            "wl_up_0935",
            GROUP,
            "part",
            "Part de la watchlist en hausse à 09:35 : dernier prix au-dessus de la clôture de D-1",
            "09:35",
        ),
    ),
    (
        pl.Float64,
        Column(
            "top_up_0935",
            GROUP,
            "part",
            "Part du Top10 de la watchlist (RVOL du moment) en hausse à 09:35",
            "09:35",
        ),
    ),
    (
        pl.Float64,
        Column(
            "note_0935",
            GROUP,
            "points",
            "Note de séance à 09:35, celle de la stratégie à la première entrée possible "
            "(Holdings neutre)",
            "09:35",
        ),
    ),
    (
        pl.Float64,
        Column(
            "sa_0935",
            GROUP,
            "multiplicateur",
            "SA connu à 09:35 (D91) : conditions journalières de D-1 et note_0935",
            "09:35",
        ),
    ),
)
OPENING_MARKET_COLUMNS = tuple(c for _, c in OPENING_MARKET)
SCHEMA: dict[str, Any] = {"session": pl.Date} | {c.name: t for t, c in OPENING_MARKET}


def direction(state: pl.DataFrame | None, ticker: str) -> float | None:
    """% change of `ticker` over the bars before OPEN_MINUTES: close of the last one / open
    of the first one - 1; None without such a bar."""
    if state is None or state.height == 0:
        return None
    bars = state.filter((pl.col("ticker") == ticker) & (pl.col("minute") < OPEN_MINUTES)).sort(
        "minute"
    )
    if bars.height == 0:
        return None
    first, last = bars.item(0, "open"), bars.item(-1, "close")
    if first is None or last is None or first <= 0:
        return None
    return 100.0 * (last / first - 1.0)


def opening_row(
    day: date,
    state: pl.DataFrame | None,
    members: pl.DataFrame,
    gaps: Mapping[str, float | None],
    daily: tuple[int | None, int | None],
    params: Mapping[str, float],
    empty_share: float | None,
) -> dict[str, Any]:
    """The OPENING_MARKET columns of session `day`. `state`: causal bars of the session
    (`features.intraday.session_state`), only those before minute OPEN_MINUTES are read;
    `members`: watchlist of the session note (`engine.pass_b.NoteWatchlist.members`); `gaps`:
    opening gap in % by ticker; `daily`: unfavourable daily conditions and proxies up of D."""
    unfavourable, proxies_up = daily
    spy_gap = gaps.get("SPY")
    component = rb.gap_component(spy_gap, params["gap_pct"])
    early = None if state is None else state.filter(pl.col("minute") < OPEN_MINUTES)
    note_0930 = rb.session_note(component, NEUTRAL_SHARE, NEUTRAL_SHARE, HOLDINGS_NEUTRAL)
    sa_0930 = rb.sa_value(unfavourable, proxies_up, note_0930, params)
    bars = (
        None
        if early is None
        else early.filter(pl.col("ticker").is_in(members.get_column("ticker").to_list()))
    )
    [note_row] = note_rows(
        day, bars, members, [OPEN_MINUTES], int(params["top_n"]), spy_gap, empty_share
    )
    note_0935 = rb.session_note(component, note_row["wl_up"], note_row["top_up"], HOLDINGS_NEUTRAL)
    sa_0935 = rb.sa_value(unfavourable, proxies_up, note_0935, params)
    row: dict[str, Any] = {"session": day}
    row |= {f"{t.lower()}_gap": gaps.get(t) for t in GAP_TICKERS}
    row |= {
        "note_0930": note_0930,
        "sa_0930": None if sa_0930 is None else sa_0930[0],
    }
    row |= {f"{t.lower()}_dir5": direction(early, t) for t in DIRECTION_TICKERS}
    row |= {
        "wl_up_0935": note_row["wl_up"],
        "top_up_0935": note_row["top_up"],
        "note_0935": note_0935,
        "sa_0935": None if sa_0935 is None else sa_0935[0],
    }
    return row
