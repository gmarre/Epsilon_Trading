"""Primary documents of 6-K reports (foreign private issuers), for earnings dates (D52, B).

One GET per 6-K on EDGAR Archives, at most `rate` requests per second (SEC fair access
allows 10; the owner set 5), with the declared SEC_USER_AGENT. Files are stored gzipped as
`raw/sec/6k/<cik>/<accession>.gz`; a file already present is skipped (idempotent, resumable).
Nothing else in raw/ is touched.
"""

from __future__ import annotations

import gzip
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from noam.data.ingest.http import HttpClient, HttpStatusError
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.runlog import human_duration, human_size

ARCHIVES = "https://www.sec.gov/Archives/edgar/data"
MAX_RATE = 5.0


@dataclass(frozen=True)
class SixK:
    cik: str
    accession: str
    document: str

    @property
    def url(self) -> str:
        return f"{ARCHIVES}/{int(self.cik)}/{self.accession.replace('-', '')}/{self.document}"


def sixk_dir(layout: RawLayout) -> Path:
    return layout.sec_dir / "6k"


def sixk_file(layout: RawLayout, cik: str, accession: str) -> Path:
    return sixk_dir(layout) / cik / f"{accession}.gz"


def sixk_path(layout: RawLayout, item: SixK) -> Path:
    return sixk_file(layout, item.cik, item.accession)


def run_sec_6k(
    layout: RawLayout,
    http: HttpClient | None,
    plan: pl.DataFrame,
    *,
    rate: float,
    simulation: bool,
    log: logging.Logger,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Download the missing 6-K primary documents of `plan` (cik, accession, document)."""
    if not 0 < rate <= MAX_RATE:
        raise ValueError(f"rate must be in (0, {MAX_RATE}]")
    items = [SixK(*row) for row in plan.select("cik", "accession", "document").iter_rows()]
    todo = [i for i in items if not sixk_path(layout, i).exists()]
    log.info(
        "6-K : %d documents prévus, %d déjà présents, %d à télécharger ; %.1f requêtes/s, "
        "durée estimée %s.",
        len(items),
        len(items) - len(todo),
        len(todo),
        rate,
        human_duration(len(todo) / rate),
    )
    if simulation:
        log.info("Simulation : aucun téléchargement, rien n'a été écrit.")
        return True
    if http is None:
        raise ValueError("no HTTP client for the SEC")
    errors = 0
    stored = 0
    spacing = 1.0 / rate
    last = 0.0
    started = time.monotonic()
    for n, item in enumerate(todo, start=1):
        wait = last + spacing - time.monotonic()
        if wait > 0:
            sleep(wait)
        last = time.monotonic()
        target = sixk_path(layout, item)
        target.parent.mkdir(parents=True, exist_ok=True)
        partial = target.with_name(target.name + ".part")
        try:
            http.download(item.url, partial)
        except (HttpStatusError, OSError) as exc:
            partial.unlink(missing_ok=True)
            errors += 1
            log.warning("  %s : %s", item.url, exc)
            continue
        with gzip.open(target.with_name(target.name + ".tmp"), "wb") as out:
            out.write(partial.read_bytes())
        partial.unlink()
        target.with_name(target.name + ".tmp").replace(target)
        stored += target.stat().st_size
        if n % 1000 == 0:
            log.info(
                "  %d / %d (%s, %s écoulés)",
                n,
                len(todo),
                human_size(stored),
                human_duration(time.monotonic() - started),
            )
    log.info(
        "6-K : %d téléchargés, %d erreurs, %s.", len(todo) - errors, errors, human_size(stored)
    )
    return errors == 0
