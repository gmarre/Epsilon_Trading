"""Verdict of a strategy on its training period (P1-17, D64, D67, D77, ADR 0029).

The verdict reads a finished run of `noam backtest` on the training period and adds what its
criteria need: the cost stress (pass C replayed at x 2 and x 3), the interval of the
expectancy, the result without the best trades, the random entry (200 draws). It judges the
reference profile of the run; the defensive profile is measured next to it (EXE-008).

The criteria and their thresholds are those of D64, fixed before any result: constants here,
in no strategy file, so that no run can move them. The readings D64 leaves open were fixed
in ADR 0029 before the first verdict was computed.

Outputs in the run folder: `verdict.json` (GET /runs/{id}/verdict), `verdict.html`, and
`verdict/` (trades of the stress, draws). The same run and the same seed give the same
files.
"""

from __future__ import annotations

import json
from calendar import monthrange
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import numpy as np
import polars as pl

from noam.core.calendar import TradingCalendar, xnys
from noam.core.paths import data_path
from noam.engine.pass_a import git_commit
from noam.engine.pass_b import signals_dir
from noam.engine.pass_c import build_inputs, config_of, profiles, rows_frame
from noam.engine.portfolio import Inputs, simulate
from noam.engine.signals import compile_entry
from noam.research import metrics as mx
from noam.research import random_entry as rnd
from noam.research.backtest import reusable_pass_b, write_json
from noam.research.registry import MANIFEST, PreparedRun, RunRecord
from noam.research.stress import reprice
from noam.research.verdict_html import render

Log = Callable[[str], None]
Status = Literal["met", "not_met", "not_evaluated"]

VERDICT_FILE = "verdict.json"
VERDICT_HTML = "verdict.html"
SCHEMA_VERSION = 1

# D64, fixed on 2026-12-13 before any result
MIN_TRADES = 100
MIN_EXPECTANCY_R = 0.15
MIN_PROFIT_FACTOR = 1.3
STRESS = (2.0, 3.0)  # EXE-004; the criterion reads the first one
BEST_TRADES = 5
MAX_DRAWDOWN = 0.27
MAX_UNDERWATER_MONTHS = 12
MIN_RANDOM_BEATEN = 0.90
CONFIDENCE = 0.95

BOOTSTRAP_SAMPLES = 10_000
BOOTSTRAP_STREAM, MONTH_STREAM = 2, 3  # sub-streams of the seed (1: the draws)
EPS = 1e-12


class VerdictError(ValueError):
    """The verdict cannot be computed on this run."""


# --- pure measures ------------------------------------------------------------------------


def bootstrap_interval(rs: Sequence[float], seed: int) -> tuple[float, float] | None:
    """Percentile bootstrap of the mean: trades drawn with replacement."""
    if len(rs) < 2:
        return None
    x = np.asarray(rs, dtype=np.float64)
    rng = np.random.default_rng([seed, BOOTSTRAP_STREAM])
    means = x[rng.integers(0, len(x), size=(BOOTSTRAP_SAMPLES, len(x)))].mean(axis=1)
    return _quantiles(means)


def month_bootstrap_interval(
    sessions: Sequence[date], rs: Sequence[float], seed: int
) -> tuple[float, float] | None:
    """The same with whole entry months drawn with replacement (trades of a month are not
    independent); for information."""
    sums: dict[tuple[int, int], list[float]] = {}
    for d, r in zip(sessions, rs, strict=True):
        sums.setdefault((d.year, d.month), []).append(r)
    if len(sums) < 2:
        return None
    keys = sorted(sums)
    total = np.asarray([sum(sums[k]) for k in keys], dtype=np.float64)
    count = np.asarray([len(sums[k]) for k in keys], dtype=np.float64)
    rng = np.random.default_rng([seed, MONTH_STREAM])
    picked = rng.integers(0, len(keys), size=(BOOTSTRAP_SAMPLES, len(keys)))
    return _quantiles(total[picked].sum(axis=1) / count[picked].sum(axis=1))


def _quantiles(means: Any) -> tuple[float, float]:
    tail = (1.0 - CONFIDENCE) / 2.0
    low, high = np.quantile(means, [tail, 1.0 - tail])
    return float(low), float(high)


