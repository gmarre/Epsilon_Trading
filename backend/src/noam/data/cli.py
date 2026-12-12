"""`noam data` commands: raw data download, integrity check, connection check."""

from __future__ import annotations

import os
from enum import StrEnum

import typer
from pydantic import ValidationError

from noam.cli_support import FrenchCommand, fail, new_app, settings_error_message
from noam.core.clock import SystemClock
from noam.data.ingest.integrity import run_integrity
from noam.data.ingest.layout import DATASETS, Dataset, RawLayout
from noam.data.ingest.runlog import run_logger
from noam.settings import Settings, get_settings

data_app = new_app("Données : téléchargement, vérification, base Parquet (P1-01 à P1-05).")


class DatasetChoice(StrEnum):
    day = "day"
    minute = "minute"
    all = "all"


def _datasets(choice: DatasetChoice) -> tuple[Dataset, ...]:
    return DATASETS if choice is DatasetChoice.all else (choice.value,)  # type: ignore[return-value]


def _default_workers() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def _settings() -> Settings:
    try:
        return get_settings()
    except ValidationError as e:
        fail(settings_error_message(e))


def _layout(settings: Settings) -> RawLayout:
    layout = RawLayout(settings.data_root)
    if not settings.data_root.is_dir():
        fail(f"DATA_ROOT introuvable : {settings.data_root}. Le SSD est-il branché ?")
    return layout


@data_app.command("verify", cls=FrenchCommand)
def verify(
    full: bool = typer.Option(
        False, "--full", help="Décompresse aussi tous les fichiers minute (long : ~47 Go)."
    ),
    dataset: DatasetChoice = typer.Option(DatasetChoice.all, "--dataset", help="Jeu à vérifier."),
    workers: int = typer.Option(
        _default_workers(), "--workers", min=1, help="Processus de contrôle en parallèle."
    ),
) -> None:
    """Vérifie l'archive brute : manquants, tailles, .part, gzip, séances NYSE (lecture seule)."""
    settings = _settings()
    layout = _layout(settings)
    clock = SystemClock()
    with run_logger("data_verify", layout.logs_dir, clock) as log:
        result = run_integrity(
            layout,
            start_date=settings.data_start_date,
            datasets=_datasets(dataset),
            full=full,
            workers=workers,
            clock=clock,
            log=log,
        )
    typer.echo("\n" + result.text + f"\n\nRapport enregistré : {result.report_path}")
    raise typer.Exit(code=0 if result.ok else 1)
