"""Pass B part 1: signals of a session (P1-09, D68)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from fixtures.session_factory import Bar, breakout_bars, candidates, flat_bars, noam_entry, state_of
from noam.engine.signals import FILLED, NOT_FILLED, EntryPlan, session_signals
from noam.strategy import schema as s
from noam.strategy.registry import REGISTRY, load_engine_blocks


def _run(
    bars: list[Bar], entry: EntryPlan | None = None, minutes: int = 390, **cand: Any
) -> pl.DataFrame:
    state = state_of({"AAA": bars}, {"AAA": bars[0][1]})
    plan = entry or noam_entry()
    return session_signals(candidates(cand), state, plan, session_minutes=minutes)


def _minutes(sig: pl.DataFrame) -> list[int]:
    return sig.get_column("minute").to_list()


def test_rearm_needs_a_close_back_under_the_threshold() -> None:
    bars = flat_bars(range(10), 99.5)
    bars += [(10, 99.6, 100.5, 99.5, 100.3, 1e3), (11, 100.3, 100.6, 100.2, 100.4, 1e3)]
    bars += [(12, 100.4, 100.4, 99.8, 99.9, 1e3), (13, 99.9, 100.5, 99.9, 100.2, 1e3)]
    bars += [(14, 100.2, 100.9, 100.1, 100.8, 1e3)]
    sig = _run(bars)
    # 12 reaches T while disarmed (previous close above): no catch-up; it closes under T,
    # so 13 is a new cross; 14 stays above
    assert _minutes(sig) == [10, 13]
    assert sig.get_column("outcome").to_list() == ["refused", "refused"]  # RVOL too low


def test_price_already_above_the_pivot_waits_for_a_close_under() -> None:
    # T >= OR high + 1 tick is above every close of the opening range, so an opening-range
    # trigger is armed at 09:35; the pivot alone (negative gap) may start above
    bars = flat_bars(range(8), 101.0)
    bars += [(8, 101.0, 101.0, 99.8, 99.9, 1e3), (9, 99.9, 100.3, 99.9, 100.2, 1e3)]
    sig = _run(bars, gap_pct=-1.0)
    assert _minutes(sig) == [9] and sig.item(0, "threshold") == 100.01


def test_negative_gap_uses_the_pivot_alone() -> None:
    bars = flat_bars(range(5), 99.0, spread=4.0)  # opening range up to 103
    bars += [*flat_bars(range(5, 9), 99.5), (9, 99.6, 100.3, 99.5, 100.2, 1000.0)]
    assert _minutes(_run(bars)) == []  # T = 103.01
    sig = _run(bars, gap_pct=-0.4)
    assert _minutes(sig) == [9] and sig.item(0, "threshold") == 100.01
    assert not sig.item(0, "flag_threshold")


@pytest.mark.parametrize(("minutes", "last"), [(390, 359), (210, 179)])
def test_window_ends_30_minutes_before_the_close(minutes: int, last: int) -> None:
    for m, expected in ((last, [last]), (last + 1, [])):
        bars = [*flat_bars(range(m), 99.5), (m, 99.6, 100.5, 99.5, 100.3, 1000.0)]
        assert _minutes(_run(bars, minutes=minutes)) == expected


def test_no_signal_inside_the_opening_range() -> None:
    bars = [*flat_bars(range(4), 99.5), (4, 99.6, 100.5, 99.5, 99.6, 1000.0)]
    bars += flat_bars(range(5, 9), 99.5)
    sig = _run(bars)
    assert _minutes(sig) == []  # the cross at 09:34 lifts the opening range: T = 100.51


def test_first_trigger_wins_on_the_same_bar() -> None:
    level = s.LevelBreakout(type="level_breakout", level="pivot", after_minutes=5)
    entry = replace(noam_entry(), triggers=(level, *noam_entry().triggers))
    sig = _run(breakout_bars(volume=60_000), entry)
    assert sig.select("minute", "trigger", "trigger_type").rows() == [(10, 0, "level_breakout")]


def test_signal_in_the_last_minute_with_no_next_bar() -> None:
    sig = _run(breakout_bars(volume=60_000, next_open=None))
    assert sig.item(0, "outcome") == NOT_FILLED and sig.item(0, "next_open") is None


def test_stop_flags_follow_the_low_of_the_day() -> None:
    sig = _run(breakout_bars(volume=60_000, lod=97.5))
    assert sig.item(0, "flag_stop") and sig.item(0, "flagged")  # LOD of the 09:30 bar
    bars = breakout_bars(volume=60_000, lod=99.0)
    bars[3] = (3, 99.5, 99.9, 97.5, 99.5, 60_000)
    sig = _run(bars)
    assert sig.item(0, "stop") == 97.49 and not sig.item(0, "flagged")
    assert sig.item(0, "outcome") == FILLED


def test_trigger_and_stop_blocks_are_registered() -> None:
    load_engine_blocks()
    assert REGISTRY.get("trigger", "opening_range_breakout") is not None
    assert REGISTRY.get("initial_stop", "lod") is not None
    assert REGISTRY.get("trigger", "daily_next_open") is None


steps = st.sampled_from([-0.3, -0.1, 0.0, 0.1, 0.3])


@settings(max_examples=40, deadline=None)
@given(st.lists(steps, min_size=10, max_size=60), st.integers(6, 59))
def test_truncating_bars_after_t_changes_no_decision_before_t(moves: list[float], cut: int) -> None:
    bars: list[Bar] = []
    price = 99.6
    for m, d in enumerate(moves):
        close = price + d
        bars.append((m, price, max(price, close) + 0.05, min(price, close) - 0.05, close, 5e4))
        price = close
    full = _run(bars).filter(pl.col("minute") < cut)
    part = _run([b for b in bars if b[0] < cut])
    fill = ["next_open", "next_volume", "outcome", "fill_price"]
    assert full.drop(fill).equals(part.drop(fill))
    keep = pl.col("minute") < cut - 1
    assert full.filter(keep).equals(part.filter(keep))
