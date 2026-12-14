"""`noam` command-line interface (Typer).

Each subcommand is implemented by the backlog task named in its help text.
"""

from __future__ import annotations

import typer

from noam import __version__
from noam.cli_support import FrenchCommand, new_app, use_utf8_output
from noam.data.cli import data_app
from noam.features.cli import features_app
from noam.strategy.cli import strategy_app

app = new_app(
    "NOAM : backtest et automatisation de stratégies en entonnoir (actions US).",
    name="noam",
    add_completion=False,
    pretty_exceptions_show_locals=False,
)

runs_app = new_app("Registre des runs : liste, détail, comparaison (P1-13).")

app.add_typer(data_app, name="data")
app.add_typer(features_app, name="features")
app.add_typer(strategy_app, name="strategy")
app.add_typer(runs_app, name="runs")


def _not_implemented(task: str) -> None:
    typer.echo(f"Pas encore implémenté (tâche {task}).", err=True)
    raise typer.Exit(code=1)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"noam {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    version: bool = typer.Option(
        False,
        "--version",
        help="Affiche la version et quitte.",
        callback=_version_callback,
        is_eager=True,
    ),
) -> None:
    """NOAM : backtest et automatisation de stratégies en entonnoir (actions US)."""


@app.command(cls=FrenchCommand)
def funnel(
    strategy: str = typer.Option(
        ..., "--strategy", help="Identifiant (strategies/<id>) ou dossier de la stratégie."
    ),
    start: str = typer.Option(..., "--from", help="Première séance (AAAA-MM-JJ)."),
    end: str = typer.Option(..., "--to", help="Dernière séance (AAAA-MM-JJ)."),
    unlock_validation: bool = typer.Option(
        False,
        "--unlock-validation",
        help="Autorise un run qui touche la période de validation (déverrouillage journalisé).",
    ),
) -> None:
    """Passe A : exécute l'entonnoir d'une stratégie sur une période (P1-08)."""
    from noam.engine.cli import run_funnel_command

    run_funnel_command(strategy, start, end, unlock_validation=unlock_validation)


@app.command(cls=FrenchCommand)
def signals(
    strategy: str = typer.Option(
        ..., "--strategy", help="Identifiant (strategies/<id>) ou dossier de la stratégie."
    ),
    start: str = typer.Option(..., "--from", help="Première séance (AAAA-MM-JJ)."),
    end: str = typer.Option(..., "--to", help="Dernière séance (AAAA-MM-JJ)."),
    ghosts: bool = typer.Option(
        False, "--ghosts", help="Ajoute les candidats refusés par un seul critère (fantômes, D65)."
    ),
    unlock_validation: bool = typer.Option(
        False,
        "--unlock-validation",
        help="Autorise un run qui touche la période de validation (déverrouillage journalisé).",
    ),
) -> None:
    """Passe B (1) : signaux d'entrée intraday des titres ACTIONNABLES (P1-09)."""
    from noam.engine.cli import run_signals_command

    run_signals_command(strategy, start, end, unlock_validation=unlock_validation, ghosts=ghosts)


@app.command(cls=FrenchCommand)
def backtest() -> None:
    """Lance un backtest complet et enregistre le run (P1-13)."""
    _not_implemented("P1-13")


@app.command(cls=FrenchCommand)
def serve() -> None:
    """Démarre l'API locale sur 127.0.0.1 et le worker de jobs (P1-14)."""
    _not_implemented("P1-14")


@app.command(cls=FrenchCommand)
def worker() -> None:
    """Démarre seul le worker de jobs (P1-14)."""
    _not_implemented("P1-14")


def main() -> None:
    """Console-script entry point."""
    use_utf8_output()
    app()
