"""Massive reference data (port of the S1 kit's 03_telecharger_referentiel.py).

Ticker types, active and delisted tickers, splits (dated files) and monthly
snapshots of the listed universe, stored raw as gzip JSON lines under
`raw/massive/reference/`. Idempotent: a file that already exists is never
fetched again nor rewritten (same-day reruns and past snapshots are skipped).
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from noam.data.ingest.errors import (
    MASSIVE_AUTH_HINT,
    MASSIVE_DENIED_HINT,
    AccessDeniedError,
    AuthenticationError,
)
from noam.data.ingest.http import HttpClient, HttpStatusError, Params
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.runlog import human_duration


@dataclass(frozen=True)
class ReferenceItem:
    label: str
    path: Path
    url: str
    params: Mapping[str, str | int]


def month_ends(start: date, end: date) -> list[date]:
    """Last day of each month from start to end; the current month ends at `end`."""
    dates: list[date] = []
    current = date(start.year, start.month, 1)
    while current <= end:
        following = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
        dates.append(min(following - timedelta(days=1), end))
        current = following
    return dates


def reference_items(
    layout: RawLayout, api_base: str, *, today: date, start: date, snapshots: bool
) -> list[ReferenceItem]:
    """Every reference file of a run dated `today`, in the kit's order."""
    ref = layout.reference_dir
    day = today.isoformat()
    tickers = f"{api_base}/v3/reference/tickers"
    items = [
        ReferenceItem(
            "types",
            ref / f"ticker_types_{day}.jsonl.gz",
            f"{api_base}/v3/reference/tickers/types",
            {"asset_class": "stocks"},
        )
    ]
    for active in ("true", "false"):
        items.append(
            ReferenceItem(
                f"tickers active={active}",
                ref / f"tickers_active_{active}_{day}.jsonl.gz",
                tickers,
                {
                    "market": "stocks",
                    "active": active,
                    "limit": 1000,
                    "order": "asc",
                    "sort": "ticker",
                },
            )
        )
    items.append(
        ReferenceItem(
            "splits",
            ref / f"splits_{day}.jsonl.gz",
            f"{api_base}/stocks/v1/splits",
            {"limit": 5000, "sort": "execution_date.asc"},
        )
    )
    if snapshots:
        for d in month_ends(start, today):
            items.append(
                ReferenceItem(
                    f"instantané {d}",
                    layout.snapshots_dir / f"tickers_{d.isoformat()}.jsonl.gz",
                    tickers,
                    {
                        "market": "stocks",
                        "date": d.isoformat(),
                        "limit": 1000,
                        "order": "asc",
                        "sort": "ticker",
                    },
                )
            )
    return items


def paginate(
    http: HttpClient, url: str, params: Params | None, log: logging.Logger, label: str
) -> list[dict[str, Any]]:
    """Follow Massive `next_url` pagination; 401/403 become clean errors."""
    rows: list[dict[str, Any]] = []
    page = 0
    next_url: str | None = url
    while next_url:
        try:
            body = http.get_json(next_url, params)
        except HttpStatusError as e:
            if e.status == 401:
                raise AuthenticationError(MASSIVE_AUTH_HINT) from None
            if e.status == 403:
                raise AccessDeniedError(f"{label} : {MASSIVE_DENIED_HINT}") from None
            raise
        rows.extend(body.get("results") or [])
        next_url = body.get("next_url")
        params = None  # next_url already carries the parameters and the cursor
        page += 1
        if page % 10 == 0:
            log.info("  %s : %d pages, %d lignes", label, page, len(rows))
    return rows


def write_jsonl_gz(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    """Write rows through `<name>.part`; refuses to overwrite an existing file."""
    if path.exists():
        raise FileExistsError(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    with gzip.open(partial, "wt", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    partial.replace(path)


def run_reference(
    layout: RawLayout,
    http: HttpClient | None,
    *,
    api_base: str,
    today: date,
    start: date,
    snapshots: bool,
    simulation: bool,
    log: logging.Logger,
) -> bool:
    """Fetch missing reference files. A simulation needs no network and writes nothing."""
    started = time.monotonic()
    items = reference_items(layout, api_base, today=today, start=start, snapshots=snapshots)
    todo = [item for item in items if not item.path.exists()]
    log.info(
        "Référentiel Massive : %d fichiers prévus, %d déjà présents, %d à télécharger.",
        len(items),
        len(items) - len(todo),
        len(todo),
    )
    if simulation:
        for item in todo[:10]:
            log.info("  à télécharger : %s", item.path.name)
        if len(todo) > 10:
            log.info("  … et %d autres", len(todo) - 10)
        log.info("Simulation : aucun appel à l'API, rien n'a été écrit.")
        return True
    if http is None:
        raise ValueError("an HTTP client is required outside simulation")
    for i, item in enumerate(todo, 1):
        rows = paginate(http, item.url, item.params, log, item.label)
        write_jsonl_gz(item.path, rows)
        log.info(
            "  [%d/%d] %s : %d lignes (écoulé %s)",
            i,
            len(todo),
            item.label,
            len(rows),
            human_duration(time.monotonic() - started),
        )
    log.info(
        "Référentiel terminé en %s : %s",
        human_duration(time.monotonic() - started),
        layout.reference_dir,
    )
    return True
