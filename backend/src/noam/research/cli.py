"""`noam backtest` and `noam runs` (P1-13) on the run registry (ADR 0019, ADR 0028).

The console shows counts and the place of the results, never a result itself: the metrics
are in the run folder (`metrics.json`, `report.html`), read in the application.
"""

from __future__ import annotations

import traceback
from pathlib import Path

import typer

from noam.cli_support import fail
from noam.core.clock import SystemClock
from noam.data.ingest.runlog import human_duration, run_logger
from noam.engine.cli import _data_root, _date  # pyright: ignore[reportPrivateUsage]
from noam.engine.pass_a import strategy_folder
from noam.engine.pass_c import PassBMissing, PortfolioError
from noam.engine.path_book import EarningsMissing
from noam.research.backtest import run_backtest
from noam.research.registry import (
    EngineMode,
    Registry,
    RunRefused,
    RunRequest,
    default_db_url,
    open_engine,
)
from noam.research.verdict import VerdictError, compute_verdict, write_report
from noam.settings import get_settings
from noam.strategy.validate import load_strategy


def open_registry(data_root: Path) -> Registry:
    url = get_settings().db_url or default_db_url(data_root)
    return Registry(open_engine(url), data_root, SystemClock())


def run_backtest_command(
    reference: str,
    start_text: str,
    end_text: str,
    *,
    capital: float | None,
    cost_multiplier: float = 1.0,
    engine: str,
    seed: int | None,
    unlock_validation: bool,
) -> None:
    if engine not in ("fast", "reference"):
        fail("--engine : fast ou reference")
    mode: EngineMode = "reference" if engine == "reference" else "fast"
    start, end = _date(start_text, "--from"), _date(end_text, "--to")
    data_root = _data_root()
    folder = strategy_folder(reference)
    loaded = load_strategy(folder)
    if loaded.strategy is None:
        fail(f"{folder.name} : stratégie invalide")
    amount = capital if capital is not None else float(loaded.strategy.research.initial_capital_usd)
    registry = open_registry(data_root)
    request = RunRequest(
        strategy_folder=folder,
        start=start,
        end=end,
        capital=amount,
        cost_multiplier=cost_multiplier,
        engine_mode=mode,
        unlock_validation=unlock_validation,
        seed=seed,
    )
    clock = SystemClock()
    with run_logger("backtest", data_root / "logs", clock) as log:
        try:
            prepared = registry.prepare(request, produces_results=True)
        except RunRefused as exc:
            fail(str(exc))
        for warning in prepared.warnings:
            log.warning(warning)
        record = registry.register(prepared, command="backtest", warn=log.warning)
        s = prepared.strategy
        log.info(
            f"Run {record.id} : {s.meta.id} v{s.meta.version} (hash "
            f"{prepared.loaded.content_hash[:12]}), {start} → {end}, {amount:g} USD, moteur "
            f"{mode}, périodes touchées : {', '.join(prepared.use.touched) or 'aucune'}"
        )
        if prepared.would_count_as_trial:
            log.info(
                "La période de test est touchée : ce run comptera comme essai "
                f"({prepared.trials_used + 1} sur {s.research.max_trials}, "
                f"famille {prepared.family})"
            )
        registry.update(record.id, status="running")
        try:
            done = run_backtest(data_root, prepared, record, log=log.info)
        except (RunRefused, PassBMissing, EarningsMissing, PortfolioError) as exc:
            registry.finish(record.id, "failed", error=str(exc))
            fail(str(exc))
        except Exception as exc:
            registry.finish(record.id, "failed", error=f"{exc}\n{traceback.format_exc()}")
            raise
        final = registry.finish(
            record.id, "succeeded", headline=done.headline, outputs=done.outputs
        )
        log.info(
            f"Run {record.id} terminé en {human_duration(done.seconds)} : {done.trades} trades, "
            f"{done.refused} refus sur {done.decisions} décisions, {done.flagged} trades marqués "
            f"D63"
            + (
                f" ; profil défensif (comparaison) : {done.companion_trades} trades"
                if done.companion_trades is not None
                else ""
            )
        )
        log.info(
            f"Essai : {'oui' if final.counts_as_trial else 'non'} ; essais de la famille "
            f"{final.family} : {final.family_trial_count}"
        )
        log.info(f"Résultats (métriques, rapport) : {record.folder}")


def run_verdict_command(run_id: int, *, html_only: bool) -> None:
    """Verdict of a finished run of the training period (P1-17, D64)."""
    data_root = _data_root()
    registry = open_registry(data_root)
    record = registry.get(run_id)
    if record is None:
        fail(f"run {run_id} introuvable")
    with run_logger("verdict", data_root / "logs", SystemClock()) as log:
        try:
            if html_only:
                log.info(f"Rapport : {write_report(record.folder)}")
                return
            prepared = registry.reload(record)
            log.info(
                f"Verdict du run {record.id} : {record.strategy_id} v{record.strategy_version}, "
                f"{record.start} → {record.end}, {record.capital:g} USD, graine {record.seed}"
            )
            result = compute_verdict(data_root, prepared, record, log=log.info)
        except (VerdictError, RunRefused, PortfolioError, EarningsMissing) as exc:
            fail(str(exc))
        judged = [c for c in result["criteria"] if c["status"] != "not_evaluated"]
        log.info(f"Verdict calculé : {len(judged)} critères évalués sur {len(result['criteria'])}")
        log.info(f"Résultats (verdict.json, verdict.html) : {record.folder}")


def run_runs_command() -> None:
    """The runs of the registry, most recent first (no result shown)."""
    registry = open_registry(_data_root())
    records = registry.list()
    if not records:
        typer.echo("Aucun run enregistré.")
        return
    for r in records:
        typer.echo(
            f"{r.id:>5}  {r.status:<9}  {r.strategy_id} v{r.strategy_version}  "
            f"{r.start} → {r.end}  {r.capital:g} USD  {r.engine_mode:<9}  "
            f"essai : {'oui' if r.counts_as_trial else 'non'} "
            f"(famille {r.family} : {r.family_trial_count})"
        )
