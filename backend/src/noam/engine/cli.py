"""`noam funnel` (P1-08, pass A), `noam signals` (P1-09, P1-10, pass B), `noam portfolio`
(P1-11, pass C) and `noam reference` (P1-12, equivalence of the reference mode) over a period,
with the D62 period lock."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl
import typer
from pydantic import ValidationError

from noam.cli_support import fail
from noam.core.calendar import xnys
from noam.core.clock import Clock, SystemClock
from noam.data.ingest.runlog import human_duration, run_logger
from noam.engine.funnel import FunnelError, FunnelPlan, compile_plan
from noam.engine.pass_a import run_pass_a, stage_columns, strategy_folder, strategy_store
from noam.engine.pass_b import ACTIONABLE, GHOST, run_pass_b
from noam.engine.pass_c import PassBMissing, PortfolioError, run_pass_c
from noam.engine.path_book import EarningsMissing
from noam.engine.signals import FILLED, EntryError, compile_entry
from noam.research.periods import LockedPeriodError, PeriodUse, check_run_period
from noam.settings import get_settings
from noam.strategy.blocks.orders import BandError
from noam.strategy.schema import Strategy
from noam.strategy.validate import Loaded, load_strategy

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


@dataclass(frozen=True)
class Prepared:
    loaded: Loaded
    strategy: Strategy
    use: PeriodUse
    plan: FunnelPlan
    start: date
    end: date
    data_root: Path


def _prepare(reference: str, start_text: str, end_text: str, unlock_validation: bool) -> Prepared:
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
    return Prepared(loaded, strategy, use, plan, start, end, _data_root())


def _record_unlock(p: Prepared, command: str, clock: Clock, warn: Callable[[str], None]) -> None:
    if not p.use.unlocks_validation:
        return
    warn("DÉVERROUILLAGE de la période de validation (--unlock-validation)")
    entry = {
        "at": clock.now().isoformat(),
        "command": command,
        "strategy": p.strategy.meta.id,
        "version": p.strategy.meta.version,
        "content_hash": p.loaded.content_hash,
        "from": p.start.isoformat(),
        "to": p.end.isoformat(),
    }
    unlocks = p.data_root / "logs" / UNLOCKS_FILE
    with unlocks.open("a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def run_funnel_command(
    reference: str, start_text: str, end_text: str, *, unlock_validation: bool
) -> None:
    p = _prepare(reference, start_text, end_text, unlock_validation)
    loaded, strategy, use, plan, start, end, data_root = (
        p.loaded, p.strategy, p.use, p.plan, p.start, p.end, p.data_root
    )  # fmt: skip
    clock = SystemClock()
    with run_logger("funnel", data_root / "logs", clock) as log:
        log.info(
            f"Passe A : {strategy.meta.id} v{strategy.meta.version} "
            f"(hash {loaded.content_hash[:12]}), {start} → {end}, "
            f"périodes touchées : {', '.join(use.touched) or 'aucune'}"
        )
        _record_unlock(p, "funnel", clock, log.warning)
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


def run_signals_command(
    reference: str, start_text: str, end_text: str, *, unlock_validation: bool, ghosts: bool
) -> None:
    p = _prepare(reference, start_text, end_text, unlock_validation)
    try:
        entry = compile_entry(p.strategy, p.plan)
    except (EntryError, BandError) as exc:
        fail(str(exc))
    clock = SystemClock()
    with run_logger("signals", p.data_root / "logs", clock) as log:
        log.info(
            f"Passe B (signaux d'entrée) : {p.strategy.meta.id} v{p.strategy.meta.version} "
            f"(hash {p.loaded.content_hash[:12]}), {p.start} → {p.end}, "
            f"fantômes : {'oui' if ghosts else 'non'}, "
            f"périodes touchées : {', '.join(p.use.touched) or 'aucune'}"
        )
        _record_unlock(p, "signals", clock, log.warning)
        if p.use.counts_as_trial:
            log.info(
                "La période de test est touchée : les signaux seuls ne mesurent aucun gain ; "
                "le compteur d'essais est tenu par les backtests (P1-13)."
            )
        began = time.perf_counter()
        strategy_store(p.data_root, p.plan).build(xnys(), log=log.info)  # once per program set
        store_s = time.perf_counter() - began
        began = time.perf_counter()
        try:
            done = run_pass_b(
                p.data_root, p.loaded, p.plan, entry, xnys(), p.start, p.end, p.use,
                ghosts=ghosts, log=log.info,
            )  # fmt: skip
        except EarningsMissing as exc:
            fail(str(exc))
        elapsed = time.perf_counter() - began
        log.info(f"Magasin de features : {human_duration(store_s)} (construit une fois)")
        log.info(f"Passe B terminée en {human_duration(elapsed)} ; sorties dans {done.out}")
        for name, seconds in done.timing.items():
            log.info(f"  {name:<12} {human_duration(seconds)}")
        sig = done.signals
        if sig.height:
            act = sig.filter(pl.col("kind") == ACTIONABLE)
            filled = act.filter(pl.col("outcome") == FILLED)
            log.info(
                f"  ACTIONNABLES : {act.height} signaux, "
                f"{act.filter(pl.col('accepted')).height} acceptés, {filled.height} exécutés"
                f" ({filled.filter(pl.col('flagged')).height} marqués D63)"
            )
            if ghosts:
                ghost = sig.filter(pl.col("kind") == GHOST)
                log.info(
                    f"  fantômes : {ghost.height} signaux, "
                    f"{ghost.filter(pl.col('outcome') == FILLED).height} exécutés"
                )
        if done.paths.height:
            per = done.paths.group_by("layout").agg(pl.len()).sort("layout").iter_rows()
            log.info("  chemins : " + ", ".join(f"{n} ({layout})" for layout, n in per))
        log.info("Détail par année, par filtre et par type de sortie : stats.md")


def run_portfolio_command(
    reference: str,
    start_text: str,
    end_text: str,
    capitals: list[float],
    *,
    unlock_validation: bool,
) -> None:
    p = _prepare(reference, start_text, end_text, unlock_validation)
    amounts = capitals or [float(p.strategy.research.initial_capital_usd)]
    if any(c <= 0 for c in amounts):
        fail("--capital : montant strictement positif attendu")
    clock = SystemClock()
    with run_logger("portfolio", p.data_root / "logs", clock) as log:
        log.info(
            f"Passe C (portefeuille) : {p.strategy.meta.id} v{p.strategy.meta.version} "
            f"(hash {p.loaded.content_hash[:12]}), {p.start} → {p.end}, capital : "
            + ", ".join(f"{c:g} USD" for c in amounts)
            + f", périodes touchées : {', '.join(p.use.touched) or 'aucune'}"
        )
        _record_unlock(p, "portfolio", clock, log.warning)
        if p.use.counts_as_trial:
            log.info(
                "La période de test est touchée : le compteur d'essais est tenu par les "
                "backtests enregistrés (P1-13)."
            )
        for capital in amounts:
            try:
                done = run_pass_c(
                    p.data_root, p.loaded, xnys(), p.start, p.end, p.use, capital, log=log.info
                )
            except (PassBMissing, EarningsMissing, PortfolioError) as exc:
                fail(str(exc))
            decisions = done.decisions
            refused = (
                decisions.filter(pl.col("motive").is_not_null()).height if decisions.height else 0
            )
            log.info(
                f"  {capital:g} USD : {decisions.height} signaux exécutés en passe B, "
                f"{done.trades.height} trades, {refused} refus (détail : stats.md)"
            )
            if done.companion is not None:
                log.info(
                    f"  profil défensif (comparaison, D77) : {done.companion.trades.height} "
                    f"trades, sorties dans {done.companion.out}"
                )


def run_reference_command(
    reference: str,
    start_text: str,
    end_text: str,
    capital: float | None,
    n_instruments: int,
    instruments: list[str],
    *,
    unlock_validation: bool,
) -> None:
    from noam.engine.equivalence import run_equivalence

    p = _prepare(reference, start_text, end_text, unlock_validation)
    try:
        entry = compile_entry(p.strategy, p.plan)
    except (EntryError, BandError) as exc:
        fail(str(exc))
    amount = capital if capital is not None else float(p.strategy.research.initial_capital_usd)
    if amount <= 0 or n_instruments <= 0:
        fail("--capital et --tickers : valeurs strictement positives attendues")
    clock = SystemClock()
    with run_logger("reference", p.data_root / "logs", clock) as log:
        log.info(
            f"Mode de référence (P1-12) : {p.strategy.meta.id} v{p.strategy.meta.version} "
            f"(hash {p.loaded.content_hash[:12]}), {p.start} → {p.end}, {amount:g} USD, "
            f"périodes touchées : {', '.join(p.use.touched) or 'aucune'}"
        )
        _record_unlock(p, "reference", clock, log.warning)
        strategy_store(p.data_root, p.plan).build(xnys(), log=log.info)
        try:
            done = run_equivalence(
                p.data_root, p.loaded, p.plan, entry, xnys(), p.start, p.end, p.use, amount,
                n_instruments=n_instruments, instruments=instruments or None, log=log.info,
            )  # fmt: skip
        except (EarningsMissing, PortfolioError) as exc:
            fail(str(exc))
        for row in done.rows:
            log.info(
                f"  {row['profile']} : {row['trades_bc']} trades (B+C), {row['trades_ref']} "
                f"(référence), équivalents : {'oui' if row['equivalent'] else 'NON'}"
            )
        log.info(f"Rapport : {done.out / 'equivalence.md'}")
        if not done.equivalent:
            fail("le mode de référence et les passes B + C diffèrent (voir equivalence.md)")
