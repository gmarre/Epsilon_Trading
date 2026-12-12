"""Integrity report of the raw archive (port of the S1 kit's 05_verifier_integrite.py).

Checks, per flat-file dataset (day, minute), against the most recent S3 listing:
missing files, size mismatches, leftover `.part` files, readable gzip with the
expected header and at least one data row, and NYSE sessions without a file.
The daily set is always fully decompressed; the minute set is sampled (one file
per month plus files smaller than half the monthly median) unless `full`.

Read-only on `raw/`: the report and the log are written to `DATA_ROOT/logs/`.
"""

from __future__ import annotations

import codecs
import gzip
import logging
import statistics
import time
import zlib
from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from noam.core.clock import Clock
from noam.data.ingest.layout import DATASETS, Dataset, RawLayout
from noam.data.ingest.listing import RemoteObject, latest_listing, read_listing
from noam.data.ingest.runlog import human_duration, human_size

EXPECTED_COLUMNS = frozenset(
    {"ticker", "volume", "open", "close", "high", "low", "window_start", "transactions"}
)
_CHUNK = 1 << 20
_PROGRESS_EVERY = 500


@dataclass(frozen=True)
class PresentFile:
    session: date
    path: Path
    size: int


@dataclass
class DatasetReport:
    dataset: Dataset
    error: str | None = None
    start: date | None = None
    end: date | None = None
    listed: int = 0
    present: list[PresentFile] = field(default_factory=list[PresentFile])
    missing: list[date] = field(default_factory=list[date])
    size_mismatch: list[date] = field(default_factory=list[date])
    part_files: int = 0
    checked: int = 0
    unreadable: list[tuple[date, str]] = field(default_factory=list[tuple[date, str]])
    sessions_without_file: list[date] | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and not (self.missing or self.size_mismatch or self.unreadable)

    @property
    def volume(self) -> int:
        return sum(p.size for p in self.present)


@dataclass(frozen=True)
class IntegrityResult:
    text: str
    ok: bool
    report_path: Path | None


# --- gzip check ---------------------------------------------------------------------------


def check_gzip(path: Path, full: bool) -> str | None:
    """None if the file is valid, else an error message (kit wording).

    Valid = gzip readable, header contains EXPECTED_COLUMNS, at least one data row.
    With `full`, the whole file is decompressed (gzip CRC and UTF-8 checked to the end).
    """
    try:
        with gzip.open(path, "rb") as f:
            header = f.readline().decode("utf-8").strip().split(",")
            if not EXPECTED_COLUMNS.issubset(header):
                return f"en-tête inattendu : {header}"
            if full:
                decoder = codecs.getincrementaldecoder("utf-8")()
                has_data = False
                while chunk := f.read(_CHUNK):
                    decoder.decode(chunk)
                    has_data = True
                decoder.decode(b"", final=True)
                if not has_data:
                    return "aucune ligne de données"
            elif not f.readline():
                return "aucune ligne de données"
    except (OSError, EOFError, UnicodeDecodeError, zlib.error) as e:
        return f"gzip illisible ou tronqué : {e}"
    return None


def _check_task(task: tuple[Path, bool]) -> str | None:
    return check_gzip(task[0], task[1])


# --- calendar -----------------------------------------------------------------------------


def nyse_sessions(start: date, end: date) -> set[date] | None:
    """NYSE (XNYS) sessions between two dates inclusive, or None if unavailable."""
    try:
        import exchange_calendars as xcals

        # The calendar bounds must enclose the range: exchange_calendars rejects a range
        # bound outside [first session, last session] of the calendar.
        margin = timedelta(days=14)
        calendar = xcals.get_calendar(
            "XNYS", start=(start - margin).isoformat(), end=(end + margin).isoformat()
        )
        sessions = calendar.sessions_in_range(start.isoformat(), end.isoformat())
        return {ts.date() for ts in sessions}
    except Exception:
        return None


# --- per dataset --------------------------------------------------------------------------


