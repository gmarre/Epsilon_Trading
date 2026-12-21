"""State of DATA_ROOT for the Data screen, read-only (ADR 0020).

Counts come from Parquet footers and file listings, never from a full read; they are kept
in memory while the base does not change (the first call reads ~2 500 footers). The integrity
check is `noam data verify` without `--full` (local listing, sizes, gzip headers): its report
goes to `DATA_ROOT/logs/` as with the command.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from threading import Lock
from typing import Any, cast

import polars as pl
import pyarrow.parquet as pq

from noam.core.clock import Clock
from noam.data.base.minute import PART_NAME, minute_base_dir
from noam.data.base.quality import corrections_partition
from noam.data.events.earnings import earnings_path
from noam.data.events.macro import MacroCalendarError, macro_calendar_path, read_macro_calendar
from noam.data.ingest.integrity import run_integrity
from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import reference_dir, universe_partition
from noam.settings import Settings

log = logging.getLogger(__name__)

REPORT_GLOB = "rapport_integrite_*.txt"
CACHE_FILE = Path("tmp") / "api" / "minute_footers.json"  # regenerable
REPORT_NAME = re.compile(r"rapport_integrite_(\d{8})_(\d{6})\.txt$")
PROBLEM = re.compile(
    r"^\s*(manquants|taille différente|fichiers \.part restants|illisibles|"
    r"séances NYSE sans fichier[^:]*)\s*:\s*([1-9]\d*)"
)


class DataNotFound(LookupError):
    """No minute base on DATA_ROOT."""


def _default_start() -> date:
    return cast(date, Settings.model_fields["data_start_date"].default)


@dataclass(frozen=True)
class _Year:
    year: int
    sessions: int
    minute_bars: int
    minute_bytes: int


class DataViews:
    def __init__(self, data_root: Path, clock: Clock) -> None:
        self.data_root = data_root
        self.clock = clock
        self._lock = Lock()
        self._verify_lock = Lock()
        self._cache: tuple[tuple[int, float], dict[str, Any]] | None = None

    # --- GET /data/status -------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        parts = sorted(minute_base_dir(self.data_root).glob(f"date=*/{PART_NAME}"))
        stamp = (len(parts), max((p.stat().st_mtime for p in parts[-3:]), default=0.0))
        with self._lock:
            if self._cache is not None and self._cache[0] == stamp:
                body = self._cache[1]
                return {**body, "integrity": self.integrity()}
        body = self._status(parts)
        with self._lock:
            self._cache = (stamp, body)
        return {**body, "integrity": self.integrity()}

    def _status(self, parts: list[Path]) -> dict[str, Any]:
        if not parts:
            raise DataNotFound(
                f"base minute absente de {self.data_root} : lancez `noam data build minute`"
            )
        years = _minute_years(parts, self.data_root / CACHE_FILE)
        days = [date.fromisoformat(p.parent.name.removeprefix("date=")) for p in parts]
        instruments = self._instruments()
        earnings = self._earnings()
        quality = [
            self._quality(y, earnings.get("by_year", {}))
            for y in sorted(years.values(), key=lambda y: y.year)
        ]
        markers = [
            p
            for p in (
                reference_dir(self.data_root) / "instruments.parquet",
                earnings_path(self.data_root),
                parts[-1] if parts else None,
            )
            if p is not None and p.is_file()
        ]
        updated = max((p.stat().st_mtime for p in markers), default=None)
        return {
            "data_root": str(self.data_root),
            "updated_at": None
            if updated is None
            else datetime.fromtimestamp(updated, UTC).isoformat().replace("+00:00", "Z"),
            "coverage": {
                "sessions": len(days),
                "from": days[0] if days else None,
                "to": days[-1] if days else None,
            },
            "minute": {
                "size_gb": round(sum(y.minute_bytes for y in years.values()) / 1e9, 2),
                "bars": sum(y.minute_bars for y in years.values()),
            },
            "instruments": instruments,
            "earnings": {"count": earnings["count"], "forms": earnings["forms"]},
            "macro": self._macro(),
            "quality": quality,
        }

    def _instruments(self) -> dict[str, Any]:
        path = reference_dir(self.data_root) / "instruments.parquet"
        if not path.is_file():
            return {"count": 0, "delisted_included": False}
        last = pl.read_parquet(path, columns=["last_session"]).get_column("last_session")
        return {
            "count": last.len(),
            "delisted_included": bool((last < last.max()).any()),  # pyright: ignore[reportOperatorIssue]
        }

    def _earnings(self) -> dict[str, Any]:
        path = earnings_path(self.data_root)
        if not path.is_file():
            return {"count": 0, "forms": [], "by_year": {}}
        rows = pl.read_parquet(path, columns=["instrument_id", "session", "form"])
        by_year = {
            int(y): set(cast(list[str], ids))
            for y, ids in rows.group_by(pl.col("session").dt.year())
            .agg(pl.col("instrument_id").unique())
            .iter_rows()
        }
        forms = rows.get_column("form").cast(pl.String).unique().drop_nulls().sort()
        return {"count": rows.height, "forms": forms.to_list(), "by_year": by_year}

    def _macro(self) -> dict[str, Any]:
        path = macro_calendar_path(self.data_root)
        if not path.is_file():
            return {"count": 0, "types": []}
        try:
            frame = read_macro_calendar(path)
        except MacroCalendarError:
            return {"count": 0, "types": []}
        types = frame.get_column("type").unique(maintain_order=True).to_list()
        return {"count": frame.height, "types": types}

    def _quality(self, y: _Year, earnings: dict[int, set[str]]) -> dict[str, Any]:
        universe = universe_partition(self.data_root, y.year)
        per_session = 0
        known = 0.0
        if universe.is_file():
            ids = pl.read_parquet(universe, columns=["instrument_id"]).get_column("instrument_id")
            per_session = round(ids.len() / y.sessions) if y.sessions else 0
            members = set(cast(list[str], ids.unique().to_list()))
            if members:
                known = round(len(members & earnings.get(y.year, set())) / len(members), 3)
        fixed = corrections_partition(self.data_root, y.year)
        jumps = reference_dir(self.data_root) / "split_jumps.parquet"
        excluded = 0
        if jumps.is_file():
            excluded = (
                pl.scan_parquet(jumps)
                .filter((pl.col("session").dt.year() == y.year) & (pl.col("excluded_sessions") > 0))
                .select(pl.len())
                .collect()
                .item()
            )
        return {
            "year": y.year,
            "sessions": y.sessions,
            "universe_per_session": per_session,
            "minute_bars": y.minute_bars,
            "bad_ticks_fixed": pq.read_metadata(fixed).num_rows if fixed.is_file() else 0,
            "earnings_known": known,
            "jumps_excluded": int(excluded),
        }

    # --- integrity --------------------------------------------------------------------------

    def integrity(self) -> dict[str, Any]:
        """The last integrity report of DATA_ROOT/logs (written by `noam data verify`)."""
        reports = sorted((self.data_root / "logs").glob(REPORT_GLOB))
        if not reports:
            return {
                "ok": False,
                "checked_at": None,
                "problems": ["aucune vérification : lancez « Vérifier l'intégrité »"],
                "report": None,
            }
        return _read_report(reports[-1])

    def verify(self, runner: Callable[..., Any] = run_integrity) -> dict[str, Any]:
        """`noam data verify` (without --full); one at a time."""
        if not self._verify_lock.acquire(blocking=False):
            raise RuntimeError("une vérification est déjà en cours")
        try:
            result = runner(
                RawLayout(self.data_root),
                start_date=_default_start(),
                full=False,
                workers=2,
                clock=self.clock,
                log=log,
            )
        finally:
            self._verify_lock.release()
        path = cast(Path | None, result.report_path)
        if path is not None and path.is_file():
            return _read_report(path)
        return {
            "ok": bool(result.ok),
            "checked_at": self.clock.now().astimezone(UTC).isoformat().replace("+00:00", "Z"),
            "problems": _problems(str(result.text)),
            "report": None,
        }


def _minute_years(parts: list[Path], cache: Path | None = None) -> dict[int, _Year]:
    """Sessions, rows (footers) and bytes of base/minute by year. The rows of each partition
    are kept in `cache` (regenerable, outside raw/) by (mtime, size): a restart reads only
    the new or rebuilt partitions."""
    known: dict[str, list[float]] = {}
    if cache is not None and cache.is_file():
        try:
            known = cast(dict[str, list[float]], json.loads(cache.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            known = {}
    fresh: dict[str, list[float]] = {}
    acc: dict[int, list[int]] = {}
    for part in parts:
        name = part.parent.name
        stat = part.stat()
        entry = known.get(name)
        if entry is None or entry[0] != stat.st_mtime or entry[1] != stat.st_size:
            entry = [stat.st_mtime, stat.st_size, pq.read_metadata(part).num_rows]
        fresh[name] = entry
        year = date.fromisoformat(name.removeprefix("date=")).year
        a = acc.setdefault(year, [0, 0, 0])
        a[0] += 1
        a[1] += int(entry[2])
        a[2] += int(entry[1])
    if cache is not None and fresh != known:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(fresh), encoding="utf-8")
        except OSError:
            log.warning("cache des comptes minute non écrit : %s", cache)
    return {y: _Year(y, *a) for y, a in acc.items()}


def _problems(text: str) -> list[str]:
    out: list[str] = []
    section = ""
    for line in text.splitlines():
        if line.startswith("["):
            section = line.split("]")[0] + "]"
            if "pas de listing" in line or "aucun fichier" in line:
                out.append(line.strip())
            continue
        if PROBLEM.match(line):
            out.append(f"{section} {line.strip()}")
    if "RÉSULTAT : OK" not in text and not out:
        out.append("vérification en échec : voir le rapport")
    return out


def _read_report(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    m = REPORT_NAME.search(path.name)
    checked: str | None = None
    if m:
        local = datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S").astimezone()
        checked = local.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return {
        "ok": "RÉSULTAT : OK" in text,
        "checked_at": checked,
        "problems": _problems(text),
        "report": path.name,
    }
