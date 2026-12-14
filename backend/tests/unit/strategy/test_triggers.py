"""Entry triggers, initial stops and entry orders (P1-09, D68, EXE-003)."""

from __future__ import annotations

import re
from typing import Any

import pytest

from noam.strategy import schema as s
from noam.strategy.blocks import orders
from noam.strategy.blocks.triggers import Threshold, threshold, to_tick

ORB = s.OpeningRangeBreakout(
    type="opening_range_breakout", or_minutes=5, above_level="pivot", against_gap="level_only"
)


def _t(trigger: Any = ORB, **kw: Any) -> Threshold | None:
    args: dict[str, Any] = {"or_high": 99.0, "or_low": 97.0, "levels": {"pivot": 100.0}}
    args |= {"gap_pct": 0.0} | kw
    return threshold(trigger, **args)


def test_single_threshold_max_of_or_high_and_pivot() -> None:
    low = _t(or_high=99.0)
    assert low is not None and low.value == 100.01 and not low.from_opening_range
    assert low.activation == 5 and low.side == "above" and low.fresh
    high = _t(or_high=101.37)
    assert high is not None and high.value == 101.38 and high.from_opening_range


def test_gap_against_the_trade() -> None:
    # negative gap: no opening range, the pivot alone (D68); open = previous close: ENT-006
    neg = _t(or_high=103.0, gap_pct=-0.5)
    assert neg is not None and neg.value == 100.01 and neg.activation == 5
    flat = _t(or_high=103.0, gap_pct=0.0)
    assert flat is not None and flat.value == 103.01
    unknown = _t(or_high=103.0, gap_pct=None)
    assert unknown is not None and unknown.value == 103.01
    keep = _t(ORB.model_copy(update={"against_gap": "keep"}), or_high=103.0, gap_pct=-0.5)
    assert keep is not None and keep.value == 103.01
    skip = ORB.model_copy(update={"against_gap": "skip"})
    assert _t(skip, gap_pct=-0.5) is None


def test_unknown_inputs_give_no_threshold() -> None:
    assert _t(or_high=None) is None
    assert _t(levels={"pivot": None}) is None
    assert _t(levels={}) is None
    bare = s.OpeningRangeBreakout(type="opening_range_breakout", or_minutes=5)
    plain = _t(bare, or_high=99.0)
    assert plain is not None and plain.value == 99.01


def test_mirrored_and_level_triggers() -> None:
    down = s.OpeningRangeBreakdown(
        type="opening_range_breakdown", or_minutes=15, below_level="pivot", buffer_ticks=2
    )
    t = _t(down, or_low=101.0, gap_pct=1.0)
    assert t is not None and t.value == 99.98 and t.side == "below" and t.activation == 15
    level = s.LevelBreakout(
        type="level_breakout", level="pivot", after_minutes=3, require_fresh_cross=False
    )
    t = _t(level)
    assert t is not None and (t.value, t.activation, t.fresh) == (100.01, 3, False)
    daily = s.DailyLevelBreak(type="daily_level_break", level="pivot", side="below")
    t = _t(daily)
    assert t is not None and t.value == 99.99 and t.side == "below"


def test_threshold_rounded_to_the_tick_away_from_the_market() -> None:
    t = _t(or_high=40.0, levels={"pivot": 50.123})  # a pivot brought to the scale of D
    assert t is not None and t.value == 50.14
    assert to_tick(100.0, "up") == 100.0 and to_tick(100.001, "down") == 100.0
    assert to_tick(0.1 + 0.2, "up") == 0.3


# --- orders (EXE-003) ---------------------------------------------------------------------

BAND = "min(0.001 * trigger, 0.10 * D)"


def test_order_band_v19() -> None:
    order = orders.entry_order("long", 100.0, 97.0, BAND)
    assert order.limit == pytest.approx(100.10)
    assert orders.entry_order("long", 100.0, 99.5, BAND).limit == pytest.approx(100.05)
    short = orders.entry_order("short", 100.0, 103.0, BAND)
    assert short.limit == pytest.approx(99.90)
    assert orders.fills("short", 99.90, 99.95) and not orders.fills("short", 99.90, 99.80)
    assert not orders.fills("long", 100.10, None)  # no bar in the next minute


def test_order_refused() -> None:
    assert orders.entry_order("long", 100.0, 100.0, BAND).limit is None
    assert orders.entry_order("short", 100.0, 99.0, BAND).limit is None
    assert orders.entry_order("long", 100.0, 99.0, "-0.01").reason == "bande négative"
    assert orders.entry_order("long", 100.0, 99.0, None).limit == 100.0


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("0.1 * ATR14", "nom « ATR14 » inconnu"),
        ("sma(D, 3)", "fonction « sma( »"),
        ("D > 1", "pas une condition"),
        ("min(D)", "fonction « min( »"),
    ],
)
def test_band_errors(text: str, message: str) -> None:
    with pytest.raises(orders.BandError, match=re.escape(message)):
        orders.check_band(text)


def test_band_arithmetic() -> None:
    assert orders.band("max(1, 2, 3) - -D / 2 + 0.5 * trigger", 10.0, 4.0) == 10.0
