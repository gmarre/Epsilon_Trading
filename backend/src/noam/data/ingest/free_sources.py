"""Free sources (port of the S1 kit's 04_telecharger_sources_gratuites.py).

CBOE VIX history and SEC EDGAR bulk files, stored as `raw/<source>/<date>_<name>`.
Idempotent: a file already downloaded for the day is skipped; nothing is rewritten.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from noam.data.ingest.http import HttpClient, HttpStatusError
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.runlog import human_duration, human_size

CBOE_FILES = {
    "VIX_History.csv": "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv",
}
SEC_FILES = {
    "company_tickers_exchange.json": "https://www.sec.gov/files/company_tickers_exchange.json",
    "companyfacts.zip": "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip",
    "submissions.zip": "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip",
}
CBOE_USER_AGENT = "Mozilla/5.0 (NOAM)"
SEC_USER_AGENT_HINT = (
    "SEC_USER_AGENT doit contenir ton nom et ton e-mail (ex. : Prénom Nom prenom@exemple.fr)."
)


@dataclass(frozen=True)
class FreeFile:
    source: str
    url: str
    path: Path


def free_files(layout: RawLayout, *, today: date, include_sec: bool) -> list[FreeFile]:
    day = today.isoformat()
    files = [
        FreeFile("CBOE", url, layout.cboe_dir / f"{day}_{name}") for name, url in CBOE_FILES.items()
    ]
    if include_sec:
        files += [
            FreeFile("SEC", url, layout.sec_dir / f"{day}_{name}")
            for name, url in SEC_FILES.items()
        ]
    return files


def download_file(http: HttpClient, item: FreeFile, log: logging.Logger) -> None:
    """Download through `<name>.part`; checks Content-Length when the transfer is not compressed."""
    if item.path.exists():
        raise FileExistsError(item.path)
    item.path.parent.mkdir(parents=True, exist_ok=True)
    partial = item.path.with_name(item.path.name + ".part")
    started = time.monotonic()
    last_logged = 0

    def progress(received: int, expected: int) -> None:
        nonlocal last_logged
        if received - last_logged > 200e6:
            total = human_size(expected) if expected else "?"
            log.info("  %s : %s / %s", item.path.name, human_size(received), total)
            last_logged = received

    try:
        received, expected = http.download(item.url, partial, progress)
    except HttpStatusError as e:
        partial.unlink(missing_ok=True)
        if e.status == 403 and item.source == "SEC":
            raise HttpStatusError(403, item.url, "User-Agent avec nom et e-mail requis") from None
        raise
    except BaseException:
        partial.unlink(missing_ok=True)
        raise
    if expected and received != expected:
        partial.unlink(missing_ok=True)
        raise OSError(f"{item.path.name} incomplet : {received} / {expected} octets")
    partial.replace(item.path)
    log.info(
        "  OK %s (%s en %s)",
        item.path.name,
        human_size(received),
        human_duration(time.monotonic() - started),
    )


def run_free_sources(
    layout: RawLayout,
    *,
    cboe_http: HttpClient | None,
    sec_http: HttpClient | None,
    today: date,
    include_sec: bool,
    simulation: bool,
    log: logging.Logger,
) -> bool:
    """Download the missing free files of the day. True if no error."""
    files = free_files(layout, today=today, include_sec=include_sec)
    todo = [f for f in files if not f.path.exists()]
    log.info(
        "Sources gratuites : %d fichiers prévus, %d déjà présents, %d à télécharger.",
        len(files),
        len(files) - len(todo),
        len(todo),
    )
    if simulation:
        for item in todo:
            log.info("  à télécharger : %s (%s)", item.path.name, item.source)
        log.info("Simulation : aucun téléchargement, rien n'a été écrit.")
        return True

    errors: list[str] = []
    for item in todo:
        http = cboe_http if item.source == "CBOE" else sec_http
        if http is None:
            raise ValueError(f"no HTTP client for {item.source}")
        log.info("%s : %s…", item.source, item.path.name)
        try:
            download_file(http, item, log)
        except (HttpStatusError, OSError) as e:
            errors.append(str(e))
            log.error("  %s", e)
    if errors:
        log.error("Sources gratuites : %d erreur(s). Relance la commande.", len(errors))
    return not errors