def select_minute_sample(present: Sequence[PresentFile]) -> list[PresentFile]:
    """Kit sampling: per month, files < 50 % of the monthly median size, plus the middle file."""
    by_month: dict[tuple[int, int], list[PresentFile]] = defaultdict(list)
    for p in present:
        by_month[(p.session.year, p.session.month)].append(p)
    sample: list[PresentFile] = []
    for group in by_month.values():
        median = statistics.median(p.size for p in group)
        sample.extend(p for p in group if p.size < 0.5 * median)
        sample.append(group[len(group) // 2])
    return sample


def verify_dataset(
    layout: RawLayout,
    dataset: Dataset,
    start_date: date,
    full: bool,
    workers: int,
    log: logging.Logger,
) -> DatasetReport:
    report = DatasetReport(dataset=dataset)
    listing_path = latest_listing(layout, dataset)
    if listing_path is None:
        report.error = f"[{dataset}] pas de listing S3 : lance d'abord noam data download"
        return report
    log.info("  [%s] listing utilisé : %s", dataset, listing_path)
    listing: list[RemoteObject] = [o for o in read_listing(listing_path) if o.session >= start_date]
    if not listing:
        report.error = f"[{dataset}] aucun fichier après {start_date} dans le listing"
        return report

    report.start, report.end, report.listed = listing[0].session, listing[-1].session, len(listing)
    for obj in listing:
        local = layout.local_path(dataset, obj.key)
        if not local.exists():
            report.missing.append(obj.session)
        elif local.stat().st_size != obj.size:
            report.size_mismatch.append(obj.session)
        else:
            report.present.append(PresentFile(obj.session, local, obj.size))
    report.part_files = sum(1 for _ in layout.dataset_dir(dataset).rglob("*.part"))

    sessions = nyse_sessions(report.start, report.end)
    if sessions is not None:
        listed_sessions = {o.session for o in listing}
        report.sessions_without_file = sorted(sessions - listed_sessions)

    to_check = report.present
    if dataset == "minute" and not full:
        to_check = select_minute_sample(report.present)
    decompress_all = dataset == "day" or full
    report.checked = len(to_check)
    report.unreadable = _check_files(to_check, decompress_all, workers, dataset, log)
    return report


def _check_files(
    files: Sequence[PresentFile],
    full: bool,
    workers: int,
    dataset: Dataset,
    log: logging.Logger,
) -> list[tuple[date, str]]:
    started = time.monotonic()
    tasks = [(p.path, full) for p in files]
    errors: list[tuple[date, str]] = []

    def progress(i: int) -> None:
        if i % _PROGRESS_EVERY == 0:
            elapsed = human_duration(time.monotonic() - started)
            log.info("  [%s] %d/%d fichiers contrôlés (%s)", dataset, i, len(tasks), elapsed)

    if workers <= 1 or len(tasks) <= 1:
        for i, (p, task) in enumerate(zip(files, tasks, strict=True), 1):
            err = _check_task(task)
            if err:
                errors.append((p.session, err))
            progress(i)
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            results = pool.map(_check_task, tasks, chunksize=4)
            for i, (p, err) in enumerate(zip(files, results, strict=True), 1):
                if err:
                    errors.append((p.session, err))
                progress(i)
    return errors


# --- report -------------------------------------------------------------------------------


def _extract(dates: Sequence[date], n: int = 5) -> str:
    if not dates:
        return ""
    ordered = sorted(dates)
    text = ", ".join(d.isoformat() for d in ordered[:n])
    return f"({text}{', …' if len(ordered) > n else ''})"


def render_dataset(report: DatasetReport) -> list[str]:
    if report.error is not None:
        return [report.error]
    ds = report.dataset
    lines = [
        f"[{ds}] période {report.start} → {report.end}",
        f"  fichiers chez Massive : {report.listed} ; présents et complets : "
        f"{len(report.present)} ({human_size(report.volume)})",
        f"  manquants : {len(report.missing)} {_extract(report.missing)}",
        f"  taille différente : {len(report.size_mismatch)} {_extract(report.size_mismatch)}",
        f"  fichiers .part restants : {report.part_files}",
        f"  gzip contrôlés : {report.checked} ; illisibles : {len(report.unreadable)} "
        f"{_extract([d for d, _ in report.unreadable])}",
    ]
    if report.sessions_without_file is None:
        lines.append("  calendrier NYSE non vérifié (exchange_calendars indisponible)")
    else:
        absent = report.sessions_without_file
        lines.append(f"  séances NYSE sans fichier chez Massive : {len(absent)} {_extract(absent)}")
    for d, err in report.unreadable[:10]:
        lines.append(f"    {d} : {err}")
    return lines


def _count(directory: Path, pattern: str) -> int:
    return sum(1 for _ in directory.glob(pattern)) if directory.is_dir() else 0


def run_integrity(
    layout: RawLayout,
    *,
    start_date: date,
    datasets: Sequence[Dataset] = DATASETS,
    full: bool = False,
    workers: int = 1,
    clock: Clock,
    log: logging.Logger,
    write_report: bool = True,
) -> IntegrityResult:
    """Build the integrity report; write it to DATA_ROOT/logs unless `write_report` is False."""
    local_now = clock.now().astimezone()
    lines = [
        f"Rapport d'intégrité NOAM — {local_now:%Y-%m-%d %H:%M}",
        f"DATA_ROOT = {layout.data_root}",
        "",
    ]
    ok = True
    for dataset in datasets:
        log.info("Vérification du jeu %s…", dataset)
        report = verify_dataset(layout, dataset, start_date, full, workers, log)
        ok &= report.ok
        lines += render_dataset(report)
        lines.append("")

    lines.append(
        f"[référentiel] {_count(layout.reference_dir, '*.jsonl.gz')} fichiers, "
        f"{_count(layout.snapshots_dir, '*.jsonl.gz')} instantanés mensuels"
    )
    lines.append(f"[CBOE] {_count(layout.cboe_dir, '*.csv')} fichier(s)")
    lines.append(f"[SEC] {_count(layout.sec_dir, '*.*')} fichier(s)")
    lines.append("")
    lines.append(
        "RÉSULTAT : "
        + (
            "OK"
            if ok
            else "PROBLÈMES À CORRIGER (relance noam data download ; "
            "--repair pour remplacer les fichiers de taille différente)"
        )
    )
    text = "\n".join(lines)

    report_path: Path | None = None
    if write_report:
        layout.logs_dir.mkdir(parents=True, exist_ok=True)
        report_path = layout.logs_dir / f"rapport_integrite_{local_now:%Y%m%d_%H%M%S}.txt"
        report_path.write_text(text, encoding="utf-8")
    return IntegrityResult(text=text, ok=ok, report_path=report_path)