def without_best(rs: Sequence[float], n: int = BEST_TRADES) -> float | None:
    """Mean of r without the `n` highest r; None when nothing is left."""
    rest = sorted(rs)[:-n] if n else list(rs)
    return sum(rest) / len(rest) if rest else None


def add_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def share_beaten(value: float, draws: Sequence[float]) -> float | None:
    """Share of the draws strictly under `value`."""
    return sum(1 for d in draws if d < value) / len(draws) if draws else None


# --- criteria -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Measures:
    """What the criteria read, for one profile."""

    trades: int
    expectancy_r: float | None
    interval_low: float | None
    profit_factor: float | None
    stressed_expectancy_r: float | None
    without_best_r: float | None
    max_drawdown: float  # fraction, <= 0
    underwater: mx.Underwater | None
    random_beaten: float | None


@dataclass(frozen=True)
class Criterion:
    id: int
    key: str
    label: str
    unit: str  # trades | r | ratio | fraction | months
    operator: str  # ">=", ">", "<="
    threshold: float
    value: float | None
    status: Status


def criteria(m: Measures) -> list[Criterion]:
    """The ten criteria of D64 in order. A value that cannot be measured is not met."""

    def judge(value: float | None, ok: Callable[[float], bool]) -> Status:
        return "met" if value is not None and ok(value) else "not_met"

    months = 0.0 if m.underwater is None else m.underwater.days / (365.25 / 12)
    in_time = m.underwater is None or m.underwater.end <= add_months(
        m.underwater.start, MAX_UNDERWATER_MONTHS
    )
    depth = abs(m.max_drawdown)
    return [
        Criterion(
            1, "trades", "Trades sur l'entraînement", "trades", ">=", MIN_TRADES,
            m.trades, judge(m.trades, lambda v: v >= MIN_TRADES),
        ),
        Criterion(
            2, "expectancy", "Espérance par trade", "r", ">", MIN_EXPECTANCY_R,
            m.expectancy_r, judge(m.expectancy_r, lambda v: v > MIN_EXPECTANCY_R),
        ),
        Criterion(
            3, "interval_low", "Borne basse de l'intervalle à 95 % de l'espérance", "r", ">",
            0.0, m.interval_low, judge(m.interval_low, lambda v: v > 0.0),
        ),
        Criterion(
            4, "profit_factor", "Profit factor", "ratio", ">=", MIN_PROFIT_FACTOR,
            m.profit_factor, judge(m.profit_factor, lambda v: v >= MIN_PROFIT_FACTOR),
        ),
        Criterion(
            5, "costs_x2", "Espérance avec les coûts doublés", "r", ">", 0.0,
            m.stressed_expectancy_r, judge(m.stressed_expectancy_r, lambda v: v > 0.0),
        ),
        Criterion(
            6, "without_best", f"Espérance sans les {BEST_TRADES} meilleurs trades", "r", ">",
            0.0, m.without_best_r, judge(m.without_best_r, lambda v: v > 0.0),
        ),
        Criterion(
            7, "max_drawdown", "Drawdown maximal", "fraction", "<=", MAX_DRAWDOWN,
            depth, judge(depth, lambda v: v <= MAX_DRAWDOWN + EPS),
        ),
        Criterion(
            8, "underwater", "Durée maximale sous l'eau", "months", "<=",
            MAX_UNDERWATER_MONTHS, months, "met" if in_time else "not_met",
        ),
        Criterion(
            9, "random_entry", "Part des tirages au hasard battus", "fraction", ">=",
            MIN_RANDOM_BEATEN, m.random_beaten,
            judge(m.random_beaten, lambda v: v >= MIN_RANDOM_BEATEN - EPS),
        ),
        Criterion(
            10, "test_expectancy", "Espérance sur la période de test", "r", ">", 0.0,
            None, "not_evaluated",
        ),
    ]  # fmt: skip


def outcome(items: Sequence[Criterion]) -> Status:
    """Every criterion must be met (D64); `not_evaluated` while only the test is missing."""
    if any(c.status == "not_met" for c in items):
        return "not_met"
    return "not_evaluated" if any(c.status == "not_evaluated" for c in items) else "met"


# --- a profile at a cost level --------------------------------------------------------------


