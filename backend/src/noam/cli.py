"""`noam` command-line interface (Typer).

P1-00 only declares the command tree. Each subcommand is implemented by the
backlog task named in its help text.
"""

from __future__ import annotations

import typer

from noam import __version__

app = typer.Typer(
    name="noam",
    help="NOAM : backtest et automatisation de stratégies en entonnoir (actions US).",
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_show_locals=False,
)


def _group(help_text: str) -> typer.Typer:
    return typer.Typer(help=help_text, no_args_is_help=True)


data_app = _group("Données : téléchargement, vérification, base Parquet (P1-01 à P1-05).")
features_app = _group("Indicateurs et langage d'expressions (P1-06).")
strategy_app = _group("Stratégies YAML : validation, schéma (P1-07).")
runs_app = _group("Registre des runs : liste, détail, comparaison (P1-13).")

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


@app.command()
def funnel() -> None:
    """Passe A : exécute l'entonnoir d'une stratégie sur une période (P1-08)."""
    _not_implemented("P1-08")


@app.command()
def backtest() -> None:
    """Lance un backtest complet et enregistre le run (P1-13)."""
    _not_implemented("P1-13")


@app.command()
def serve() -> None:
    """Démarre l'API locale sur 127.0.0.1 et le worker de jobs (P1-14)."""
    _not_implemented("P1-14")


@app.command()
def worker() -> None:
    """Démarre seul le worker de jobs (P1-14)."""
    _not_implemented("P1-14")


def main() -> None:
    """Console-script entry point."""
    app()
