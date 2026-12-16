"""Volume of the opening range against the same minutes of the sessions before (D83, ADR 0032).

The minutes [0, OPENING_MINUTES) of a session end at 09:35, before the first possible signal
(`entry.window.first_minute`): their volume is known at every entry. It is divided by the mean
over the last SLOT_SESSIONS sessions of the instrument before D, split-adjusted (adjusted
volume = raw / F). A session with minute bars but none in the slot counts as zero; a session
without any minute bar of the instrument is unknown, and so is the ratio.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.base.minute import minute_partition
from noam.features import library as lib
from noam.lab.columns import Column

OPENING_MINUTES = 5
SLOT_SESSIONS = 20
OR_RANGE = Column(
    "or_range_atr",
    "séance D",
    "ATR14",
    "Amplitude de l'opening range : (High - Low) de 09:30-09:35 / ATR14 de D-1",
    "09:35",
)
OR_VOLUME = Column(
    "or_vol_to_avg20",
    "séance D",
    "rapport",
    "Volume de 09:30-09:35 / moyenne du même créneau sur les 20 séances précédentes",
    "09:35",
)


def slot_volume(data_root: Path, calendar: TradingCalendar, keys: pl.DataFrame) -> pl.DataFrame:
    """`keys` (one session; session, ticker, ...) with `slot`, raw volume of the opening
    minutes; null for a ticker without any minute bar that session."""
    day = keys.item(0, "session")
    path = minute_partition(data_root, day)
    if not path.is_file():
        return keys.with_columns(pl.lit(None, pl.Float64).alias("slot"))
    end = calendar.session_open(day) + timedelta(minutes=OPENING_MINUTES)
    inside = (pl.col("ts") >= calendar.session_open(day)) & (pl.col("ts") < end)
    wanted = keys.get_column("ticker").drop_nulls().unique().sort().to_list()
    volumes = (
        pl.scan_parquet(path)
        .select("ticker", "ts", "volume", "is_close_bar")
        .with_columns(pl.col("ticker").cast(pl.String))
        .filter(pl.col("ticker").is_in(wanted) & ~pl.col("is_close_bar"))
        .group_by("ticker")
        .agg(pl.col("volume").filter(inside).sum().cast(pl.Float64).alias("slot"))
        .collect()
    )
    return keys.join(volumes, on="ticker", how="left")


def opening_volume(
    data_root: Path,
    calendar: TradingCalendar,
    daily: pl.DataFrame,
    candidates: pl.DataFrame,
    log: Callable[[str], None],
) -> pl.DataFrame:
    """session, instrument_id and OR_VOLUME of the `candidates`. `daily`: every session
    (session, instrument_id, ticker, adj_factor) of their instruments."""
    keys = ["session", "instrument_id"]
    rows = daily.join(
        candidates.select(keys).with_columns(pl.lit(1).alias("cand")), on=keys, how="left"
    ).sort(lib.GROUP, lib.SESSION)
    # a candidate needs its own session and the SLOT_SESSIONS rows before it
    ahead = pl.col("cand").reverse().rolling_max(SLOT_SESSIONS + 1, min_samples=1).reverse()
    rows = rows.with_columns(ahead.over(lib.GROUP).is_not_null().alias("wanted"))
    parts = rows.filter(pl.col("wanted")).sort(lib.SESSION).partition_by("session")
    read: list[pl.DataFrame] = []
    for i, part in enumerate(parts):
        read.append(slot_volume(data_root, calendar, part.select(*keys, "ticker")))
        if (i + 1) % 250 == 0:
            log(f"  volume de 09:30-09:35 : {i + 1} / {len(parts)} séances")
    slots = pl.concat(read).select(*keys, "slot")
    adjusted = pl.col("slot") / pl.col(lib.FACTOR)
    mean = lib.sma(adjusted, SLOT_SESSIONS).shift(1)
    return (
        rows.join(slots, on=keys, how="left")
        .sort(lib.GROUP, lib.SESSION)
        .with_columns(pl.when(mean > 0).then(adjusted / mean).over(lib.GROUP).alias(OR_VOLUME.name))
        .filter(pl.col("cand").is_not_null())
        .select(*keys, OR_VOLUME.name)
    )