@dataclass(frozen=True)
class Replay:
    trades: pl.DataFrame
    fills: pl.DataFrame
    equity: pl.DataFrame
    shadows: int

    @property
    def rs(self) -> list[float]:
        if self.trades.height == 0:
            return []
        return [float(x) for x in self.trades.get_column("r").drop_nulls().to_list()]

    @property
    def expectancy(self) -> float | None:
        rs = self.rs
        return sum(rs) / len(rs) if rs else None


def _replay(
    inputs: Inputs, strategy: Any, capital: float, multiplier: float, calendar: TradingCalendar
) -> Replay:
    result = simulate(inputs, config_of(strategy, capital, multiplier), calendar)
    return Replay(
        rows_frame(result.trades),
        rows_frame(result.fills),
        rows_frame(result.equity),
        len(result.shadows),
    )


def _underwater(replay: Replay, capital: float, start: date) -> mx.Underwater | None:
    points = [(start, capital)]
    if replay.equity.height:
        points += [(d, float(v)) for d, v in replay.equity.select("session", "equity").iter_rows()]
    return mx.longest_underwater_span(points)


def _measures(
    base: Replay, stressed: Replay, capital: float, start: date, seed: int, beaten: float | None
) -> Measures:
    rs = base.rs
    values = [capital]
    if base.equity.height:
        values += [float(v) for v in base.equity.get_column("equity").to_list()]
    interval = bootstrap_interval(rs, seed)
    return Measures(
        trades=base.trades.height,
        expectancy_r=base.expectancy,
        interval_low=None if interval is None else interval[0],
        profit_factor=mx.profit_factor(base.trades) if base.trades.height else None,
        stressed_expectancy_r=stressed.expectancy,
        without_best_r=without_best(rs),
        max_drawdown=min(mx.drawdowns(values)),
        underwater=_underwater(base, capital, start),
        random_beaten=beaten,
    )


def _interval(pair: tuple[float, float] | None) -> dict[str, float] | None:
    return None if pair is None else {"low": pair[0], "high": pair[1]}


def _span(value: mx.Underwater | None) -> dict[str, Any] | None:
    return (
        None
        if value is None
        else {
            "start": value.start,
            "end": value.end,
            "recovered": value.recovered,
            "days": value.days,
        }
    )


def _draws_summary(draws: Sequence[rnd.Draw], value: float | None) -> dict[str, Any]:
    es = [d.expectancy_r for d in draws]
    q = [float(v) for v in np.quantile(np.asarray(es), [0.05, 0.25, 0.5, 0.75, 0.9, 0.95])]
    return {
        "draws": len(draws),
        "beaten": None if value is None else share_beaten(value, es),
        "mean_expectancy_r": float(np.mean(es)),
        "quantiles_r": dict(zip(("p5", "p25", "p50", "p75", "p90", "p95"), q, strict=True)),
        "median_trades": float(np.median([d.trades for d in draws])),
        "median_entries": float(np.median([d.entries for d in draws])),
        "expectancies_r": es,
    }


# --- the verdict --------------------------------------------------------------------------


def check_run(record: RunRecord, prepared: PreparedRun) -> None:
    """The verdict reads a complete fast run on the training period only."""
    if record.status != "succeeded":
        raise VerdictError(f"run {record.id} : statut {record.status}, un run terminé est attendu")
    if record.engine_mode != "fast":
        raise VerdictError(f"run {record.id} : moteur fast attendu (passe B en fichiers)")
    if record.cost_multiplier != 1.0:
        raise VerdictError(f"run {record.id} : le verdict part d'un run aux coûts normaux")
    if tuple(prepared.use.touched) != ("train",):
        raise VerdictError(
            f"run {record.id} : le verdict se calcule sur l'entraînement seulement "
            f"(périodes touchées : {', '.join(prepared.use.touched) or 'aucune'})"
        )


