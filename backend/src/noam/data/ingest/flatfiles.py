"""Download of the Massive flat files (port of the S1 kit's 02_telecharger_flatfiles.py).

Idempotent: a local file with the size published by Massive is kept as is. A local
file with a different size is reported and refused; it is replaced only with
`repair=True`. Files are written to `<name>.part` then renamed. Each real run
appends a new listing under `_listings/`; the kit's `_listing_s3.csv` is never
rewritten. A simulation lists and estimates without writing anything.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

from noam.core.clock import Clock
from noam.data.ingest.errors import AccessDeniedError
from noam.data.ingest.layout import FLATFILE_PREFIXES, Dataset, RawLayout
from noam.data.ingest.listing import (
    RemoteObject,
    new_listing_path,
    session_of_key,
    sort_objects,
    write_listing,
)
from noam.data.ingest.objectstore import ObjectStore
from noam.data.ingest.runlog import human_duration, human_size

DownloadStatus = Literal["ok", "denied"]
_MAX_ATTEMPTS = 5

# From this session on, Massive daily bars start at 21:00 ET the previous evening
# (overnight session included): they are not comparable to the RTH history.
# The RTH daily must be rebuilt from the minute bars (task P1-02).
OVERNIGHT_DAILY_FROM = date(2026, 12, 7)
OVERNIGHT_DAILY_WARNING = (
    "Attention : depuis le {start}, la barre daily Massive commence à 21 h ET la veille "
    "(session overnight incluse). {n} fichier(s) day concerné(s) ici ({dates}) : "
    "NON comparables à l'historique RTH. Le daily RTH devra être reconstruit depuis "
    "la minute (P1-02). Les fichiers bruts sont conservés tels quels."
)


def overnight_daily_sessions(plan: DownloadPlan) -> list[date]:
    """Daily sessions of the plan affected by the Massive overnight change."""
    if plan.dataset != "day":
        return []
    return [p.obj.session for p in plan.todo if p.obj.session >= OVERNIGHT_DAILY_FROM]


@dataclass(frozen=True)
class PlannedFile:
    obj: RemoteObject
    local: Path
    replace: bool  # True only for a size-mismatched file under --repair


@dataclass
class DownloadPlan:
    dataset: Dataset
    start: date
    end: date
    targets: int = 0
    already: int = 0
    todo: list[PlannedFile] = field(default_factory=list[PlannedFile])
    mismatched: list[PlannedFile] = field(default_factory=list[PlannedFile])

    @property
    def volume(self) -> int:
        return sum(p.obj.size for p in self.todo)


def list_remote(store: ObjectStore, dataset: Dataset) -> list[RemoteObject]:
    """Every daily file published by Massive for `dataset`, sorted by session."""
    objects: list[RemoteObject] = []
    for key, size in store.list_objects(FLATFILE_PREFIXES[dataset]):
        session = session_of_key(key)
        if session is not None:
            objects.append(RemoteObject(key=key, size=size, session=session))
    return sort_objects(objects)


def plan_downloads(
    layout: RawLayout,
    dataset: Dataset,
    remote: Sequence[RemoteObject],
    start: date,
    end: date,
    *,
    repair: bool,
) -> DownloadPlan:
    """What to download in [start, end], given the local archive. Pure (reads sizes only)."""
    plan = DownloadPlan(dataset=dataset, start=start, end=end)
    for obj in remote:
        if not start <= obj.session <= end:
            continue
        plan.targets += 1
        local = layout.local_path(dataset, obj.key)
        if not local.exists():
            plan.todo.append(PlannedFile(obj, local, replace=False))
        elif local.stat().st_size == obj.size:
            plan.already += 1
        elif repair:
            plan.todo.append(PlannedFile(obj, local, replace=True))
        else:
            plan.mismatched.append(PlannedFile(obj, local, replace=False))
    return plan


def download_one(
    store: ObjectStore,
    item: PlannedFile,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> DownloadStatus:
    """Download one file through `<name>.part`; 'denied' if Massive refuses it."""
    destination = item.local
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            store.download(item.obj.key, partial)
            received = partial.stat().st_size
            if received != item.obj.size:
                raise OSError(f"taille reçue {received} ≠ attendue {item.obj.size}")
            if destination.exists() and not item.replace:
                partial.unlink(missing_ok=True)
                raise FileExistsError(f"{destination} est apparu pendant le téléchargement")
            partial.replace(destination)
            return "ok"
        except AccessDeniedError:
            partial.unlink(missing_ok=True)
            return "denied"
        except FileExistsError:
            raise
        except Exception:
            if attempt == _MAX_ATTEMPTS:
                partial.unlink(missing_ok=True)
                raise
        sleep(min(60.0, 2.0**attempt))
    raise AssertionError("unreachable")


def _free_space(path: Path) -> int:
    probe = path
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return shutil.disk_usage(probe).free


def _extract(dates: Sequence[date], n: int = 5) -> str:
    ordered = sorted(dates)
    text = ", ".join(d.isoformat() for d in ordered[:n])
    return f"{text}{', …' if len(ordered) > n else ''}"


def process_dataset(
    layout: RawLayout,
    store: ObjectStore,
    dataset: Dataset,
    *,
    start: date,
    end: date,
    workers: int,
    simulation: bool,
    repair: bool,
    clock: Clock,
    log: logging.Logger,
    bucket_label: str,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    prefix = FLATFILE_PREFIXES[dataset]
    log.info("=== Jeu %s : listing de s3://%s/%s ...", dataset, bucket_label, prefix)
    remote = list_remote(store, dataset)
    if not remote:
        log.error("Aucun fichier listé. Vérifie les clés S3 et l'abonnement (flat files).")
        return False
    log.info(
        "%d fichiers chez Massive, du %s au %s.", len(remote), remote[0].session, remote[-1].session
    )
    if not simulation:
        listing_path = new_listing_path(layout, dataset, clock.now())
        write_listing(listing_path, remote)
        log.info("Listing enregistré : %s", listing_path)

    plan = plan_downloads(layout, dataset, remote, start, end, repair=repair)
    log.info(
        "Période %s → %s : %d fichiers, %d déjà présents, %d à télécharger (%s).",
        start,
        end,
        plan.targets,
        plan.already,
        len(plan.todo),
        human_size(plan.volume),
    )
    overnight = overnight_daily_sessions(plan)
    if overnight:
        log.warning(
            OVERNIGHT_DAILY_WARNING.format(
                start=OVERNIGHT_DAILY_FROM, n=len(overnight), dates=_extract(overnight)
            )
        )
    replaced = [p for p in plan.todo if p.replace]
    if replaced:
        log.warning(
            "--repair : %d fichiers de taille différente seront remplacés (%s).",
            len(replaced),
            _extract([p.obj.session for p in replaced]),
        )
    if plan.mismatched:
        log.error(
            "%d fichiers présents avec une taille différente de Massive, non remplacés (%s). "
            "Relance avec --repair pour les remplacer.",
            len(plan.mismatched),
            _extract([p.obj.session for p in plan.mismatched]),
        )

    free = _free_space(layout.dataset_dir(dataset))
    if plan.volume * 1.1 > free:
        log.error(
            "Espace insuffisant : %s libres pour %s nécessaires.",
            human_size(free),
            human_size(plan.volume * 1.1),
        )
        return False
    if simulation:
        log.info("Simulation : aucun fichier téléchargé, rien n'a été écrit.")
        return not plan.mismatched
    if not plan.todo:
        return not plan.mismatched

    ok = _download_all(store, plan, workers=workers, log=log, sleep=sleep)
    return ok and not plan.mismatched


def _download_all(
    store: ObjectStore,
    plan: DownloadPlan,
    *,
    workers: int,
    log: logging.Logger,
    sleep: Callable[[float], None],
) -> bool:
    started = time.monotonic()
    lock = threading.Lock()
    done = 0
    downloaded_bytes = 0
    denied: list[date] = []
    failures: list[str] = []
    total = len(plan.todo)

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {pool.submit(download_one, store, item, sleep=sleep): item for item in plan.todo}
        try:
            for future in as_completed(futures):
                item = futures[future]
                try:
                    status = future.result()
                except Exception as e:
                    with lock:
                        failures.append(f"{item.obj.session}: {e}")
                    log.warning("Échec définitif : %s : %s", item.obj.session, e)
                    continue
                with lock:
                    done += 1
                    if status == "ok":
                        downloaded_bytes += item.obj.size
                    else:
                        denied.append(item.obj.session)
                    n, got = done, downloaded_bytes
                if n % 25 == 0 or n == total:
                    elapsed = max(time.monotonic() - started, 1e-9)
                    rate = got / elapsed
                    remaining = (plan.volume - got) / rate if rate else 0.0
                    log.info(
                        "[%s] %d/%d fichiers, %s, %.1f Mo/s, reste ≈ %s",
                        plan.dataset,
                        n,
                        total,
                        human_size(got),
                        rate / 1e6,
                        human_duration(remaining),
                    )
        except KeyboardInterrupt:
            log.warning(
                "Interruption : arrêt après les téléchargements en cours. Relance pour reprendre."
            )
            for f in futures:
                f.cancel()
            raise

    if denied:
        log.warning(
            "%d fichiers refusés par Massive (hors du plan ?) : du %s au %s.",
            len(denied),
            min(denied),
            max(denied),
        )
    if failures:
        log.error("%d fichiers en échec. Relance la commande pour les reprendre.", len(failures))
    log.info(
        "Jeu %s terminé en %s : %s téléchargés.",
        plan.dataset,
        human_duration(time.monotonic() - started),
        human_size(downloaded_bytes),
    )
    return not failures


def run_flatfiles(
    layout: RawLayout,
    store: ObjectStore,
    datasets: Sequence[Dataset],
    *,
    start: date,
    end: date,
    workers: int,
    simulation: bool,
    repair: bool,
    clock: Clock,
    log: logging.Logger,
    bucket_label: str,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Download (or simulate) every dataset, the daily set first. True if no error."""
    ok = True
    for dataset in datasets:
        ok &= process_dataset(
            layout,
            store,
            dataset,
            start=start,
            end=end,
            workers=workers,
            simulation=simulation,
            repair=repair,
            clock=clock,
            log=log,
            bucket_label=bucket_label,
            sleep=sleep,
        )
    return ok
