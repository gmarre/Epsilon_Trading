"""Synthetic minute sessions and candidates for pass B (P1-09)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from functools import cache
from typing import Any

import polars as pl

from noam.engine.funnel import compile_plan
from noam.engine.pass_a import strategy_folder
from noam.engine.signals import EntryPlan, compile_entry
from noam.features.intraday import session_state
from noam.strategy.validate import load_strategy

SESSION = date(2024, 3, 4)  # a regular session: 09:30-16:00 ET = 14:30-21:00 UTC
OPEN = datetime(2024, 3, 4, 14, 30, tzinfo=UTC)
Bar = tuple[int, float, float, float, float, float]  # minute, open, high, low, close, volume


def flat_bars(
    minutes: Iterable[int], price: float = 100.0, volume: float = 1_000.0, spread: float = 0.05
) -> list[Bar]:
    """Bars around `price`, closing at `price`."""
    return [(m, price, price + spread, price - spread, price, volume) for m in minutes]


def minute_frame(
    bars: Mapping[str, Sequence[Bar]],
    *,
    session_open: datetime = OPEN,
    corrected: Mapping[str, Iterable[int]] | None = None,
    close_bar: int | None = None,
) -> pl.DataFrame:
    """Clean minute bars (as read_clean_minute gives them) from (minute, o, h, l, c, v)."""
    rows: list[dict[str, Any]] = []
    fixed = {t: set(ms) for t, ms in (corrected or {}).items()}
    for ticker, items in bars.items():
        for m, o, h, low, c, v in items:
            rows.append(
                {
                    "ticker": ticker,
                    "ts": session_open + timedelta(minutes=m),
                    "open": o,
                    "high": h,
                    "low": low,
                    "close": c,
                    "volume": v,
                    "is_close_bar": m == close_bar,
                    "corrected": m in fixed.get(ticker, set()),
                }
            )
    return pl.DataFrame(
        rows,
        schema={
            "ticker": pl.String,
            "ts": pl.Datetime("us", "UTC"),
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Float64,
            "is_close_bar": pl.Boolean,
            "corrected": pl.Boolean,
        },
    ).sort("ticker", "ts")


def state_of(
    bars: Mapping[str, Sequence[Bar]],
    official_open: Mapping[str, float] | None = None,
    **kwargs: Any,
) -> pl.DataFrame:
    opens = None
    if official_open is not None:
        opens = pl.DataFrame(
            {"ticker": list(official_open), "official_open": list(official_open.values())}
        )
    return session_state(minute_frame(bars, **kwargs), OPEN, opens)


def candidates(*rows: Mapping[str, Any]) -> pl.DataFrame:
    """Candidates of a session with Noam's inputs (defaults: liquid, ATR 5, no gap)."""
    base: dict[str, Any] = {
        "instrument_id": "I",
        "ticker": "AAA",
        "gap_pct": 0.0,
        "pivot": 100.0,
        "D1.ADR20": 3.0,
        "D1.ATR14": 5.0,
        "D1.AVGV_RTH50": 1_000_000.0,
        "D1.DVOL20": 5e7,
        "D1.MKT_CAP": None,
    }
    data = [base | dict(r) for r in rows]
    return pl.DataFrame(
        data,
        schema={
            "instrument_id": pl.String,
            "ticker": pl.String,
            "gap_pct": pl.Float64,
            "pivot": pl.Float64,
            "D1.ADR20": pl.Float64,
            "D1.ATR14": pl.Float64,
            "D1.AVGV_RTH50": pl.Float64,
            "D1.DVOL20": pl.Float64,
            "D1.MKT_CAP": pl.Float64,
        },
    )


@cache
def noam_entry() -> EntryPlan:
    loaded = load_strategy(strategy_folder("_drafts/noam_breakout_long_v2"))
    assert loaded.strategy is not None
    return compile_entry(loaded.strategy, compile_plan(loaded.strategy))


def breakout_bars(
    *,
    signal_minute: int = 10,
    lod: float = 97.02,
    or_high: float = 99.9,
    volume: float = 1_000.0,
    next_open: float | None = 100.05,
    base: float = 99.5,
    cross_high: float = 100.5,
) -> list[Bar]:
    """A session below a pivot of 100 that crosses T = 100.01 in `signal_minute`.

    The opening range (09:30-09:35) tops at `or_high`; the low of the day is the 09:30 bar
    (`lod`); every bar before the cross trades `volume` and closes at `base`; the cross bar
    closes above T; the next bar opens at `next_open` (no next bar if None)."""
    bars: list[Bar] = [(0, base, or_high, lod, base, volume)]
    bars += [
        (m, base, or_high if m < 5 else base + 0.1, base - 0.1, base, volume)
        for m in range(1, signal_minute)
    ]
    bars.append((signal_minute, base + 0.1, cross_high, base, 100.3, volume))
    if next_open is not None:
        bars.append((signal_minute + 1, next_open, next_open + 0.2, next_open - 0.1, 100.3, volume))
    return bars