def compute_verdict(
    data_root: Path,
    prepared: PreparedRun,
    record: RunRecord,
    *,
    calendar: TradingCalendar | None = None,
    draws: int = rnd.N_DRAWS,
    log: Log = print,
) -> dict[str, Any]:
    """Compute the verdict of a run and write its files; the content of `verdict.json`."""
    check_run(record, prepared)
    calendar = calendar or xnys()
    strategy, loaded = prepared.strategy, prepared.loaded
    start, end, capital, seed = record.start, record.end, record.capital, record.seed
    folder = signals_dir(data_root, loaded, start, end)
    manifest = folder / "manifest.json"
    if (
        not manifest.is_file()
        or json.loads(manifest.read_text(encoding="utf-8"))["git_commit"] != record.git_commit
    ):
        raise VerdictError(
            f"la passe B du run {record.id} a été recalculée ou supprimée ({folder}) : "
            "relancer `noam backtest`"
        )
    plan = profiles(strategy)
    inputs = build_inputs(
        folder, data_root, strategy, config_of(plan[0].strategy, capital), calendar, start, end
    )
    details = record.folder / "verdict"
    details.mkdir(parents=True, exist_ok=True)

    # profiles at x 1 (checked against the run), x 2 and x 3
    replays: dict[tuple[str, float], Replay] = {}
    for p in plan:
        for m in (1.0, *STRESS):
            replays[(p.name, m)] = _replay(inputs, p.strategy, capital, m, calendar)
    reference = plan[0]
    base = replays[(reference.name, 1.0)]
    stored = pl.read_parquet(record.folder / "trades.parquet")
    if not base.trades.equals(stored):
        raise VerdictError(
            f"les trades rejoués diffèrent de ceux du run {record.id} : relancer `noam backtest`"
        )
    if not base.rs:
        raise VerdictError(f"run {record.id} : aucun trade, pas de verdict")
    stress = [
        {
            "multiplier": m,
            **_stress_row(replays[(reference.name, m)]),
            "same_trades": _same_trades(base, config_of(reference.strategy, capital, m)),
            "companion": _stress_row(replays[(plan[1].name, m)]) if len(plan) > 1 else None,
        }
        for m in (1.0, *STRESS)
    ]
    for m in STRESS:
        replays[(reference.name, m)].trades.write_parquet(details / f"trades_x{m:g}.parquet")
    log("Stress des coûts : passe C rejouée à ×2 et ×3")  # noqa: RUF001

    # random entry (D67)
    k = rnd.stop_distance_atr(base.trades, pl.read_parquet(folder / "signals.parquet"))
    cache = rnd.random_dir(data_root, loaded, start, end, k)
    if reusable_pass_b(cache, data_root):
        log(f"Chemins de l'entrée au hasard réutilisés : {cache}")
    else:
        log(f"Chemins de l'entrée au hasard (k = {k:.3f} ATR14) : calcul")
        rnd.build_random_paths(
            data_root, loaded, prepared.plan, compile_entry(strategy, prepared.plan), calendar,
            start, end, prepared.use, k, cache, log=log,
        )  # fmt: skip
    funnel_run = data_path(
        data_root, json.loads(manifest.read_text(encoding="utf-8"))["funnel_run"]
    )
    length = rnd.validity(strategy)
    windows = rnd.candidate_windows(
        pl.read_parquet(funnel_run / "funnel_log.parquet"),
        calendar.sessions_in_range(start, end),
        length,
    )
    config = config_of(reference.strategy, capital)
    random_inputs = build_inputs(cache, data_root, strategy, config, calendar, start, end)
    random = rnd.run_draws(
        random_inputs, windows, length, config, calendar, seed=seed, draws=draws, log=log
    )
    trigger = rnd.run_draws(
        inputs, windows, length, config, calendar, seed=seed, draws=draws, log=log,
        label="Premier déclenchement du jour tiré (information)",
    )  # fmt: skip
    pl.DataFrame([asdict(d) for d in random]).write_parquet(details / "random_entry.parquet")
    pl.DataFrame([asdict(d) for d in trigger]).write_parquet(details / "random_trigger.parquet")

    beaten = share_beaten(base.expectancy or 0.0, [d.expectancy_r for d in random])
    measures = _measures(base, replays[(reference.name, STRESS[0])], capital, start, seed, beaten)
    items = criteria(measures)
    companion: dict[str, Any] | None = None
    companion_items: list[Criterion] = []
    if len(plan) > 1:
        other = replays[(plan[1].name, 1.0)]
        other_measures = _measures(
            other, replays[(plan[1].name, STRESS[0])], capital, start, seed, None
        )
        companion_items = criteria(other_measures)
        companion = {
            "profile": plan[1].name,
            "metrics": _stored_metrics(record.folder / "metrics_defensive.json"),
            "interval": _interval(bootstrap_interval(other.rs, seed)),
            "underwater": _span(other_measures.underwater),
            "shadow_trades": other.shadows,
            "sessions_by_level": _levels(other.equity),
        }
    results = json.loads((record.folder / "metrics.json").read_text(encoding="utf-8"))
    best = sorted(base.rs, reverse=True)[:BEST_TRADES]
    total_windows = int(windows.get_column("window").max() or 0) + 1 if windows.height else 0  # pyright: ignore[reportArgumentType, reportOperatorIssue]
    verdict: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "run_id": str(record.id),
        "outcome": outcome(items),
        "strategy": {
            "id": strategy.meta.id,
            "name": strategy.meta.name,
            "version": strategy.meta.version,
            "hash": loaded.content_hash,
        },
        "period": {"start": start, "end": end},
        "capital": capital,
        "profile": reference.name,
        "seed": seed,
        "git_commit": git_commit(),
        "data_version": record.data_version,
        "criteria": [
            {
                **asdict(c),
                "companion_value": companion_items[i].value
                if companion_items and c.key != "random_entry"
                else None,
            }
            for i, c in enumerate(items)
        ],
        "metrics": results["metrics"],
        "by_year": results["by_year"],
        "by_regime": results["by_regime"],
        "interval": {
            "level": CONFIDENCE,
            "samples": BOOTSTRAP_SAMPLES,
            "by_trade": _interval(bootstrap_interval(base.rs, seed)),
            "by_month": _interval(
                month_bootstrap_interval(base.trades.get_column("session").to_list(), base.rs, seed)
            ),
        },
        "without_best": {
            "removed": BEST_TRADES,
            "removed_r": best,
            "expectancy_r": measures.without_best_r,
        },
        "underwater": _span(measures.underwater),
        "stress": stress,
        "random_entry": {
            "k_atr": k,
            "valid_sessions": length,
            "windows": total_windows,
            "possible_entries": len(random_inputs.candidates),
            "random_open": _draws_summary(random, base.expectancy),
            "first_trigger": _draws_summary(trigger, base.expectancy),
        },
        "companion": companion,
    }
    write_json(record.folder / VERDICT_FILE, verdict)
    _add_outputs(record.folder / MANIFEST, cache, data_root)
    write_report(record.folder)
    return verdict


