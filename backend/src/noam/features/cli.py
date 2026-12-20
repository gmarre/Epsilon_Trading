"""`noam features` commands (P1-06): check an expression, compute the feature store, scan and
funnel statistics, explain a stock on a date, TC2000 parity."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import typer

from noam.cli_support import FrenchCommand, fail, heavy, new_app, settings_error_message
from noam.core.calendar import xnys
from noam.features import report
from noam.features.explain import read_export_file
from noam.features.expr import ExpressionError, compile_expression
from noam.features.expr.compiler import SPACES
from noam.settings import Settings, get_settings

features_app = new_app("Indicateurs et langage d'expressions (P1-06).")


def _settings() -> Settings:
    from pydantic import ValidationError

    try:
        return get_settings()
    except ValidationError as e:
        fail(settings_error_message(e))


def _data_root() -> Path:
    root = _settings().data_root
    if not root.is_dir():
        fail(f"DATA_ROOT introuvable : {root}. Le disque de données est-il branché ?")
    return root


def _date(value: str, option: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        fail(f"{option} : date invalide « {value} » (format AAAA-MM-JJ)")


@features_app.command(cls=FrenchCommand)
def check(
    expression: str = typer.Argument(..., help="Expression à vérifier, entre guillemets."),
    space: str = typer.Option("daily", "--space", help="Espace : daily, open ou intraday."),
) -> None:
    """Vérifie une expression du langage et affiche sa forme canonique."""
    if space not in SPACES:
        fail(f"--space : espace inconnu « {space} » (daily, open, intraday)")
    try:
        program = compile_expression(expression, space)  # pyright: ignore[reportArgumentType]
    except ExpressionError as e:
        fail(str(e))
    kind = "condition" if program.kind == "bool" else "valeur"
    typer.echo(f"OK ({kind}, espace {space}) : {program.canonical}")


@features_app.command(cls=FrenchCommand)
@heavy("noam features build")
def build() -> None:
    """Calcule les indicateurs et les règles du catalogue NOAM (cache par hash)."""
    store = report.store(_data_root())
    store.build(xnys(), log=typer.echo)


@features_app.command(cls=FrenchCommand)
@heavy("noam features stats")
def stats(
    start: str = typer.Option("2018-01-01", "--from", help="Première séance comptée."),
    end: str = typer.Option("2099-12-31", "--to", help="Dernière séance comptée."),
) -> None:
    """Titres retenus par séance pour chaque scan et cascade de l'entonnoir, par année."""
    first, last = _date(start, "--from"), _date(end, "--to")
    store = report.store(_data_root())
    store.build(xnys(), log=typer.echo)
    result = report.run_cascade(store, xnys(), first, last)
    text = report.stats_report(result)
    out = report.cascade_dir(store) / "stats.md"
    out.write_text(text + "\n", encoding="utf-8", newline="\n")
    typer.echo(text)
    typer.echo(f"\nRapport écrit dans {out}")


@features_app.command(cls=FrenchCommand)
def explain(
    ticker: str = typer.Option(..., "--ticker", help="Symbole négocié ce jour-là."),
    day: str = typer.Option(..., "--date", help="Séance (AAAA-MM-JJ)."),
) -> None:
    """Explique chaque scan et chaque filtre d'un titre à une date : statut, valeurs, seuils."""
    session = _date(day, "--date")
    calendar = xnys()
    if not calendar.is_session(session):
        fail(f"--date : le {session} n'est pas une séance XNYS")
    store = report.store(_data_root())
    if not store.is_built():
        fail("features non calculées : lancer `noam features build` (ou `stats`)")
    try:
        typer.echo(report.explain_report(store, ticker, session, calendar))
    except LookupError as e:
        fail(str(e))


@features_app.command(cls=FrenchCommand)
def parity(
    scan: str = typer.Option(
        ..., "--scan", help="SCN-001, SCN-002, SC-W01…SC-W06, SCN-003, SCN-004."
    ),
    day: str = typer.Option(..., "--date", help="Séance du scan (AAAA-MM-JJ)."),
    export: Path = typer.Option(
        ..., "--export", help="Export TC2000 (CSV ou un symbole par ligne)."
    ),
) -> None:
    """Compare un scan codé à un export TC2000 (en commun, seulement chez nous ou chez TC2000)."""
    session = _date(day, "--date")
    calendar = xnys()
    if not calendar.is_session(session):
        fail(f"--date : le {session} n'est pas une séance XNYS")
    if not export.is_file():
        fail(f"--export : fichier introuvable {export}")
    try:
        symbols = read_export_file(export)
    except ValueError as e:
        fail(str(e))
    store = report.store(_data_root())
    if not store.is_built():
        fail("features non calculées : lancer `noam features build` (ou `stats`)")
    try:
        typer.echo(report.parity_report(store, scan, session, symbols, calendar))
    except (LookupError, ValueError) as e:
        fail(str(e))
