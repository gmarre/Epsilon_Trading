"""Pre-flight check of every source (port of the S1 kit's 01_tester_connexions.py).

Checks configuration and disk, Massive flat files (S3), Massive REST API, CBOE and
SEC. Downloads only one small daily file to a temporary directory. Every failure
is reported as a line with a clear message; nothing raises to the caller.
"""

from __future__ import annotations

import gzip
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from noam.core.calendar import NEW_YORK
from noam.core.clock import Clock
from noam.data.ingest.errors import (
    MASSIVE_AUTH_HINT,
    MASSIVE_DENIED_HINT,
    AccessDeniedError,
    IngestError,
)
from noam.data.ingest.free_sources import CBOE_FILES, SEC_FILES
from noam.data.ingest.http import HttpClient, HttpStatusError
from noam.data.ingest.layout import FLATFILE_PREFIXES, Dataset, RawLayout
from noam.data.ingest.objectstore import ObjectStore

MIN_FREE_GB = 20  # incremental updates only: the full history is already on the data disk
Echo = Callable[[str], None]


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class CheckReport:
    echo: Echo
    results: list[CheckResult] = field(default_factory=list[CheckResult])
    massive_denied: bool = False

    def note(self, name: str, ok: bool, detail: str = "") -> None:
        self.results.append(CheckResult(name, ok, detail))
        self.echo(f"  [{'OK' if ok else 'ÉCHEC'}] {name}{' — ' + detail if detail else ''}")

    def section(self, title: str) -> None:
        self.echo(f"\n=== {title} ===")

    @property
    def failures(self) -> list[CheckResult]:
        return [r for r in self.results if not r.ok]


def describe_error(error: Exception, report: CheckReport) -> str:
    """Short French message for an exception; remembers Massive denials."""
    if isinstance(error, AccessDeniedError):
        report.massive_denied = True
        return str(error)
    if isinstance(error, IngestError):
        return str(error)
    if isinstance(error, HttpStatusError):
        if error.status == 403:
            report.massive_denied = True
            return f"HTTP 403 — {MASSIVE_DENIED_HINT}"
        if error.status == 401:
            return f"HTTP 401 — {MASSIVE_AUTH_HINT}"
        return f"HTTP {error.status}"
    return f"{type(error).__name__} : {error}"


def _check_disk(layout: RawLayout, start: date, report: CheckReport) -> None:
    report.section("1. Configuration et disque")
    report.note(".env lu", True, f"DATA_ROOT = {layout.data_root}, DATA_START_DATE = {start}")
    free_gb = shutil.disk_usage(layout.data_root).free / 1e9
    report.note(
        f"Espace libre ≥ {MIN_FREE_GB} Go", free_gb >= MIN_FREE_GB, f"{free_gb:,.0f} Go libres"
    )
    probe = layout.data_root / ".test_ecriture"
    try:
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        report.note("Écriture sur DATA_ROOT", True)
    except OSError as e:
        report.note("Écriture sur DATA_ROOT", False, str(e))


def _first_object(store: ObjectStore, dataset: Dataset, month: date) -> tuple[str, int] | None:
    prefix = f"{FLATFILE_PREFIXES[dataset]}{month:%Y}/{month:%m}/"
    return next(iter(store.list_objects(prefix)), None)


def _check_s3(
    store_factory: Callable[[], ObjectStore], start: date, today: date, report: CheckReport
) -> None:
    report.section("2. Flat files S3 Massive")
    try:
        store = store_factory()
        years = sorted(
            p.rstrip("/").rsplit("/", 1)[-1]
            for p in store.list_subprefixes(FLATFILE_PREFIXES["day"])
        )
        report.note(
            "Listing S3",
            bool(years),
            f"années daily : {years[0]} → {years[-1]}" if years else "rien",
        )
        recent = today.replace(day=1) - timedelta(days=1)
        old = start + timedelta(days=31)
        for dataset in ("day", "minute"):
            for label, month in (("récent", recent), ("ancien", old)):
                name = f"{dataset} {label} ({month:%Y-%m})"
                found = _first_object(store, dataset, month)
                if found is None:
                    report.note(name, False, "aucun fichier listé")
                    continue
                key, size = found
                try:
                    store.object_size(key)
                    report.note(f"{name} accessible", True, f"{key} ({size / 1e6:.1f} Mo)")
                except Exception as e:
                    report.note(f"{name} accessible", False, describe_error(e, report))
        sample_month = today - timedelta(days=40)
        found = _first_object(store, "day", sample_month)
        if found is not None:
            with tempfile.TemporaryDirectory() as tmp:
                local = Path(tmp) / "test.csv.gz"
                store.download(found[0], local)
                with gzip.open(local, "rt", encoding="utf-8") as f:
                    lines = [f.readline().strip() for _ in range(3)]
            report.note("Téléchargement d'un fichier daily", True, " | ".join(lines))
    except Exception as e:
        report.note("Accès S3", False, describe_error(e, report))


def _check_rest(http_factory: Callable[[], HttpClient], api_base: str, report: CheckReport) -> None:
    report.section("3. API REST Massive")
    try:
        http = http_factory()
    except Exception as e:
        report.note("Client API", False, describe_error(e, report))
        return
    for name, url, params in (
        (
            "Référentiel tickers radiés",
            f"{api_base}/v3/reference/tickers",
            {"market": "stocks", "active": "false", "limit": 1},
        ),
        ("Splits", f"{api_base}/stocks/v1/splits", {"limit": 1}),
    ):
        try:
            body = http.get_json(url, params)
            ok = bool(body.get("results"))
            report.note(name, ok, "HTTP 200" + ("" if ok else " sans résultat"))
        except Exception as e:
            report.note(name, False, describe_error(e, report))


def _check_free(
    cboe_factory: Callable[[], HttpClient],
    sec_factory: Callable[[], HttpClient],
    report: CheckReport,
) -> None:
    report.section("4. Sources gratuites")
    for name, factory, url in (
        ("CBOE VIX", cboe_factory, CBOE_FILES["VIX_History.csv"]),
        ("SEC EDGAR", sec_factory, SEC_FILES["company_tickers_exchange.json"]),
    ):
        try:
            status = factory().probe(url)
            report.note(name, status == 200, f"HTTP {status}")
        except Exception as e:
            report.note(name, False, describe_error(e, report))


def run_checks(
    layout: RawLayout,
    *,
    start: date,
    api_base: str,
    store_factory: Callable[[], ObjectStore],
    massive_http_factory: Callable[[], HttpClient],
    cboe_http_factory: Callable[[], HttpClient],
    sec_http_factory: Callable[[], HttpClient],
    clock: Clock,
    echo: Echo,
) -> CheckReport:
    report = CheckReport(echo=echo)
    today = clock.now().astimezone(NEW_YORK).date()  # the exchange's day, not the machine's
    _check_disk(layout, start, report)
    _check_s3(store_factory, start, today, report)
    _check_rest(massive_http_factory, api_base, report)
    _check_free(cboe_http_factory, sec_http_factory, report)

    failures = report.failures
    echo("")
    if not failures:
        echo("TOUT EST PRÊT. Les téléchargements peuvent être lancés (noam data download).")
    else:
        echo(f"{len(failures)} point(s) à corriger avant de lancer les téléchargements.")
    if report.massive_denied:
        echo(
            "Massive refuse l'accès. Si l'abonnement a été résilié (prévu vers le 8 janvier), "
            "c'est attendu : les données déjà téléchargées dans DATA_ROOT restent utilisables."
        )
    return report