def write_report(folder: Path) -> Path:
    """`verdict.html` from the files of the run (nothing is computed again)."""
    source = folder / VERDICT_FILE
    if not source.is_file():
        raise VerdictError(f"{source} absent : lancer `noam verdict` sans --html-only")
    verdict = json.loads(source.read_text(encoding="utf-8"))
    points = json.loads((folder / "equity.json").read_text(encoding="utf-8"))["points"]
    out = folder / VERDICT_HTML
    out.write_text(render(verdict, points), encoding="utf-8", newline="\n")
    return out


def _add_outputs(path: Path, cache: Path, data_root: Path) -> None:
    if not path.is_file():
        return
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest.setdefault("outputs", {}).update(
        {
            "verdict": VERDICT_FILE,
            "verdict_report": VERDICT_HTML,
            "random_entry": cache.relative_to(data_root).as_posix(),
        }
    )
    write_json(path, manifest)


def _stress_row(replay: Replay) -> dict[str, Any]:
    return {
        "trades": replay.trades.height,
        "expectancy_r": replay.expectancy,
        "profit_factor": mx.profit_factor(replay.trades) if replay.trades.height else None,
    }


def _same_trades(base: Replay, config: Any) -> dict[str, Any]:
    priced = reprice(base.trades, base.fills, config)
    rs = [float(x) for x in priced.get_column("r").drop_nulls().to_list()]
    return {
        "trades": priced.height,
        "expectancy_r": sum(rs) / len(rs) if rs else None,
        "profit_factor": mx.profit_factor(priced) if priced.height else None,
    }


def _levels(equity: pl.DataFrame) -> dict[str, int]:
    if equity.height == 0:
        return {}
    per = equity.group_by("level").agg(pl.len().alias("n")).sort("level")
    return {str(k): int(n) for k, n in per.iter_rows()}


def _stored_metrics(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))["metrics"]
