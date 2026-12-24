"""Replay review in two levels (D88, ADR 0107): the draw and the bars.

The draw takes windows of the widened funnel (`candidates_v3`, D87), on the training only:
an anchor is a session where a stock enters the funnel after at least ABSENT sessions out of
it; the window starts LEAD sessions before, to begin before the impulse, and lasts WINDOW
sessions, after CONTEXT sessions shown from the start. 12 windows a year from 2018 to 2022,
half with a favourable SA known at D-1 at the anchor, a stock once, without any split in the
context or the window (one price scale for the whole replay). The draw reads no result.

The bars are those of the feature store of the dataset (daily, adjusted, at the scale of the
last session shown) and of the minute base (5-minute bars of one session, corrected bars of
D63, prices of the day). Nothing after the last revealed bar is ever read by the routes.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.base.quality import read_clean_minute
from noam.engine.pass_b import MINUTE_COLUMNS
from noam.lab.day import daily_bars, store_rows
from noam.strategy.blocks.management import ceil_tick, floor_tick

WINDOW = 40  # sessions revealed one by one
CONTEXT = 60  # sessions shown before the window
LEAD = 15  # sessions of the window before the anchor
ABSENT = 20  # sessions out of the funnel before an anchor
PER_YEAR = 12
YEARS = (2018, 2019, 2020, 2021, 2022)
FAVOURABLE_SA = 1.0
SEED = 20261223
REPLACEMENT_SEED = 20261225  # draw of the windows that replace the trial ones (24/12)
SHOWN_AFTER = 60  # sessions after a window where no chart of the confirmation may end (ADR 0108)
UP_FROM_MINUTES = 5  # the alert of a resistance stops on no candle before 09:35 (D68)
AVERAGES = (10, 20, 50)
BAR_MINUTES = 5


class ReplayError(ValueError):
    """No draw fits the rule."""


@dataclass(frozen=True)
class Window:
    instrument_id: str
    ticker: str
    anchor: date
    sa: float | None  # SA known at D-1 at the anchor
    context_start: date
    window_start: date
    window_end: date

    @property
    def id(self) -> str:
        """Opaque: neither the anchor nor its date may tell the future of the window."""
        digest = hashlib.sha256(f"{self.instrument_id}|{self.anchor}".encode()).hexdigest()
        return f"r{digest[:10]}"


def anchors(rows: pl.DataFrame, calendar: TradingCalendar) -> pl.DataFrame:
    """Sessions where a stock enters the funnel after ABSENT sessions out of it. `rows`:
    session, instrument_id, ticker, sa_d1 (one row per candidate and session)."""
    sessions = calendar.sessions_in_range(
        calendar.session_offset(rows.get_column("session").min(), -ABSENT - 1),  # pyright: ignore[reportArgumentType]
        rows.get_column("session").max(),  # pyright: ignore[reportArgumentType]
    )
    index = pl.DataFrame(
        {"session": sessions, "n": list(range(len(sessions)))},
        schema={"session": pl.Date, "n": pl.Int64},
    )
    gap = pl.col("n") - pl.col("n").shift(1).over("instrument_id")
    return (
        rows.join(index, on="session")
        .sort("instrument_id", "session")
        .with_columns(gap.alias("gap"))
        .filter(pl.col("gap").is_null() | (pl.col("gap") > ABSENT))
        .drop("n", "gap")
    )


def window_of(row: dict[str, Any], calendar: TradingCalendar) -> Window:
    start = calendar.session_offset(row["session"], -LEAD)
    return Window(
        instrument_id=row["instrument_id"],
        ticker=row["ticker"],
        anchor=row["session"],
        sa=row["sa_d1"],
        context_start=calendar.session_offset(start, -CONTEXT),
        window_start=start,
        window_end=calendar.session_offset(start, WINDOW - 1),
    )


def draw_windows(
    candidates: pl.DataFrame,
    calendar: TradingCalendar,
    first: date,
    last: date,
    has_split: Any,
    seed: int = SEED,
    years: Sequence[int] = YEARS,
    per_year: int = PER_YEAR,
) -> list[Window]:
    """The draw (module docstring). `first`, `last`: bounds of the context and the window
    (warm-up and training); `has_split(window) -> bool` tells a window with a split."""
    rng = random.Random(seed)
    found = anchors(candidates, calendar)
    used: set[str] = set()
    out: list[Window] = []
    for year in years:
        pool = found.filter(pl.col("session").dt.year() == year).sort("session", "instrument_id")
        favourable = [r for r in pool.iter_rows(named=True) if (r["sa_d1"] or 0) >= FAVOURABLE_SA]
        other = [r for r in pool.iter_rows(named=True) if (r["sa_d1"] or 0) < FAVOURABLE_SA]
        rng.shuffle(favourable)
        rng.shuffle(other)
        picked: list[Window] = []
        halves = [(favourable, per_year // 2), (other, per_year - per_year // 2)]
        spare: list[dict[str, Any]] = []
        for rows, wanted in halves:
            kept = 0
            for i, r in enumerate(rows):
                if kept == wanted:
                    spare += rows[i:]
                    break
                w = _usable(r, calendar, first, last, used, has_split)
                if w is not None:
                    picked.append(w)
                    used.add(w.instrument_id)
                    kept += 1
        for r in spare:  # a half short of anchors: completed from the other one
            if len(picked) == per_year:
                break
            w = _usable(r, calendar, first, last, used, has_split)
            if w is not None:
                picked.append(w)
                used.add(w.instrument_id)
        if len(picked) < per_year:
            raise ReplayError(f"{year} : {len(picked)} fenêtres seulement sur {per_year}")
        out += sorted(picked, key=lambda w: (w.anchor, w.ticker))
    return out


def _usable(
    row: dict[str, Any],
    calendar: TradingCalendar,
    first: date,
    last: date,
    used: set[str],
    has_split: Any,
) -> Window | None:
    if row["instrument_id"] in used or row["ticker"] is None:
        return None
    w = window_of(row, calendar)
    if w.context_start < first or w.window_end > last or has_split(w):
        return None
    return w


def draw_replacements(
    candidates: pl.DataFrame,
    calendar: TradingCalendar,
    first: date,
    last: date,
    has_split: Any,
    wanted: Sequence[tuple[int, bool]],
    used: set[str],
    avoid: dict[str, list[date]],
    seed: int = REPLACEMENT_SEED,
) -> list[Window]:
    """One window for each (year, favourable SA) of `wanted`, by the rules of the draw: same
    year, same half of SA at the anchor, a stock not in `used` (once in the whole review),
    without split, within `first`..`last`; and none of the sessions from its context to
    SHOWN_AFTER sessions after it holds a D of `avoid` (instrument_id -> sessions D of the
    charts to confirm, which must not have been seen in a replay)."""
    rng = random.Random(seed)
    found = anchors(candidates, calendar)
    taken = set(used)
    out: list[Window] = []
    for year, favourable in sorted(wanted):
        pool = [
            r
            for r in found.filter(pl.col("session").dt.year() == year)
            .sort("session", "instrument_id")
            .iter_rows(named=True)
            if ((r["sa_d1"] or 0) >= FAVOURABLE_SA) == favourable
        ]
        rng.shuffle(pool)
        for r in pool:
            w = _usable(r, calendar, first, last, taken, has_split)
            if w is None:
                continue
            until = calendar.session_offset(w.window_end, SHOWN_AFTER)
            if any(w.context_start <= d <= until for d in avoid.get(w.instrument_id, [])):
                continue
            out.append(w)
            taken.add(w.instrument_id)
            break
        else:
            raise ReplayError(f"{year} : aucune fenêtre de remplacement")
    return out


# --- alerts ---------------------------------------------------------------------------------


def tick_of(price: float) -> float:
    """Tick of a US stock: a cent, a hundredth of a cent under one dollar."""
    return 0.01 if price >= 1 else 0.0001


def alert_threshold(level: float, direction: str) -> float:
    """Price a 5-minute candle must reach: the line passed by at least one tick, up for a
    resistance, down for the low of a consolidation."""
    tick = tick_of(level)
    if direction == "up":
        return ceil_tick(level + tick, tick)
    return floor_tick(level - tick, tick)


def crosses(bar: dict[str, Any], direction: str, threshold: float, minutes: float) -> bool:
    """`bar` reaches `threshold`; `minutes`: from the open to the start of the candle. A
    resistance is never crossed before 09:35 (D68); a support is watched from 09:30."""
    if direction == "up":
        return minutes >= UP_FROM_MINUTES and float(bar["high"]) >= threshold - 1e-9
    return float(bar["low"]) <= threshold + 1e-9


def entry_at(bar: dict[str, Any], threshold: float) -> float:
    """Entry « here », at the crossing: a buy stop at the threshold, at the open above it."""
    return max(float(bar["open"]), threshold)


# --- bars -----------------------------------------------------------------------------------


def daily_rows(store: Path, instrument_id: str, first: date, last: date) -> pl.DataFrame:
    """Rows of the store from `first` to `last`, with the moving averages computed on the
    sessions up to each one (warm-up read before `first`)."""
    rows = store_rows(store, [instrument_id], _warmup(first), last)
    rows = rows.with_columns([pl.col("close").rolling_mean(n).alias(f"ma{n}") for n in AVERAGES])
    return rows.filter(pl.col("session") >= first)


def _warmup(first: date) -> date:
    return date(first.year - 1, 1, 1) if first.month < 6 else date(first.year, 1, 1)


def chart_bars(rows: pl.DataFrame, last: date) -> list[dict[str, Any]]:
    """Daily bars up to `last` included, at its scale (factor of `last`)."""
    shown = rows.filter(pl.col("session") <= last)
    if shown.height == 0:
        return []
    factor = float(shown.item(-1, "adj_factor"))
    shown = shown.with_columns(pl.col(f"ma{n}") / factor for n in AVERAGES)
    return daily_bars(shown, factor, [f"ma{n}" for n in AVERAGES])


def five_minute_bars(data_root: Path, session: date, ticker: str) -> list[dict[str, Any]]:
    """5-minute bars of the regular session, from 09:30, prices of the day."""
    frame = read_clean_minute(data_root, session, columns=MINUTE_COLUMNS, tickers=[ticker])
    if "is_close_bar" in frame.columns:
        frame = frame.filter(~pl.col("is_close_bar").fill_null(False))
    frame = frame.filter(pl.col("ticker").cast(pl.String) == ticker)
    if frame.height == 0:
        return []
    frame = (
        frame.sort("ts")
        .group_by_dynamic("ts", every=f"{BAR_MINUTES}m", closed="left", label="left")
        .agg(
            pl.col("open").first(),
            pl.col("high").max(),
            pl.col("low").min(),
            pl.col("close").last(),
            pl.col("volume").sum(),
        )
    )
    return [
        {
            "time": _utc(ts),
            "open": round(o, 6),
            "high": round(h, 6),
            "low": round(lo, 6),
            "close": round(c, 6),
            "volume": round(v),
        }
        for ts, o, h, lo, c, v in frame.iter_rows()
    ]


def slots(calendar: TradingCalendar, session: date) -> int:
    """5-minute bars of a session: 78, or 42 on a half day."""
    return calendar.session_minutes(session) // BAR_MINUTES


def line_level(
    calendar: TradingCalendar, start: tuple[date, float], end: tuple[date, float], at: date
) -> float:
    """Value at `at` of the straight line through two points, by session."""
    k = len(calendar.sessions_in_range(start[0], end[0])) - 1
    m = len(calendar.sessions_in_range(start[0], at)) - 1 if at >= start[0] else 0
    if at < start[0]:
        m = -(len(calendar.sessions_in_range(at, start[0])) - 1)
    if k <= 0:
        return end[1]
    return start[1] + (end[1] - start[1]) * m / k


def _utc(ts: datetime) -> str:
    return ts.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def dataset_store(data_root: Path, name: str) -> Path:
    """Feature store of a dataset, from its manifest (the daily bars of its replays)."""
    manifest = data_root / "dataset" / f"{name}_manifest.json"
    return data_root / "features" / str(json.loads(manifest.read_text("utf-8"))["feature_store"])


def no_split(store: Path) -> Any:
    """`has_split(window)` read from the feature store: the factor of the splits moves."""

    def has_split(w: Window) -> bool:
        rows = store_rows(store, [w.instrument_id], w.context_start, w.window_end)
        return rows.height == 0 or rows.get_column("adj_factor").n_unique() > 1

    return has_split


def _dataset_rows(data_root: Path, name: str) -> pl.DataFrame:
    return (
        pl.scan_parquet(data_root / "dataset" / f"{name}.parquet")
        .select("session", "instrument_id", "ticker", "sa_d1")
        .unique(["session", "instrument_id"])
        .collect()
    )


def replacements_from_dataset(
    data_root: Path,
    name: str,
    calendar: TradingCalendar,
    last: date,
    wanted: Sequence[tuple[int, bool]],
    used: set[str],
    avoid: dict[str, list[date]],
    seed: int = REPLACEMENT_SEED,
) -> list[Window]:
    """`draw_replacements` on the dataset `name`, with the bounds of the draw."""
    first = date(min(YEARS) - 1, 1, 1)
    has_split = no_split(dataset_store(data_root, name))
    rows = _dataset_rows(data_root, name)
    return draw_replacements(rows, calendar, first, last, has_split, wanted, used, avoid, seed)


def draw_from_dataset(
    data_root: Path, name: str, calendar: TradingCalendar, last: date, seed: int = SEED
) -> list[Window]:
    """The draw on the dataset `name` (one row per stock and session of the widened funnel),
    the context and the window ending by `last` (end of the training)."""
    rows = _dataset_rows(data_root, name)
    first = date(min(YEARS) - 1, 1, 1)  # the warm-up year (D62) may be shown as context
    return draw_windows(rows, calendar, first, last, no_split(dataset_store(data_root, name)), seed)
