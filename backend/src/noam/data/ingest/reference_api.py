"""Massive REST reference data fetched before the subscription ends (P1-03).

Stored raw under `raw/massive/reference/api_<day>/`, add-only:

- `tickers_active_true.jsonl.gz`, `tickers_active_false.jsonl.gz`, `tickers_<day>.jsonl.gz`
  (snapshot), `splits.jsonl.gz`, `dividends.jsonl.gz` (ex-date >= 2016): paginated lists;
- `details/part-NNNNN.jsonl.gz`: ticker details (`/v3/reference/tickers/{ticker}?date=`) of
  every equity-like listing seen in the monthly snapshots or delisted since the start;
- `events/part-NNNNN.jsonl.gz`: ticker-change events (`/vX/reference/tickers/{id}/events`),
  by composite FIGI (a delisted symbol answers 404), by symbol for active listings without
  FIGI.

The request lists are frozen in `manifest_details.jsonl.gz` and `manifest_events.jsonl.gz`
before the first call. Each part (500 requests) is written once, through `.part`; a rerun
skips finished parts and resumes the unfinished `api_*` directory (`complete.json` marks a
finished one). A 404 is recorded as such; 401/403 stop the run.
"""

from __future__ import annotations

import gzip
import json
import logging
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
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
from noam.data.ingest.http import HttpClient, HttpStatusError
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.reference import paginate, write_jsonl_gz
from noam.data.ingest.runlog import human_duration

PART_SIZE = 500
COMPLETE_MARKER = "complete.json"
DIVIDENDS_FROM = "2016-01-01"
# Equity-like types (MAR-001 decides later which ones enter the universe); None = untyped
EQUITY_TYPES: frozenset[str | None] = frozenset({"CS", "ADRC", "OS", "NYRS", "GDR", None})
# US listing venues; the universe keeps XNYS and XNAS by default (exchanges parameter)
VENUES: frozenset[str | None] = frozenset({"XNYS", "XNAS", "XASE", "ARCX", "BATS"})

Row = dict[str, Any]


@dataclass(frozen=True)
class ApiRequest:
    key: str  # stable identity of the request inside its manifest
    path: str  # appended to the API base
    params: Mapping[str, str | int]

    def to_row(self) -> Row:
        return {"key": self.key, "path": self.path, "params": dict(self.params)}

    @staticmethod
    def from_row(row: Mapping[str, Any]) -> ApiRequest:
        return ApiRequest(str(row["key"]), str(row["path"]), dict(row["params"]))


@dataclass(frozen=True)
class ListItem:
    name: str
    path: str
    params: Mapping[str, str | int]


def read_jsonl_gz(path: Path) -> list[Row]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def _identity(row: Mapping[str, Any]) -> str:
    """Listing identity within a symbol: the most specific identifier available."""
    for field in ("share_class_figi", "composite_figi", "cik"):
        if row.get(field):
            return f"{field}:{row[field]}"
    return f"name:{row.get('name') or ''}"


def _equity_listing(row: Mapping[str, Any]) -> bool:
    return row.get("type") in EQUITY_TYPES and row.get("primary_exchange") in VENUES


def detail_requests(
    snapshots: Mapping[date, Sequence[Mapping[str, Any]]],
    delisted: Iterable[Mapping[str, Any]],
    *,
    start: date,
) -> list[ApiRequest]:
    """One details request per (symbol, identity), at the last month-end it was seen.

    Delisted symbols never seen in a snapshot (listed and gone within a month) are asked
    for the day before their delisting.
    """
    last_seen: dict[tuple[str, str], date] = {}
    for day in sorted(snapshots):
        for row in snapshots[day]:
            if _equity_listing(row):
                last_seen[(str(row["ticker"]), _identity(row))] = day
    seen_tickers = {ticker for ticker, _ in last_seen}
    for row in delisted:
        ticker = str(row["ticker"])
        delisted_at = str(row.get("delisted_utc") or "")[:10]
        if ticker in seen_tickers or not delisted_at or not _equity_listing(row):
            continue
        day = date.fromisoformat(delisted_at) - timedelta(days=1)
        if day >= start:
            last_seen[(ticker, _identity(row))] = day
    return [
        ApiRequest(
            f"{ticker}|{identity}|{day.isoformat()}",
            f"/v3/reference/tickers/{ticker}",
            {"date": day.isoformat()},
        )
        for (ticker, identity), day in sorted(last_seen.items())
    ]


