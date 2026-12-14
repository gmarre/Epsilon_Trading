"""SPEC v1.1 verification cases of the entry (P1-09): V01, V04, V05, V19, V28.

Noam's entry section as written in strategies/noam_breakout_long (D68): T = max(OR high,
pivot) + 1 tick from 09:35, filters ENT-004, ENT-002, ENT-003, stop LOD - 1 tick, limit
T + min(0.1 % T, 0.10 D) (EXE-003).
"""

from __future__ import annotations

from typing import Any

import polars as pl
import pytest

from fixtures.session_factory import breakout_bars, candidates, noam_entry, state_of
from noam.engine.signals import FILLED, NOT_FILLED, REFUSED, session_signals
from noam.strategy.blocks.orders import entry_order, fills


def _signals(bars: Any, **cand: Any) -> pl.DataFrame:
    state = state_of({"AAA": bars}, {"AAA": 99.5})
    return session_signals(candidates(cand), state, noam_entry(), session_minutes=390)


def test_v01_no_entry_before_0935() -> None:
    # the price crosses the pivot at 09:32 and stays above: the OR high becomes T, and the
    # first signal is the new cross after 09:35, never during the opening range
    bars = [(0, 99.5, 99.8, 99.0, 99.6, 1e5), (1, 99.6, 99.9, 99.5, 99.8, 1e5)]
    bars += [(2, 99.8, 100.6, 99.8, 100.5, 1e5), (3, 100.5, 100.8, 100.4, 100.6, 1e5)]
    bars += [(4, 100.6, 100.7, 100.3, 100.4, 1e5), (5, 100.4, 100.5, 100.2, 100.3, 1e5)]
    bars += [(6, 100.3, 100.9, 100.3, 100.85, 1e5), (7, 100.85, 101.0, 100.8, 100.9, 1e5)]
    sig = _signals(bars)
    assert sig.get_column("minute").to_list() == [6]
    assert sig.item(0, "threshold") == pytest.approx(100.81)  # OR high 100.80 + 1 tick
    assert sig.item(0, "trigger_type") == "opening_range_breakout"


@pytest.mark.parametrize(("lod", "passes"), [(97.02, True), (97.01, False)])
def test_v04_distance_to_stop_at_most_060_atr(lod: float, passes: bool) -> None:
    # ATR14 of D-1 = 5: a distance of 3.00 passes, 3.01 fails (ENT-003)
    sig = _signals(breakout_bars(lod=lod, volume=60_000))
    assert sig.item(0, "threshold") == pytest.approx(100.01)
    assert sig.item(0, "stop") == pytest.approx(lod - 0.01)
    assert sig.item(0, "distance") == pytest.approx(100.01 - lod + 0.01)
    assert sig.item(0, "f:ENT-003") == ("TRUE" if passes else "FALSE")
    assert sig.item(0, "accepted") is passes


@pytest.mark.parametrize(
    ("cap", "status", "reason"),
    [(5e9, "FALSE", None), (10e9, "TRUE", None), (None, "FALSE", "cap_unknown")],
)
def test_v05_rvol_filter_by_capitalisation(
    cap: float | None, status: str, reason: str | None
) -> None:
    # 10 minutes after the open with RVOL 40 %: fails under 10 bn, not applicable at 10 bn,
    # applied when the capitalisation is unknown: FALSE with its own reason, never UNKNOWN (D69)
    sig = _signals(breakout_bars(signal_minute=10, volume=40_000), **{"D1.MKT_CAP": cap})
    assert sig.item(0, "minute") == 10
    assert sig.item(0, "rvol_day") == pytest.approx(40.0)
    assert sig.item(0, "f:ENT-002") == status
    assert sig.item(0, "r:ENT-002") == reason
    assert sig.item(0, "accepted") is (status == "TRUE")


def test_v05_unknown_capitalisation_with_enough_volume() -> None:
    sig = _signals(breakout_bars(signal_minute=10, volume=41_000))
    assert sig.item(0, "f:ENT-002") == "TRUE"
    assert sig.item(0, "r:ENT-002") is None


def test_v19_limit_band_blocks_a_far_open() -> None:
    order = entry_order("long", 100.0, 97.0, noam_entry().band)
    assert order.limit is not None
    assert order.limit == pytest.approx(100.10)  # min(0.1 % x 100, 0.10 x 3)
    assert not fills("long", order.limit, 100.20)
    assert fills("long", order.limit, 100.10)


@pytest.mark.parametrize(("next_open", "outcome"), [(100.20, NOT_FILLED), (100.10, FILLED)])
def test_v19_in_a_session(next_open: float, outcome: str) -> None:
    # pivot 99.99: T = 100.00; LOD 97.01: stop 97.00, D = 3; limit 100.10
    sig = _signals(breakout_bars(lod=97.01, volume=60_000, next_open=next_open), pivot=99.99)
    assert sig.item(0, "threshold") == pytest.approx(100.0)
    assert sig.item(0, "accepted")
    assert sig.item(0, "limit") == pytest.approx(100.10)
    assert sig.item(0, "outcome") == outcome
    assert sig.item(0, "fill_price") == (next_open if outcome == FILLED else None)


@pytest.mark.parametrize(("cumulated", "admitted"), [(300_000, False), (450_000, True)])
@pytest.mark.parametrize("cap", [5e9, None])
def test_v28_rvol_at_0940(cumulated: float, admitted: bool, cap: float | None) -> None:
    # AVGV_RTH50 = 1 M; at 09:40 (10 minutes) the threshold is 40 %
    bars = breakout_bars(signal_minute=10, volume=cumulated / 10)
    sig = _signals(bars, **{"D1.MKT_CAP": cap})
    assert sig.item(0, "rvol_day") == pytest.approx(cumulated / 1e4)
    assert sig.item(0, "f:ENT-002") == ("TRUE" if admitted else "FALSE")  # D69
    assert sig.item(0, "outcome") == (FILLED if admitted else REFUSED)
