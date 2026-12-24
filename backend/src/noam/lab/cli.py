"""`noam lab`: the breakout laboratory (D83)."""

from __future__ import annotations

from pathlib import Path

import typer

from noam.cli_support import FrenchCommand, fail, heavy, new_app

lab_app = new_app("Laboratoire breakout : jeu de données des candidats (D83).")


@lab_app.callback()
def _root() -> None:  # pyright: ignore[reportUnusedFunction]
    """Laboratoire breakout : jeu de données des candidats (D83)."""


@lab_app.command(cls=FrenchCommand)
@heavy("noam lab dataset")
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
    seed: int | None = typer.Option(
        None, "--seed", help="Graine du tirage (20261215, 20261219 pour --year)."
    ),
    year: list[int] = typer.Option(
        [], "--year", help="Séance de plus pour cette année (répétable), ajoutée à part."
    ),
    decision: str = typer.Option("", "--decision", help="Décision du tirage, avec --year."),
) -> None:
    """Tire les séances à étiqueter (une par an) et écrit DATA_ROOT/review/sessions.json.

    Avec --year : une séance de plus par année demandée, d'un SA autre que celui des séances
    déjà revues cette année-là, écrite dans review/sessions_extra.json (D86)."""
    from noam.engine.cli import _data_root  # pyright: ignore[reportPrivateUsage]
    from noam.lab.review import (
        EXTRA_SEED,
        SEED,
        DrawError,
        reviewed_sessions,
        write_extra_sessions,
        write_sessions,
    )
    from noam.lab.views import LabNotFound, LabTable, dataset_dir

    data_root = _data_root()
    try:
        table = LabTable(dataset_dir(data_root), name)
        if year:
            if not decision:
                fail("--decision est demandé avec --year (par exemple D86)")
            path = write_extra_sessions(
                data_root, table, year, decision, EXTRA_SEED if seed is None else seed
            )
        else:
            path = write_sessions(data_root, table, SEED if seed is None else seed)
    except (DrawError, LabNotFound) as exc:
        fail(str(exc))
    typer.echo(f"{path} : " + ", ".join(d.isoformat() for d in reviewed_sessions(data_root)))


@lab_app.command(cls=FrenchCommand)
@heavy("noam lab explore")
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


@lab_app.command(cls=FrenchCommand)
def replays(
    name: str = typer.Option("candidates_v3", "--name", help="Jeu de données où tirer."),
    seed: int | None = typer.Option(
        None, "--seed", help="Graine du tirage (20261223 ; 20261225 avec --trial)."
    ),
    trial: list[str] = typer.Option(
        [], "--trial", help="Rejeu à mettre de côté comme essai et à remplacer (répétable)."
    ),
) -> None:
    """Tire les fenêtres de la revue en rejeu (ADR 0107) et les écrit dans la base.

    60 fenêtres de 40 séances, 12 par an de 2018 à 2022, moitié en SA favorable à l'ancre ;
    un titre une fois, sans split. Un tirage déjà écrit n'est pas réécrit. Avec `--trial`, ces
    rejeux sont mis de côté (rien n'en est effacé) et chacun est remplacé par une fenêtre de la
    même année et de la même moitié de SA, d'un titre jamais tiré, sans graphique de la
    confirmation des cassures (ADR 0108) dans ses séances ni dans les 60 suivantes."""
    from noam.api.replays import ReplayStore
    from noam.api.setup_labels import TRAIN_END
    from noam.core.calendar import xnys
    from noam.core.clock import SystemClock
    from noam.engine.cli import _data_root  # pyright: ignore[reportPrivateUsage]
    from noam.lab.replay import SEED, ReplayError, dataset_store, draw_from_dataset
    from noam.research.registry import default_db_url, open_engine

    data_root = _data_root()
    calendar = xnys()
    if trial:
        _replace_trials(data_root, name, trial, seed)
        return
    drawn_seed = SEED if seed is None else seed
    try:
        windows = draw_from_dataset(data_root, name, calendar, TRAIN_END, drawn_seed)
    except (ReplayError, FileNotFoundError) as exc:
        fail(str(exc))
    store = ReplayStore(
        open_engine(default_db_url(data_root)),
        SystemClock(),
        calendar,
        data_root,
        lambda n: dataset_store(data_root, n),
    )
    added = store.add_windows(windows, name, drawn_seed)
    by_year: dict[int, int] = {}
    for w in windows:
        by_year[w.anchor.year] = by_year.get(w.anchor.year, 0) + 1
    good = sum(1 for w in windows if (w.sa or 0) >= 1)
    typer.echo(
        f"{len(windows)} fenêtres ({added} nouvelles) : "
        + ", ".join(f"{y} : {n}" for y, n in sorted(by_year.items()))
        + f" ; SA favorable à l'ancre : {good}"
    )