def event_requests(
    snapshots: Mapping[date, Sequence[Mapping[str, Any]]], *, latest: date
) -> list[ApiRequest]:
    """Ticker-change events by composite FIGI; by symbol for active listings without one."""
    figis: set[str] = set()
    symbols: set[str] = set()
    for day, rows in snapshots.items():
        for row in rows:
            if not _equity_listing(row):
                continue
            if row.get("composite_figi"):
                figis.add(str(row["composite_figi"]))
            elif day == latest:
                symbols.add(str(row["ticker"]))
    params = {"types": "ticker_change"}
    return [
        ApiRequest(f"figi:{f}", f"/vX/reference/tickers/{f}/events", params) for f in sorted(figis)
    ] + [
        ApiRequest(f"ticker:{s}", f"/vX/reference/tickers/{s}/events", params)
        for s in sorted(symbols)
    ]


def list_items(day: date) -> list[ListItem]:
    tickers = "/v3/reference/tickers"
    base: dict[str, str | int] = {
        "market": "stocks",
        "limit": 1000,
        "order": "asc",
        "sort": "ticker",
    }
    return [
        ListItem("tickers_active_true", tickers, {**base, "active": "true"}),
        ListItem("tickers_active_false", tickers, {**base, "active": "false"}),
        ListItem(f"tickers_{day.isoformat()}", tickers, {**base, "date": day.isoformat()}),
        ListItem("splits", "/stocks/v1/splits", {"limit": 5000, "sort": "execution_date.asc"}),
        ListItem(
            "dividends",
            "/stocks/v1/dividends",
            {"limit": 5000, "ex_dividend_date.gte": DIVIDENDS_FROM},
        ),
    ]


def api_dir(layout: RawLayout, today: date) -> Path:
    """The unfinished `api_*` directory if any (resume), else `api_<today>`."""
    unfinished = [
        p
        for p in sorted(layout.reference_dir.glob("api_*"))
        if p.is_dir() and not (p / COMPLETE_MARKER).exists()
    ]
    return unfinished[-1] if unfinished else layout.reference_dir / f"api_{today.isoformat()}"


def load_snapshots(layout: RawLayout) -> dict[date, list[Row]]:
    return {
        date.fromisoformat(p.name[len("tickers_") : len("tickers_") + 10]): read_jsonl_gz(p)
        for p in sorted(layout.snapshots_dir.glob("tickers_*.jsonl.gz"))
    }


def latest_delisted(layout: RawLayout) -> list[Row]:
    files = sorted(layout.reference_dir.glob("tickers_active_false_*.jsonl.gz"))
    return read_jsonl_gz(files[-1]) if files else []


def frozen_manifest(path: Path, build: Callable[[], list[ApiRequest]]) -> list[ApiRequest]:
    """Read the manifest if it exists, else build and write it (never rewritten)."""
    if path.exists():
        return [ApiRequest.from_row(r) for r in read_jsonl_gz(path)]
    requests = build()
    write_jsonl_gz(path, (r.to_row() for r in requests))
    return requests


def _raise_access(error: HttpStatusError, label: str) -> None:
    if error.status == 401:
        raise AuthenticationError(MASSIVE_AUTH_HINT) from None
    if error.status == 403:
        raise AccessDeniedError(f"{label} : {MASSIVE_DENIED_HINT}") from None


def fetch_one(http: HttpClient, api_base: str, request: ApiRequest) -> Row:
    row = request.to_row()
    try:
        body = http.get_json(api_base + request.path, dict(request.params))
    except HttpStatusError as e:
        _raise_access(e, request.key)
        if e.status != 404:
            raise
        return {**row, "status": 404, "results": None}
    return {**row, "status": 200, "results": body.get("results")}


def part_path(directory: Path, index: int) -> Path:
    return directory / f"part-{index:05d}.jsonl.gz"


