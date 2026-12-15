"""Metrics of a run (P1-13) on small hand-made trades and equity."""

from __future__ import annotations

import math
from datetime import date

import polars as pl
import pytest

from noam.research import metrics as m

D = [date(2021, 1, 4), date(2021, 1, 5), date(2021, 1, 6), date(2022, 1, 3), date(2022, 1, 4)]


def trades() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "session": [D[0], D[1], D[3]],
            "exit_session": [D[1], D[2], D[4]],
            "r": [2.0, -1.0, 0.0],
            "net": [200.0, -100.0, -5.0],
            "commissions": [4.0, 3.0, 3.0],
            "slippage": [1.0, 1.0, 0.0],
            "sa": [1.5, 1.0, None],
            "qty": [10, 20, 5],
            "entry_price": [10.1, 20.05, 30.0],
            "fill_price": [10.0, 20.0, 30.0],  # entry slippage 1 + 1 + 0
        }
    )


def equity() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "session": D,
            "equity": [10_000.0, 10_200.0, 10_100.0, 9_595.0, 10_605.0],
            "gross": [5_000.0, 0.0, 0.0, 4_797.5, 0.0],
        }
    )


def test_trade_statistics_in_r() -> None:
    s = m.trade_stats(trades())
    assert s["trades"] == 3
    assert s["win_rate"] == pytest.approx(1 / 3)  # r = 0 is neither a win nor a loss
    assert s["expectancy_r"] == pytest.approx(1 / 3)
    assert s["avg_win_r"] == 2.0 and s["avg_loss_r"] == -1.0
    assert m.profit_factor(trades()) == pytest.approx(200 / 105)
    assert m.profit_factor(trades().head(1)) == m.NO_LOSS_PROFIT_FACTOR
    assert m.profit_factor(trades().head(0)) == 0.0


def test_drawdown_and_underwater() -> None:
    values = [100.0, 110.0, 99.0, 104.5, 120.0, 108.0]
    assert m.drawdowns(values) == pytest.approx([0, 0, -0.1, -0.05, 0, -0.1])
    assert m.longest_underwater(values) == 2


def test_compute_follows_the_api_contract() -> None:
    from noam.api.schemas import EquityPoint, RegimeStats, RunHeadline, RunMetrics, YearStats

    spy = pl.DataFrame({"session": D, "close": [100.0, 101.0, 102.0, 110.0, 111.0]})
    out = m.compute(
        trades(),
        equity(),
        10_000.0,
        date(2021, 1, 1),
        date(2022, 1, 31),
        non_executions=4,
        benchmark=m.Benchmark("SPY", spy),
    )
    metrics = RunMetrics.model_validate(out["metrics"])
    assert metrics.trades == 3 and metrics.non_executions == 4
    assert metrics.trades_per_month == pytest.approx(3 / 13)
    assert metrics.max_drawdown == pytest.approx(9_595 / 10_200 - 1)
    assert metrics.max_drawdown_date == D[3]
    assert metrics.max_underwater_sessions == 2
    assert metrics.exposure == pytest.approx((0.5 + 4_797.5 / 9_595) / 5)
    assert metrics.cost_per_trade == pytest.approx((10 + 2 + 2) / 3)
    assert metrics.avg_holding_sessions == pytest.approx((2 + 2 + 2) / 3)
    days = (date(2022, 1, 31) - date(2021, 1, 1)).days
    assert metrics.cagr == pytest.approx(1.0605 ** (365.25 / days) - 1)
    assert metrics.benchmark is not None and metrics.benchmark.symbol == "SPY"
    assert metrics.benchmark.cagr == pytest.approx(1.11 ** (365.25 / days) - 1)
    years = [YearStats.model_validate(y) for y in out["by_year"]]
    assert [(y.year, y.trades) for y in years] == [(2021, 2), (2022, 1)]
    assert years[0].return_ == pytest.approx(0.01)
    assert years[1].return_ == pytest.approx(10_605 / 10_100 - 1)
    assert years[1].max_drawdown == pytest.approx(9_595 / 10_100 - 1)
    regimes = [RegimeStats.model_validate(r) for r in out["by_regime"]]
    assert [(r.size_multiplier, r.trades) for r in regimes] == [(1.5, 1), (1.0, 2)]
    points = [EquityPoint.model_validate(p) for p in out["points"]]
    assert all(p.drawdown <= 0 for p in points)
    assert points[-1].benchmark == pytest.approx(11_100.0)
    RunHeadline.model_validate(out["headline"])


def test_no_trade_gives_neutral_metrics() -> None:
    flat = equity().with_columns(pl.lit(10_000.0).alias("equity"), pl.lit(0.0).alias("gross"))
    out = m.compute(
        trades().head(0), flat, 10_000.0, date(2021, 1, 1), date(2022, 1, 31), non_executions=0
    )
    metrics = out["metrics"]
    assert metrics["trades"] == 0 and metrics["max_drawdown"] == 0.0
    assert metrics["max_drawdown_date"] is None and metrics["benchmark"] is None
    assert metrics["sharpe"] == 0.0 and not math.isnan(metrics["sortino"])
    assert out["by_regime"] == []
