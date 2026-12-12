"""Monthly Massive snapshots of the listed universe as one Polars frame."""

from __future__ import annotations

import gzip
import json
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.ingest.layout import RawLayout

SNAPSHOT_COLUMNS = {
    "snap_date": pl.Date,
    "ticker": pl.String,
    "name": pl.String,
    "type": pl.String,
    "exchange": pl.String,
    "cik": pl.String,
    "composite_figi": pl.String,
    "share_class_figi": pl.String,
}


def _rows(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def snapshot_files(layout: RawLayout) -> dict[date, Path]:
    """Monthly snapshots, plus the snapshots of the reference API runs (`api_*`)."""
    files: dict[date, Path] = {}
    for path in sorted(layout.snapshots_dir.glob("tickers_*.jsonl.gz")):
        files[date.fromisoformat(path.name[8:18])] = path
    for path in sorted(layout.reference_dir.glob("api_*/tickers_????-??-??.jsonl.gz")):
        files.setdefault(date.fromisoformat(path.name[8:18]), path)
    return dict(sorted(files.items()))


def frame(rows: list[dict[str, Any]], snap_date: date) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "snap_date": [snap_date] * len(rows),
            "ticker": [r["ticker"] for r in rows],
            "name": [r.get("name") for r in rows],
            "type": [r.get("type") for r in rows],
            "exchange": [r.get("primary_exchange") for r in rows],
            "cik": [r.get("cik") or None for r in rows],
            "composite_figi": [r.get("composite_figi") or None for r in rows],
            "share_class_figi": [r.get("share_class_figi") or None for r in rows],
        },
        schema=SNAPSHOT_COLUMNS,
    )


def load_snapshots(layout: RawLayout) -> pl.DataFrame:
    frames = [frame(_rows(path), day) for day, path in snapshot_files(layout).items()]
    if not frames:
        return pl.DataFrame(schema=SNAPSHOT_COLUMNS)
    return pl.concat(frames).unique(["snap_date", "ticker"], keep="first", maintain_order=True)
