"""Primary documents of 6-K reports (foreign private issuers), for earnings dates (D52, B).

One GET per 6-K on EDGAR Archives, at most `rate` requests per second (SEC fair access
allows 10; the owner set 5), with the declared SEC_USER_AGENT. Files are stored gzipped as
`raw/sec/6k/<cik>/<accession>.gz`; a file already present is skipped (idempotent, resumable).
Nothing else in raw/ is touched.

Exhibits 99.1 (`run_sec_6k_exhibits`, D58): for a 6-K whose cover page does not title its
press release, the EDGAR index page of the filing (`<accession>-index.htm`) gives the
document of type EX-99.1, downloaded next to it in `raw/sec/6k_ex99/<cik>/`: the index as
`<accession>.index.gz`, the exhibit as `<accession>.gz`. Both are kept, so a resumed run never
requests a file twice.
"""

from __future__ import annotations

import gzip
import html
import logging
import re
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


def ex99_dir(layout: RawLayout) -> Path:
    return layout.sec_dir / "6k_ex99"


def ex99_index_file(layout: RawLayout, cik: str, accession: str) -> Path:
    return ex99_dir(layout) / cik / f"{accession}.index.gz"


def ex99_file(layout: RawLayout, cik: str, accession: str) -> Path:
    return ex99_dir(layout) / cik / f"{accession}.gz"


def index_url(cik: str, accession: str) -> str:
    return f"{ARCHIVES}/{int(cik)}/{accession.replace('-', '')}/{accession}-index.htm"


_ROWS = re.compile(r"(?is)<tr[^>]*>(.*?)</tr>")
_CELLS = re.compile(r"(?is)<td[^>]*>(.*?)</td>")
_HREF = re.compile(r'(?is)href="([^"]+)"')
_TAG = re.compile(r"(?s)<[^>]+>")
_READABLE = (".htm", ".html", ".txt")


def exhibit_url(index_html: str) -> str | None:
    """URL of the EX-99.1 document listed on an EDGAR filing index page (else the first EX-99
    exhibit), if it is HTML or text; None otherwise (no such exhibit, PDF, image)."""
    found: list[tuple[str, str]] = []
    for row in _ROWS.findall(index_html):
        cells = _CELLS.findall(row)
        texts = [html.unescape(_TAG.sub("", c)).strip().upper() for c in cells]
        kind = next((t for t in texts if t.startswith("EX-99")), None)
        href = next((m.group(1) for c in cells if (m := _HREF.search(c))), None)
        if kind and href:
            found.append((kind, href))
    if not found:
        return None
    kind, href = next((f for f in found if f[0] == "EX-99.1"), found[0])
    href = href.removeprefix("/ix?doc=")
    if not href.lower().endswith(_READABLE):
        return None
    return href if href.startswith("http") else f"https://www.sec.gov{href}"


def sixk_file(layout: RawLayout, cik: str, accession: str) -> Path:
    return sixk_dir(layout) / cik / f"{accession}.gz"


def sixk_path(layout: RawLayout, item: SixK) -> Path:
    return sixk_file(layout, item.cik, item.accession)


def _fetch(http: HttpClient, url: str, target: Path, log: logging.Logger) -> bool:
    """Download `url` into `target` gzipped (atomic: .part, then .tmp, then rename)."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    try:
        http.download(url, partial)
    except (HttpStatusError, OSError) as exc:
        partial.unlink(missing_ok=True)
        log.warning("  %s : %s", url, exc)
        return False
    with gzip.open(target.with_name(target.name + ".tmp"), "wb") as out:
        out.write(partial.read_bytes())
    partial.unlink()
    target.with_name(target.name + ".tmp").replace(target)
    return True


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
        if not _fetch(http, item.url, target, log):
            errors += 1
            continue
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


def run_sec_6k_exhibits(
    layout: RawLayout,
    http: HttpClient | None,
    plan: pl.DataFrame,
    *,
    rate: float,
    simulation: bool,
    log: logging.Logger,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Download the index page and the exhibit 99.1 of the 6-K of `plan` (cik, accession)."""
    if not 0 < rate <= MAX_RATE:
        raise ValueError(f"rate must be in (0, {MAX_RATE}]")
    items = [(c, a) for c, a in plan.select("cik", "accession").iter_rows()]
    todo = [(c, a) for c, a in items if not ex99_file(layout, c, a).exists()]
    indexes = sum(1 for c, a in todo if not ex99_index_file(layout, c, a).exists())
    log.info(
        "6-K pièces 99.1 : %d dépôts prévus, %d pièces déjà présentes ; au plus %d requêtes "
        "(%d pages d'index) ; %.1f requêtes/s, durée estimée %s au plus.",
        len(items),
        len(items) - len(todo),
        len(todo) + indexes,
        indexes,
        rate,
        human_duration((len(todo) + indexes) / rate),
    )
    if simulation:
        log.info("Simulation : aucun téléchargement, rien n'a été écrit.")
        return True
    if http is None:
        raise ValueError("no HTTP client for the SEC")
    spacing = 1.0 / rate
    last = 0.0
    errors = without = 0
    started = time.monotonic()

    def paced(url: str, target: Path) -> bool:
        nonlocal last
        wait = last + spacing - time.monotonic()
        if wait > 0:
            sleep(wait)
        last = time.monotonic()
        return _fetch(http, url, target, log)

    for n, (cik, accession) in enumerate(todo, start=1):
        index = ex99_index_file(layout, cik, accession)
        if not index.exists() and not paced(index_url(cik, accession), index):
            errors += 1
            continue
        url = exhibit_url(gzip.decompress(index.read_bytes()).decode("utf-8", errors="replace"))
        if url is None:
            without += 1
        elif not paced(url, ex99_file(layout, cik, accession)):
            errors += 1
        if n % 500 == 0:
            log.info(
                "  %d / %d (%s écoulés)", n, len(todo), human_duration(time.monotonic() - started)
            )
    log.info(
        "6-K pièces 99.1 : %d dépôts traités, %d sans pièce 99.1 lisible, %d erreurs.",
        len(todo),
        without,
        errors,
    )
    return errors == 0
