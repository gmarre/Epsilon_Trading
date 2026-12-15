"""Metrics of a run (P1-13, ARCHITECTURE §6, EXE-008), pure functions over pass C outputs.

Conventions of the API contract (`noam.api.schemas.RunMetrics`): ratios as fractions,
results in R, amounts in USD, drawdowns <= 0.

- A trade is a win when r > 0, a loss when r < 0 (r = 0 is neither). The neutral band of the
  defensive levels (D76) is a rule of MM-004, not of the metrics.
- Expectancy, win rate, average win and loss: over the closed trades, in R (R_monétaire).
- Profit factor: gross gains / gross losses in USD (net of costs); `NO_LOSS_PROFIT_FACTOR`
  when no trade lost, 0 without trade.
- Equity: one value per session (pass C, close marks); no external flow in a backtest, so the
  value per share is the equity itself. Returns are daily, Sharpe and Sortino annualised with
  252 sessions and a zero rate; CAGR over the calendar days of the period.
- Exposure: mean over the sessions of gross position value / equity at the close.
- Holding: sessions from the entry session to the exit session, both included.
- Cost per trade: commissions + slippage (entry and exits) per trade, in USD.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import polars as pl

SESSIONS_PER_YEAR = 252
NO_LOSS_PROFIT_FACTOR = 999.0  # finite (JSON): every trade won or broke even


@dataclass(frozen=True)
class Benchmark:
    symbol: str
    closes: pl.DataFrame  # session, close (adjusted), over the period


def _r(trades: pl.DataFrame) -> list[float]:
    if trades.height == 0:
        return []
    return [float(x) for x in trades.get_column("r").drop_nulls().to_list()]


def trade_stats(trades: pl.DataFrame) -> dict[str, float | int | None]:
    """trades, win_rate, expectancy_r, avg_win_r, avg_loss_r (None without trade)."""
    rs = _r(trades)
    wins = [x for x in rs if x > 0]
    losses = [x for x in rs if x < 0]
    return {
        "trades": trades.height,
        "win_rate": len(wins) / len(rs) if rs else None,
        "expectancy_r": sum(rs) / len(rs) if rs else None,
        "avg_win_r": sum(wins) / len(wins) if wins else None,
        "avg_loss_r": sum(losses) / len(losses) if losses else None,
    }


def profit_factor(trades: pl.DataFrame) -> float:
    if trades.height == 0:
        return 0.0
    net = [float(x) for x in trades.get_column("net").drop_nulls().to_list()]
    gains = sum(x for x in net if x > 0)
    losses = -sum(x for x in net if x < 0)
    if losses <= 0:
        return NO_LOSS_PROFIT_FACTOR if gains > 0 else 0.0
    return gains / losses


def drawdowns(values: Sequence[float]) -> list[float]:
    """Drawdown of each point against the running peak (<= 0)."""
    out: list[float] = []
    peak = -math.inf
    for v in values:
        peak = max(peak, v)
        out.append(v / peak - 1.0 if peak > 0 else 0.0)
    return out


def longest_underwater(values: Sequence[float]) -> int:
    """Longest run of sessions below the previous peak."""
    peak = -math.inf
    run = best = 0
    for v in values:
        if v < peak:
            run += 1
            best = max(best, run)
        else:
            peak = v
            run = 0
    return best


@dataclass(frozen=True)
class Underwater:
    """A span below the previous peak, from the date of the peak."""

    start: date
    end: date  # recovery, or the last date known
    recovered: bool

    @property
    def days(self) -> int:
        return (self.end - self.start).days


def longest_underwater_span(points: Sequence[tuple[date, float]]) -> Underwater | None:
    """The longest span (calendar days) below a peak of the dated equity; None if never."""
    best: Underwater | None = None
    peak = -math.inf
    peak_date: date | None = None
    below = False
    for d, v in points:
        if v < peak:
            below = True
            continue
        if below and peak_date is not None:
            span = Underwater(peak_date, d, True)
            best = span if best is None or span.days > best.days else best
        peak, peak_date, below = v, d, False
    if below and peak_date is not None:
        span = Underwater(peak_date, points[-1][0], False)
        best = span if best is None or span.days > best.days else best
    return best


def cagr(first: float, last: float, start: date, end: date) -> float:
    days = (end - start).days
    if first <= 0 or last <= 0 or days <= 0:
        return 0.0
    return (last / first) ** (365.25 / days) - 1.0


def _returns(values: Sequence[float], capital: float) -> list[float]:
    out: list[float] = []
    previous = capital
    for v in values:
        out.append(v / previous - 1.0 if previous > 0 else 0.0)
        previous = v
    return out


def sharpe(returns: Sequence[float]) -> float:
    n = len(returns)
    if n < 2:
        return 0.0
    mean = sum(returns) / n
    var = sum((x - mean) ** 2 for x in returns) / (n - 1)
    return mean / math.sqrt(var) * math.sqrt(SESSIONS_PER_YEAR) if var > 0 else 0.0


def sortino(returns: Sequence[float]) -> float:
    n = len(returns)
    if n < 2:
        return 0.0
    mean = sum(returns) / n
    downside = math.sqrt(sum(min(x, 0.0) ** 2 for x in returns) / n)
    return mean / downside * math.sqrt(SESSIONS_PER_YEAR) if downside > 0 else 0.0


def holding_sessions(trades: pl.DataFrame, sessions: Sequence[date]) -> list[int]:
    """Sessions held by each trade (entry and exit sessions included)."""
    index = {d: i for i, d in enumerate(sessions)}
    out: list[int] = []
    for entry, exit_ in trades.select("session", "exit_session").iter_rows():
        i, j = index.get(entry), index.get(exit_)
        out.append(j - i + 1 if i is not None and j is not None else 1)
    return out


def benchmark_series(
    bench: Benchmark | None, sessions: Sequence[date], capital: float
) -> list[float]:
    """The benchmark brought to the initial capital at each session (last close known)."""
    if bench is None or bench.closes.height == 0:
        return [capital for _ in sessions]
    closes = dict(bench.closes.select("session", "close").iter_rows())
    first = next((closes[d] for d in sessions if closes.get(d)), None)
    out: list[float] = []
    last = first
    for d in sessions:
        value = closes.get(d)
        if value:
            last = value
        out.append(capital * last / first if first and last else capital)
    return out


def compute(
    trades: pl.DataFrame,
    equity: pl.DataFrame,
    capital: float,
    start: date,
    end: date,
    *,
    non_executions: int,
    benchmark: Benchmark | None = None,
) -> dict[str, Any]:
    """`metrics`, `by_year` and `by_regime` of a run (keys of the API contract), plus the
    equity points (`points`) and the headline."""
    sessions: list[date] = equity.get_column("session").to_list() if equity.height else []
    values = [float(x) for x in equity.get_column("equity").to_list()] if equity.height else []
    dd = drawdowns([capital, *values])[1:]
    stats = trade_stats(trades)
    n_months = (end.year - start.year) * 12 + end.month - start.month + 1
    worst = min(range(len(dd)), key=lambda i: dd[i]) if dd else None
    gross = [float(x) for x in equity.get_column("gross").to_list()] if equity.height else []
    exposure = (
        sum(g / v for g, v in zip(gross, values, strict=True) if v > 0) / len(values)
        if values
        else 0.0
    )
    costs = 0.0
    if trades.height:
        costs = float(trades.get_column("commissions").sum()) + float(
            trades.get_column("slippage").sum()
        )
        if "fill_price" in trades.columns:  # entry slippage: (E - fill) x shares
            slip = (pl.col("entry_price") - pl.col("fill_price")) * pl.col("qty")
            costs += float(trades.select(slip.sum().fill_null(0.0)).item())
    holding = holding_sessions(trades, sessions) if trades.height else []
    bench_values = benchmark_series(benchmark, sessions, capital)
    returns = _returns(values, capital)
    metrics = {
        "trades": trades.height,
        "trades_per_month": trades.height / n_months if n_months > 0 else 0.0,
        "expectancy_r": stats["expectancy_r"] or 0.0,
        "win_rate": stats["win_rate"] or 0.0,
        "avg_win_r": stats["avg_win_r"] or 0.0,
        "avg_loss_r": stats["avg_loss_r"] or 0.0,
        "profit_factor": profit_factor(trades),
        "cagr": cagr(capital, values[-1], start, end) if values else 0.0,
        "max_drawdown": min(dd) if dd else 0.0,
        "max_drawdown_date": sessions[worst] if worst is not None and dd[worst] < 0 else None,
        "max_underwater_sessions": longest_underwater([capital, *values]),
        "sharpe": sharpe(returns),
        "sortino": sortino(returns),
        "exposure": exposure,
        "avg_holding_sessions": sum(holding) / len(holding) if holding else 0.0,
        "cost_per_trade": costs / trades.height if trades.height else 0.0,
        "non_executions": non_executions,
        "benchmark": None
        if benchmark is None or not bench_values
        else {
            "symbol": benchmark.symbol,
            "cagr": cagr(capital, bench_values[-1], start, end),
        },
    }
    return {
        "metrics": metrics,
        "by_year": by_year(trades, sessions, values, capital),
        "by_regime": by_regime(trades),
        "points": [
            {"date": d, "equity": v, "drawdown": x, "benchmark": b}
            for d, v, x, b in zip(sessions, values, dd, bench_values, strict=True)
        ],
        "headline": {
            "trades": metrics["trades"],
            "expectancy_r": metrics["expectancy_r"],
            "profit_factor": metrics["profit_factor"],
            "cagr": metrics["cagr"],
            "max_drawdown": metrics["max_drawdown"],
        },
    }


def by_year(
    trades: pl.DataFrame, sessions: Sequence[date], values: Sequence[float], capital: float
) -> list[dict[str, Any]]:
    """Per calendar year: trades opened, win rate and expectancy, return of the equity from
    the last close of the year before, drawdown within the year (peak of the year)."""
    years = sorted({d.year for d in sessions})
    out: list[dict[str, Any]] = []
    previous = capital
    for year in years:
        idx = [i for i, d in enumerate(sessions) if d.year == year]
        vals = [values[i] for i in idx]
        part = trades.filter(pl.col("session").dt.year() == year) if trades.height else trades
        stats = trade_stats(part)
        out.append(
            {
                "year": year,
                "trades": part.height,
                "win_rate": stats["win_rate"],
                "expectancy_r": stats["expectancy_r"],
                "return": vals[-1] / previous - 1.0 if previous > 0 else 0.0,
                "max_drawdown": min(drawdowns([previous, *vals])[1:]),
            }
        )
        previous = vals[-1]
    return out


def by_regime(trades: pl.DataFrame) -> list[dict[str, Any]]:
    """Per SA multiplier at the entry (1 without SA), the highest first."""
    if trades.height == 0:
        return []
    frame = trades.with_columns(pl.col("sa").fill_null(1.0).alias("_sa"))
    out: list[dict[str, Any]] = []
    for value in sorted(set(frame.get_column("_sa").to_list()), reverse=True):
        part = frame.filter(pl.col("_sa") == value)
        stats = trade_stats(part)
        out.append(
            {
                "size_multiplier": float(value),
                "trades": part.height,
                "win_rate": stats["win_rate"],
                "expectancy_r": stats["expectancy_r"],
            }
        )
    return out
