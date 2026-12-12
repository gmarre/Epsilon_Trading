"""Listings of the Massive flat files (S3 key, size, session date).

CSV format kept from the S1 kit: columns `cle,taille,date`. The kit's
`_listing_s3.csv` is never rewritten; each real download appends a new
timestamped listing under `_listings/`. Readers use the most recent one.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from noam.data.ingest.layout import Dataset, RawLayout

KEY_DATE = re.compile(r"(\d{4}-\d{2}-\d{2})\.csv\.gz$")
LISTING_COLUMNS = ("cle", "taille", "date")


@dataclass(frozen=True)
class RemoteObject:
    """One flat file published by Massive."""

    key: str
    size: int
    session: date


def session_of_key(key: str) -> date | None:
    """Session date encoded in a flat-file key, or None if the key is not a daily file."""
    match = KEY_DATE.search(key)
    if match is None:
        return None
    return date.fromisoformat(match.group(1))


def sort_objects(objects: list[RemoteObject]) -> list[RemoteObject]:
    return sorted(objects, key=lambda o: (o.session, o.key))


def read_listing(path: Path) -> list[RemoteObject]:
    with path.open(encoding="utf-8", newline="") as f:
        return [
            RemoteObject(
                key=row["cle"], size=int(row["taille"]), session=date.fromisoformat(row["date"])
            )
            for row in csv.DictReader(f)
        ]


def write_listing(path: Path, objects: list[RemoteObject]) -> None:
    """Write a new listing. Refuses to overwrite an existing file (append-only archive)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(LISTING_COLUMNS)
        for obj in objects:
            writer.writerow([obj.key, obj.size, obj.session.isoformat()])


def new_listing_path(layout: RawLayout, dataset: Dataset, at: datetime) -> Path:
    """Path of the listing written by a download started at `at` (UTC)."""
    return layout.listings_dir(dataset) / f"listing_{at:%Y%m%dT%H%M%SZ}.csv"


def latest_listing(layout: RawLayout, dataset: Dataset) -> Path | None:
    """Most recent listing: newest file in `_listings/`, else the kit's `_listing_s3.csv`."""
    listings_dir = layout.listings_dir(dataset)
    if listings_dir.is_dir():
        candidates = sorted(listings_dir.glob("listing_*.csv"))
        if candidates:
            return candidates[-1]
    legacy = layout.legacy_listing(dataset)
    return legacy if legacy.is_file() else None
