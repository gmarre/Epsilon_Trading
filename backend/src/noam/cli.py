"""`noam` command-line interface (Typer).

Each subcommand is implemented by the backlog task named in its help text.
"""

from __future__ import annotations

from pathlib import Path

import typer

from noam import __version__
from noam.cli_support import FrenchCommand, heavy_command, new_app, use_utf8_output
from noam.data.cli import data_app
from noam.features.cli import features_app
from noam.lab.cli import lab_app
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
app.add_typer(lab_app, name="lab")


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

    with heavy_command("noam funnel"):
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

    with heavy_command("noam signals"):
        run_signals_command(
            strategy, start, end, unlock_validation=unlock_validation, ghosts=ghosts
        )


@app.command(cls=FrenchCommand)
def portfolio(
    strategy: str = typer.Option(
        ..., "--strategy", help="Identifiant (strategies/<id>) ou dossier de la stratégie."
    ),
    start: str = typer.Option(..., "--from", help="Première séance (AAAA-MM-JJ)."),
    end: str = typer.Option(..., "--to", help="Dernière séance (AAAA-MM-JJ)."),
    capital: list[float] = typer.Option(
        [],
        "--capital",
        help="Capital initial en USD (répétable) ; défaut : research.initial_capital_usd.",
    ),
    unlock_validation: bool = typer.Option(
        False,
        "--unlock-validation",
        help="Autorise un run qui touche la période de validation (déverrouillage journalisé).",
    ),
) -> None:
    """Passe C : portefeuille sur les chemins de la passe B (P1-11)."""
    from noam.engine.cli import run_portfolio_command

    with heavy_command("noam portfolio"):
        run_portfolio_command(strategy, start, end, capital, unlock_validation=unlock_validation)


@app.command(cls=FrenchCommand)
def reference(
    strategy: str = typer.Option(
        ..., "--strategy", help="Identifiant (strategies/<id>) ou dossier de la stratégie."
    ),
    start: str = typer.Option(..., "--from", help="Première séance (AAAA-MM-JJ)."),
    end: str = typer.Option(..., "--to", help="Dernière séance (AAAA-MM-JJ)."),
    capital: float | None = typer.Option(
        None, "--capital", help="Capital initial en USD ; défaut : research.initial_capital_usd."
    ),
    tickers: int = typer.Option(
        20, "--tickers", help="Nombre de titres de l'échantillon (les plus souvent ACTIONNABLES)."
    ),
    instrument: list[str] = typer.Option(
        [], "--instrument", help="instrument_id de l'échantillon (répétable ; remplace --tickers)."
    ),
    unlock_validation: bool = typer.Option(
        False,
        "--unlock-validation",
        help="Autorise un run qui touche la période de validation (déverrouillage journalisé).",
    ),
) -> None:
    """Mode de référence minute par minute, comparé aux passes B + C (P1-12)."""
    from noam.engine.cli import run_reference_command

    with heavy_command("noam reference"):
        run_reference_command(
            strategy, start, end, capital, tickers, instrument, unlock_validation=unlock_validation
        )


@app.command(cls=FrenchCommand)
def backtest(
    strategy: str = typer.Option(
        ..., "--strategy", help="Identifiant (strategies/<id>) ou dossier de la stratégie."
    ),
    start: str = typer.Option(..., "--from", help="Première séance (AAAA-MM-JJ)."),
    end: str = typer.Option(..., "--to", help="Dernière séance (AAAA-MM-JJ)."),
    capital: float | None = typer.Option(
        None, "--capital", help="Capital initial en USD ; défaut : research.initial_capital_usd."
    ),
    engine: str = typer.Option(
        "fast", "--engine", help="fast (passes A, B, C) ou reference (minute par minute, P1-12)."
    ),
    costs: float = typer.Option(
        1.0, "--costs", help="Multiplicateur des commissions et du slippage (stress : 2, 3)."
    ),
    seed: int | None = typer.Option(None, "--seed", help="Graine du run (défaut : horloge)."),
    unlock_validation: bool = typer.Option(
        False,
        "--unlock-validation",
        help="Autorise un run qui touche la période de validation (déverrouillage journalisé).",
    ),
) -> None:
    """Lance un backtest complet et enregistre le run (P1-13)."""
    from noam.research.cli import run_backtest_command

    with heavy_command("noam backtest"):
        run_backtest_command(
            strategy,
            start,
            end,
            capital=capital,
            cost_multiplier=costs,
            engine=engine,
            seed=seed,
            unlock_validation=unlock_validation,
        )


@app.command(cls=FrenchCommand)
def verdict(
    run_id: int = typer.Argument(..., help="Identifiant d'un run terminé sur l'entraînement."),
    html_only: bool = typer.Option(
        False, "--html-only", help="Régénère seulement verdict.html depuis verdict.json."
    ),
) -> None:
    """Verdict d'un run d'entraînement : les dix critères de D64 (P1-17)."""
    from noam.research.cli import run_verdict_command

    if html_only:
        run_verdict_command(run_id, html_only=True)
        return
    with heavy_command(f"noam verdict {run_id}"):
        run_verdict_command(run_id, html_only=False)


@runs_app.command("list", cls=FrenchCommand)
def runs_list() -> None:
    """Liste les runs du registre, du plus récent au plus ancien, sans résultat chiffré."""
    from noam.research.cli import run_runs_command

    run_runs_command()


@app.command(cls=FrenchCommand)
def serve(
    host: str = typer.Option(
        "127.0.0.1", "--host", help="Adresse d'écoute ; 127.0.0.1 aussi sur le VPS (Caddy devant)."
    ),
    port: int = typer.Option(8000, "--port", help="Port de l'API."),
    no_worker: bool = typer.Option(
        False, "--no-worker", help="Ne lance pas le worker (un `noam worker` tourne déjà)."
    ),
) -> None:
    """Démarre l'API locale (127.0.0.1 par défaut) et le worker de jobs (P1-14)."""
    from noam.api.serve import serve as run_serve

    run_serve(port, with_worker=not no_worker, host=host)


@app.command(cls=FrenchCommand)
def worker(
    poll: float = typer.Option(1.0, "--poll", help="Secondes entre deux lectures de la file."),
) -> None:
    """Démarre seul le worker de jobs (P1-14)."""
    from noam.api.serve import run_worker

    run_worker(poll)


@app.command(cls=FrenchCommand)
def openapi(
    output: Path = typer.Option(
        None, "-o", "--output", help="Fichier écrit (défaut : app/openapi.json)."
    ),
) -> None:
    """Exporte le schéma OpenAPI de l'API, source du client Dart (P1-14)."""
    from noam.api.serve import OPENAPI_FILE, export_openapi

    export_openapi(output or OPENAPI_FILE)


def main() -> None:
    """Console-script entry point."""
    use_utf8_output()
    app()
