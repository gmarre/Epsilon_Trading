"""`noam funnel` (P1-08): pass A of a strategy over a period, with the D62 period lock."""

from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path

import typer
from pydantic import ValidationError

from noam.cli_support import fail
from noam.core.calendar import xnys
from noam.core.clock import SystemClock
from noam.data.ingest.runlog import human_duration, run_logger
from noam.engine.funnel import FunnelError, compile_plan
from noam.engine.pass_a import run_pass_a, stage_columns, strategy_folder, strategy_store
from noam.research.periods import LockedPeriodError, check_run_period
from noam.settings import get_settings
from noam.strategy.validate import load_strategy

UNLOCKS_FILE = "validation_unlocks.jsonl"


def _date(value: str, option: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        fail(f"{option} : date invalide « {value} » (format AAAA-MM-JJ)")


def _data_root() -> Path:
    try:
        root = get_settings().data_root
    except ValidationError as exc:
        fail(f"réglages invalides : {exc}")
    if not root.is_dir():
        fail(f"DATA_ROOT introuvable : {root}. Le disque de données est-il branché ?")
    return root


def run_funnel_command(
    reference: str, start_text: str, end_text: str, *, unlock_validation: bool
) -> None:
    start, end = _date(start_text, "--from"), _date(end_text, "--to")
    folder = strategy_folder(reference)
    loaded = load_strategy(folder)
    for issue in loaded.issues:
        typer.echo(f"{folder.name} {issue}", err=issue.level == "error")
    if not loaded.ok or loaded.strategy is None:
        fail(f"{folder.name} : stratégie invalide")
    strategy = loaded.strategy
    try:
        use = check_run_period(
            strategy.research.periods, start, end, unlock_validation=unlock_validation
        )
    except (LockedPeriodError, ValueError) as exc:
        fail(str(exc))
    try:
        plan = compile_plan(strategy)
    except FunnelError as exc:
        fail(str(exc))
    data_root = _data_root()
    clock = SystemClock()
    with run_logger("funnel", data_root / "logs", clock) as log:
        log.info(
            f"Passe A : {strategy.meta.id} v{strategy.meta.version} "
            f"(hash {loaded.content_hash[:12]}), {start} → {end}, "
            f"périodes touchées : {', '.join(use.touched) or 'aucune'}"
        )
        if use.unlocks_validation:
            log.warning("DÉVERROUILLAGE de la période de validation (--unlock-validation)")
            entry = {
                "at": clock.now().isoformat(),
                "command": "funnel",
                "strategy": strategy.meta.id,
                "version": strategy.meta.version,
                "content_hash": loaded.content_hash,
                "from": start.isoformat(),
                "to": end.isoformat(),
            }
            unlocks = data_root / "logs" / UNLOCKS_FILE
            with unlocks.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if use.counts_as_trial:
            log.info(
                "La période de test est touchée : la passe A seule ne mesure aucun gain ; "
                "le compteur d'essais est tenu par les backtests (P1-13)."
            )
        strategy_store(data_root, plan).build(xnys(), log=log.info)  # once per program set
        began = time.perf_counter()
        done = run_pass_a(data_root, loaded, plan, xnys(), start, end, use, log=log.info)
        elapsed = time.perf_counter() - began
        per = done.result.sessions
        log.info(f"Passe A terminée en {human_duration(elapsed)} ; sorties dans {done.out}")
        log.info(f"Magasin de features : {done.store_key} ; statistiques par année : stats.md")
        for column in ["universe", *stage_columns(plan)]:
            values = per.get_column(column)
            log.info(
                f"  {column:<12} médiane {values.median():>8} ; p95 "
                f"{values.quantile(0.95, 'linear'):>8.1f} ; max {values.max():>6}"
            )
        zero = per.filter(per.get_column("actionable") == 0).height
        log.info(f"  séances sans ACTIONNABLE : {zero} sur {per.height}")
