"""`noam lab`: the breakout laboratory (D83)."""

from __future__ import annotations

import typer

from noam.cli_support import FrenchCommand, fail, new_app

lab_app = new_app("Laboratoire breakout : jeu de données des candidats (D83).")


@lab_app.callback()
def _root() -> None:  # pyright: ignore[reportUnusedFunction]
    """Laboratoire breakout : jeu de données des candidats (D83)."""


@lab_app.command(cls=FrenchCommand)
def dataset(
    strategy: str = typer.Option(
        "breakout_lab", "--strategy", help="Identifiant (strategies/<id>) ou dossier."
    ),
    start: str = typer.Option("2018-01-01", "--from", help="Première séance (AAAA-MM-JJ)."),
    end: str = typer.Option("2022-12-31", "--to", help="Dernière séance (AAAA-MM-JJ)."),
    name: str = typer.Option("candidates_v3", "--name", help="Nom des fichiers de sortie."),
) -> None:
    """Mesures à D-1, signaux et trades simulés des candidats (entraînement seulement)."""
    from noam.core.calendar import xnys
    from noam.core.clock import SystemClock
    from noam.data.ingest.runlog import run_logger
    from noam.engine.cli import _prepare  # pyright: ignore[reportPrivateUsage]
    from noam.engine.path_book import EarningsMissing
    from noam.engine.signals import EntryError, compile_entry
    from noam.lab.dataset import build_dataset, check_train_only
    from noam.lab.trades import LabError

    p = _prepare(strategy, start, end, unlock_validation=False)
    try:
        check_train_only(p.use)
        entry = compile_entry(p.strategy, p.plan)
        with run_logger("lab-dataset", p.data_root / "logs", SystemClock()) as log:
            log.info(
                f"Jeu de données : {p.strategy.meta.id} v{p.strategy.meta.version} "
                f"(hash {p.loaded.content_hash[:12]}), {p.start} → {p.end}"
            )
            done = build_dataset(
                p.data_root,
                p.loaded,
                p.plan,
                entry,
                xnys(),
                p.start,
                p.end,
                p.use,
                name=name,
                log=log.info,
            )
            log.info(f"{done.rows.height} lignes, {done.rows.width} colonnes dans {done.out}")
    except (LabError, EntryError, EarningsMissing) as exc:
        fail(str(exc))


@lab_app.command(cls=FrenchCommand)
def sessions(
    name: str = typer.Option("candidates_v1", "--name", help="Jeu de données où tirer."),
    seed: int = typer.Option(20261215, "--seed", help="Graine du tirage."),
) -> None:
    """Tire les séances à étiqueter (une par an) et écrit DATA_ROOT/review/sessions.json."""
    from noam.engine.cli import _data_root  # pyright: ignore[reportPrivateUsage]
    from noam.lab.review import DrawError, reviewed_sessions, write_sessions
    from noam.lab.views import LabNotFound, LabTable, dataset_dir

    data_root = _data_root()
    try:
        path = write_sessions(data_root, LabTable(dataset_dir(data_root), name), seed)
    except (DrawError, LabNotFound) as exc:
        fail(str(exc))
    typer.echo(f"{path} : " + ", ".join(d.isoformat() for d in reviewed_sessions(data_root)))


@lab_app.command(cls=FrenchCommand)
def explore(
    name: str = typer.Option("candidates_v2", "--name", help="Jeu de données à explorer."),
    rotations: int = typer.Option(
        500, "--rotations", min=1, help="Rotations des résultats pour le hasard."
    ),
    seed: int = typer.Option(20261219, "--seed", help="Graine des rotations."),
) -> None:
    """Phase 2 du plan v2 : chaque mesure contre le résultat, par décile, année et SA.

    Entraînement seulement. Le rapport (vrais résultats) est écrit dans
    DATA_ROOT/dataset/exploration_<nom>/ et n'est jamais affiché ici."""
    from noam.core.calendar import NEW_YORK
    from noam.core.clock import SystemClock
    from noam.engine.cli import _data_root  # pyright: ignore[reportPrivateUsage]
    from noam.engine.pass_a import git_commit
    from noam.lab.explore import FOLDER, write_exploration
    from noam.lab.explore import explore as run_explore
    from noam.lab.views import LabNotFound, LabTable, dataset_dir

    data_root = _data_root()
    try:
        table = LabTable(dataset_dir(data_root), name)
    except LabNotFound as exc:
        fail(str(exc))
    found = run_explore(table, name, count=rotations, seed=seed)
    folder = write_exploration(
        found,
        dataset_dir(data_root) / FOLDER.format(name=name),
        git_commit(),
        SystemClock().now().astimezone(NEW_YORK).date(),
    )
    # counts only: no result is printed (the report stays in DATA_ROOT)
    typer.echo(
        f"{len(found.measures)} mesures, {len(found.pivots)} pivots "
        f"({sum(p.tested for p in found.pivots)} couples testés) : {folder}"
    )
