"""Synthetic raw archive for ingestion tests (written under tmp_path, never committed).

Mimics DATA_ROOT/raw as produced by the S1 kit: gzip CSV flat files per session,
`_listing_s3.csv` per dataset, reference / CBOE / SEC files.
"""

from __future__ import annotations

import gzip
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import exchange_calendars as xcals

from noam.data.ingest.layout import FLATFILE_PREFIXES, Dataset, RawLayout
from noam.data.ingest.listing import RemoteObject, write_listing

HEADER = "ticker,volume,open,close,high,low,window_start,transactions"


def csv_gz(rows: int, header: str = HEADER) -> bytes:
    lines = [header] + [
        f"T{i},100,1.0,1.1,1.2,0.9,{1700000000000000000 + i},5" for i in range(rows)
    ]
    return gzip.compress(("\n".join(lines) + "\n").encode("utf-8"), mtime=0)


def flatfile_key(dataset: Dataset, session: date) -> str:
    return f"{FLATFILE_PREFIXES[dataset]}{session:%Y}/{session:%m}/{session.isoformat()}.csv.gz"


def nyse_sessions(start: str, end: str) -> list[date]:
    cal = xcals.get_calendar("XNYS", start="2016-01-01", end="2027-12-31")
    return [ts.date() for ts in cal.sessions_in_range(start, end)]


@dataclass
class RawArchive:
    layout: RawLayout
    objects: dict[Dataset, list[RemoteObject]] = field(
        default_factory=dict[Dataset, list[RemoteObject]]
    )

    def path(self, dataset: Dataset, session: date) -> Path:
        return self.layout.local_path(dataset, flatfile_key(dataset, session))


def build_raw_archive(
    data_root: Path,
    sessions: Iterable[date],
    *,
    datasets: Iterable[Dataset] = ("day", "minute"),
    rows: Callable[[Dataset, date], int] = lambda _ds, _d: 3,
    write_files: bool = True,
    with_side_sources: bool = True,
) -> RawArchive:
    """Write flat files + kit listings for `sessions`; return the archive description."""
    layout = RawLayout(data_root)
    archive = RawArchive(layout)
    session_list = sorted(sessions)
    for dataset in datasets:
        objects: list[RemoteObject] = []
        for session in session_list:
            payload = csv_gz(rows(dataset, session))
            key = flatfile_key(dataset, session)
            objects.append(RemoteObject(key=key, size=len(payload), session=session))
            if write_files:
                path = layout.local_path(dataset, key)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(payload)
        write_listing(layout.legacy_listing(dataset), objects)
        archive.objects[dataset] = objects
    if with_side_sources:
        layout.snapshots_dir.mkdir(parents=True, exist_ok=True)
        for name in ("ticker_types", "tickers_active_true", "tickers_active_false", "splits"):
            (layout.reference_dir / f"{name}_2026-12-07.jsonl.gz").write_bytes(
                gzip.compress(b"{}\n")
            )
        for month_end in ("2026-10-31", "2026-11-30"):
            (layout.snapshots_dir / f"tickers_{month_end}.jsonl.gz").write_bytes(
                gzip.compress(b"{}\n")
            )
        layout.cboe_dir.mkdir(parents=True)
        (layout.cboe_dir / "2026-12-07_VIX_History.csv").write_text("DATE,OPEN\n", encoding="utf-8")
        layout.sec_dir.mkdir(parents=True)
        for name in ("company_tickers_exchange.json", "companyfacts.zip", "submissions.zip"):
            (layout.sec_dir / f"2026-12-07_{name}").write_bytes(b"x")
    return archive


def snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    """{relative path: (size, mtime_ns)} of every file under root, to prove nothing changed."""
    if not root.exists():
        return {}
    return {
        str(p.relative_to(root)): (p.stat().st_size, p.stat().st_mtime_ns)
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }
