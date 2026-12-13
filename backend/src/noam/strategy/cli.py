"""`noam strategy` commands (P1-07): validate a strategy folder, export the JSON Schema."""

from __future__ import annotations

import json
from pathlib import Path

import typer
import yaml
from pydantic import ValidationError

from noam.cli_support import FrenchCommand, fail, new_app
from noam.strategy.hard_rules import HARD_RULES_FILE, HardRules, load_hard_rules
from noam.strategy.registry import missing_implementations
from noam.strategy.schema import json_schema
from noam.strategy.validate import load_strategy

strategy_app = new_app("Stratégies YAML : validation, schéma (P1-07).")


def _hard_rules() -> HardRules:
    try:
        return load_hard_rules()
    except (OSError, yaml.YAMLError, ValidationError) as exc:
        fail(f"{HARD_RULES_FILE.name} invalide : {exc}")


@strategy_app.command(cls=FrenchCommand)
def validate(
    folders: list[Path] = typer.Argument(..., help="Dossier(s) de stratégie (strategies/<id>)."),
) -> None:
    """Valide une ou plusieurs stratégies (STRATEGY_TEMPLATE §5) ; code 1 en cas d'erreur."""
    hard = _hard_rules()
    failed = 0
    for folder in folders:
        loaded = load_strategy(folder, hard)
        for issue in loaded.issues:
            typer.echo(f"{folder.name} {issue}", err=issue.level == "error")
        if loaded.ok and loaded.strategy is not None:
            s = loaded.strategy
            typer.echo(
                f"{folder.name} : valide (v{s.meta.version}, {s.meta.direction}, "
                f"{s.meta.scope}, hash {loaded.content_hash[:12]}, "
                f"fenêtre la plus longue ≈ {loaded.max_lookback} séances)"
            )
            todo = missing_implementations(s)
            if todo:
                blocks = ", ".join(todo)
                typer.echo(
                    f"{folder.name} : blocs pas encore exécutables (P1-08 à P1-11) : {blocks}"
                )
        else:
            failed += 1
            typer.echo(f"{folder.name} : INVALIDE", err=True)
    if failed:
        raise typer.Exit(code=1)


@strategy_app.command(cls=FrenchCommand)
def schema(
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Fichier de sortie (sinon : écran)."
    ),
) -> None:
    """Exporte le JSON Schema du format des stratégies."""
    text = json.dumps(json_schema(), indent=2, ensure_ascii=False) + "\n"
    if output is None:
        typer.echo(text, nl=False)
    else:
        output.write_text(text, encoding="utf-8", newline="\n")
        typer.echo(f"Schéma écrit : {output}")