def _replace_trials(data_root: Path, name: str, trials: list[str], seed: int | None) -> None:
    from datetime import date

    import sqlalchemy as sa

    from noam.api.breakout_checks import samples_table
    from noam.api.replays import ReplayStore, replays_table
    from noam.api.setup_labels import TRAIN_END
    from noam.core.calendar import xnys
    from noam.core.clock import SystemClock
    from noam.lab.replay import (
        FAVOURABLE_SA,
        REPLACEMENT_SEED,
        ReplayError,
        dataset_store,
        replacements_from_dataset,
    )
    from noam.research.registry import default_db_url, open_engine

    calendar = xnys()
    engine = open_engine(default_db_url(data_root))
    store = ReplayStore(
        engine, SystemClock(), calendar, data_root, lambda n: dataset_store(data_root, n)
    )
    with engine.begin() as conn:
        rows = {r.id: r for r in conn.execute(sa.select(replays_table))}
        avoid: dict[str, list[date]] = {}
        for r in conn.execute(sa.select(samples_table.c.instrument_id, samples_table.c.session)):
            avoid.setdefault(r.instrument_id, []).append(date.fromisoformat(r.session))
    unknown = [t for t in trials if t not in rows]
    if unknown:
        fail(f"rejeu inconnu : {', '.join(unknown)}")
    todo = [t for t in trials if rows[t].retired is None]
    wanted = [(int(rows[t].anchor[:4]), (rows[t].sa or 0) >= FAVOURABLE_SA) for t in todo]
    drawn_seed = REPLACEMENT_SEED if seed is None else seed
    try:
        windows = replacements_from_dataset(
            data_root,
            name,
            calendar,
            TRAIN_END,
            wanted,
            {r.instrument_id for r in rows.values()},
            avoid,
            drawn_seed,
        )
    except (ReplayError, FileNotFoundError) as exc:
        fail(str(exc))
    # draw_replacements answers in the order of sorted(wanted)
    order = sorted(range(len(todo)), key=lambda i: wanted[i])
    done = store.replace_trials(
        {todo[i]: w for i, w in zip(order, windows, strict=True)}, name, drawn_seed
    )
    for old, new in done:
        typer.echo(f"{old} mis de côté (essai), remplacé par {new}")
    typer.echo(f"{len(done)} remplacements, graine {drawn_seed}")


@lab_app.command(cls=FrenchCommand)
def breakouts(
    name: str = typer.Option("candidates_v3", "--name", help="Jeu de données à inventorier."),
    draw: bool = typer.Option(
        False, "--draw", help="Tirer l'échantillon à confirmer et l'écrire dans la base."
    ),
    seed: int | None = typer.Option(None, "--seed", help="Graine du tirage (20261224)."),
) -> None:
    """Inventaire des cassures de consolidation (D90, D91, ADR 0108), en comptes seulement.

    Écrit `<name>_cassures.md` et `.json` dans `DATA_ROOT/dataset/` : cassures des
    définitions A, B et C et contre-exemples, par année et par SA à 09:30 et 09:35. Avec
    `--draw`, tire environ 150 cassures et 150 contre-exemples, hors des fenêtres du rejeu,
    et les écrit dans la base pour l'écran de confirmation. Aucun résultat de trade."""
    import json
    from datetime import date

    import sqlalchemy as sa

    from noam.api.breakout_checks import BreakoutCheckStore
    from noam.api.replays import replays_table
    from noam.core.calendar import xnys
    from noam.core.clock import SystemClock
    from noam.engine.cli import _data_root  # pyright: ignore[reportPrivateUsage]
    from noam.lab import breakouts as bk
    from noam.lab.replay import dataset_store
    from noam.research.registry import default_db_url, open_engine

    data_root = _data_root()
    try:
        store = dataset_store(data_root, name)
        rows = bk.inventory(data_root, name, store)
    except FileNotFoundError as exc:
        fail(str(exc))
    table = bk.counts(rows)
    folder = data_root / "dataset"
    (folder / f"{name}_cassures.json").write_text(
        json.dumps(table, ensure_ascii=False, indent=1), "utf-8"
    )
    (folder / f"{name}_cassures.md").write_text(bk.report(name, table), "utf-8")
    typer.echo(bk.report(name, table))
    if not draw:
        return
    calendar = xnys()
    engine = open_engine(default_db_url(data_root))
    checks = BreakoutCheckStore(
        engine, SystemClock(), calendar, lambda n: dataset_store(data_root, n)
    )
    with engine.begin() as conn:
        spans = [
            (r.instrument_id, date.fromisoformat(r.context_start), date.fromisoformat(r.window_end))
            for r in conn.execute(sa.select(replays_table))
        ]
    # a chart of 60 sessions up to D must not show any session of a replay window
    excluded = [
        (iid, lo, calendar.session_offset(hi, bk.SHOWN_AFTER_REPLAY)) for iid, lo, hi in spans
    ]
    drawn_seed = bk.SEED if seed is None else seed
    sample = bk.draw_sample(rows, calendar, excluded, drawn_seed)
    added = checks.add_sample(sample, name, drawn_seed)
    per = dict(sample.group_by("stratum").len().sort("stratum").iter_rows())
    typer.echo(
        f"Échantillon : {sample.height} lignes ({added} nouvelles) ; "
        + ", ".join(f"{k} : {v}" for k, v in per.items())
        + f" ; {len(spans)} fenêtres du rejeu écartées"
    )