def fetch_parts(
    requests: Sequence[ApiRequest],
    directory: Path,
    http_factory: Callable[[], HttpClient],
    *,
    api_base: str,
    workers: int,
    label: str,
    log: logging.Logger,
) -> tuple[int, int]:
    """Fetch the missing parts; returns (requests done in this run, 404 answers)."""
    parts = [requests[i : i + PART_SIZE] for i in range(0, len(requests), PART_SIZE)]
    todo = [(i, p) for i, p in enumerate(parts, 1) if not part_path(directory, i).exists()]
    log.info(
        "%s : %d requêtes, %d lots dont %d à faire.", label, len(requests), len(parts), len(todo)
    )
    local = threading.local()

    def client() -> HttpClient:
        if not hasattr(local, "http"):
            local.http = http_factory()
        return local.http

    def one(request: ApiRequest) -> Row:
        return fetch_one(client(), api_base, request)

    started = time.monotonic()
    done = missing = 0
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for n, (index, part) in enumerate(todo, 1):
            rows = list(pool.map(one, part))  # keeps the manifest order
            write_jsonl_gz(part_path(directory, index), rows)
            done += len(rows)
            missing += sum(1 for r in rows if r["status"] == 404)
            elapsed = time.monotonic() - started
            left = elapsed / n * (len(todo) - n)
            log.info(
                "  %s lot %d/%d : %d requêtes (%d 404) ; écoulé %s, reste ~%s",
                label,
                index,
                len(parts),
                len(rows),
                sum(1 for r in rows if r["status"] == 404),
                human_duration(elapsed),
                human_duration(left),
            )
    return done, missing


def run_reference_api(
    layout: RawLayout,
    http_factory: Callable[[], HttpClient] | None,
    *,
    api_base: str,
    today: date,
    start: date,
    workers: int,
    simulation: bool,
    log: logging.Logger,
) -> bool:
    """Fetch what is missing in the api directory. A simulation calls nothing, writes nothing."""
    started = time.monotonic()
    directory = api_dir(layout, today)
    if (directory / COMPLETE_MARKER).exists():
        log.info("Référentiel API : %s est déjà complet, rien à faire.", directory)
        return True
    snapshots = load_snapshots(layout)
    if not snapshots:
        log.error(
            "Aucun instantané mensuel dans %s : lance d'abord --source reference.",
            layout.snapshots_dir,
        )
        return False
    day = date.fromisoformat(directory.name.removeprefix("api_"))
    details = detail_requests(snapshots, latest_delisted(layout), start=start)
    events = event_requests(snapshots, latest=max(snapshots))
    lists = [item for item in list_items(day) if not (directory / f"{item.name}.jsonl.gz").exists()]
    log.info(
        "Référentiel API Massive → %s : %d listes à télécharger, %d détails, %d événements.",
        directory,
        len(lists),
        len(details),
        len(events),
    )
    if simulation:
        log.info(
            "Simulation : aucun appel à l'API, rien n'a été écrit (~%d requêtes hors listes).",
            len(details) + len(events),
        )
        return True
    if http_factory is None:
        raise ValueError("an HTTP client factory is required outside simulation")
    directory.mkdir(parents=True, exist_ok=True)
    details = frozen_manifest(directory / "manifest_details.jsonl.gz", lambda: details)
    events = frozen_manifest(directory / "manifest_events.jsonl.gz", lambda: events)

    http = http_factory()
    for item in lists:
        rows = paginate(http, api_base + item.path, dict(item.params), log, item.name)
        write_jsonl_gz(directory / f"{item.name}.jsonl.gz", rows)
        log.info("  %s : %d lignes", item.name, len(rows))

    counts: dict[str, tuple[int, int]] = {}
    for label, requests in (("details", details), ("events", events)):
        (directory / label).mkdir(exist_ok=True)
        counts[label] = fetch_parts(
            requests,
            directory / label,
            http_factory,
            api_base=api_base,
            workers=workers,
            label=label,
            log=log,
        )
    summary = {
        "finished_at": today.isoformat(),
        "details": len(details),
        "events": len(events),
        "lists": [item.name for item in list_items(day)],
    }
    marker = directory / COMPLETE_MARKER
    partial = marker.with_name(marker.name + ".part")
    partial.write_text(json.dumps(summary, indent=1), encoding="utf-8")
    partial.replace(marker)
    log.info(
        "Référentiel API terminé en %s : détails %d (404 : %d), événements %d (404 : %d).",
        human_duration(time.monotonic() - started),
        counts["details"][0],
        counts["details"][1],
        counts["events"][0],
        counts["events"][1],
    )
    return True
