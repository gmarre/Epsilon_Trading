"""Criteria and measures of the verdict (P1-17, D64, ADR 0029)."""

from __future__ import annotations

import dataclasses
from datetime import date

import numpy as np
import pytest

from noam.research import metrics as mx
from noam.research import random_entry as rnd
from noam.research import verdict as v
from noam.research.verdict_html import MINUS, NBSP, NNBSP, histogram, in_r, number, percent

GOOD = v.Measures(
    trades=100,
    expectancy_r=0.16,
    interval_low=0.01,
    profit_factor=1.3,
    stressed_expectancy_r=0.01,
    without_best_r=0.01,
    max_drawdown=-0.27,
    underwater=mx.Underwater(date(2020, 1, 31), date(2021, 1, 31), True),
    random_beaten=0.90,
)


def status(**changes: object) -> dict[int, str]:
    items = v.criteria(dataclasses.replace(GOOD, **changes))  # type: ignore[arg-type]
    return {c.id: c.status for c in items}


def test_the_thresholds_are_those_of_d64() -> None:
    """Fixed on 2026-12-13 before any result: this test fails if one moves."""
    assert [(c.id, c.operator, c.threshold) for c in v.criteria(GOOD)] == [
        (1, ">=", 100),
        (2, ">", 0.15),
        (3, ">", 0.0),
        (4, ">=", 1.3),
        (5, ">", 0.0),
        (6, ">", 0.0),
        (7, "<=", 0.27),
        (8, "<=", 12),
        (9, ">=", 0.90),
        (10, ">", 0.0),
    ]
    assert v.BEST_TRADES == 5 and v.STRESS[0] == 2.0 and rnd.N_DRAWS == 200


def test_every_criterion_at_its_threshold() -> None:
    assert set(status().values()) == {"met", "not_evaluated"}
    assert status()[10] == "not_evaluated"
    assert status(trades=99)[1] == "not_met"
    assert status(expectancy_r=0.15)[2] == "not_met"  # strictly above
    assert status(interval_low=0.0)[3] == "not_met"
    assert status(interval_low=None)[3] == "not_met"
    assert status(profit_factor=1.299)[4] == "not_met"
    assert status(stressed_expectancy_r=0.0)[5] == "not_met"
    assert status(without_best_r=-0.01)[6] == "not_met"
    assert status(max_drawdown=-0.2701)[7] == "not_met"
    late = mx.Underwater(date(2020, 1, 31), date(2021, 2, 1), False)
    assert status(underwater=late)[8] == "not_met"
    assert status(underwater=None)[8] == "met"  # never under water
    assert status(random_beaten=0.895)[9] == "not_met"


def test_the_outcome_needs_every_criterion() -> None:
    good = v.criteria(GOOD)
    assert v.outcome(good) == "not_evaluated"  # the test period is still to be played
    assert v.outcome([dataclasses.replace(c, status="met") for c in good]) == "met"
    assert v.outcome(v.criteria(dataclasses.replace(GOOD, trades=99))) == "not_met"


def test_bootstrap_interval_of_the_mean() -> None:
    rs = list(np.random.default_rng(1).normal(0.2, 1.0, 400))
    low, high = v.bootstrap_interval(rs, 5) or (0.0, 0.0)
    assert (low, high) == v.bootstrap_interval(rs, 5)
    mean, half = float(np.mean(rs)), 1.96 * float(np.std(rs)) / 20
    assert low == pytest.approx(mean - half, abs=0.015)
    assert high == pytest.approx(mean + half, abs=0.015)
    assert v.bootstrap_interval([1.0], 5) is None
    # trades that move together within a month widen the interval
    days = [date(2020, 1 + i % 10, 1) for i in range(200)]
    shared = [1.0 if i % 10 < 5 else -1.0 for i in range(200)]
    single = v.bootstrap_interval(shared, 5)
    monthly = v.month_bootstrap_interval(days, shared, 5)
    assert single is not None and monthly is not None
    assert monthly[1] - monthly[0] > 2 * (single[1] - single[0])


def test_small_measures() -> None:
    assert v.without_best([5.0, 4.0, 3.0, 2.0, 1.0, -1.0, -2.0]) == pytest.approx(-1.5)
    assert v.without_best([1.0, 2.0]) is None
    assert v.share_beaten(0.2, [0.1, 0.2, 0.3, 0.0]) == 0.5  # a tie is not beaten
    assert v.add_months(date(2020, 2, 29), 12) == date(2021, 2, 28)
    assert v.add_months(date(2020, 11, 30), 3) == date(2021, 2, 28)


def test_the_longest_span_under_water_is_dated() -> None:
    d = [date(2020, m, 1) for m in range(1, 13)]
    span = mx.longest_underwater_span(
        list(zip(d, [100, 110, 100, 105, 110, 120, 90, 95, 119, 118, 119, 119.5], strict=True))
    )
    assert span == mx.Underwater(d[5], d[11], False)  # never back above 120
    back = mx.longest_underwater_span(list(zip(d[:6], [100, 110, 100, 105, 110, 120], strict=True)))
    assert back == mx.Underwater(d[1], d[4], True)  # back at the peak counts as recovered
    assert mx.longest_underwater_span([(d[0], 1.0), (d[1], 2.0)]) is None


def test_french_figures_and_bins() -> None:
    assert number(-1234.5, 1) == f"{MINUS}1{NNBSP}234,5"
    assert in_r(0.1234) == f"+0,123{NBSP}R" and in_r(None) == "—"
    assert percent(0.271) == f"27,1{NBSP}%"
    svg, bins = histogram([0.01, 0.02, 0.02, 0.35, -0.2], 0.5)
    assert sum(n for _, _, n in bins) == 5
    assert bins[0][0] <= -0.2 and bins[-1][1] >= 0.5
    assert "Stratégie" in svg
