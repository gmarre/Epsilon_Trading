"""Paths of the raw archive under DATA_ROOT (same tree as the S1 kit)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal

Dataset = Literal["day", "minute"]
DATASETS: tuple[Dataset, ...] = ("day", "minute")

# S3 prefixes of the Massive flat files.
FLATFILE_PREFIXES: dict[Dataset, str] = {
    "day": "us_stocks_sip/day_aggs_v1/",
    "minute": "us_stocks_sip/minute_aggs_v1/",
}

LEGACY_LISTING_NAME = "_listing_s3.csv"
LISTINGS_DIR_NAME = "_listings"


@dataclass(frozen=True)
class RawLayout:
    """Directory layout of DATA_ROOT used by ingestion."""

    data_root: Path

    @property
    def raw(self) -> Path:
        return self.data_root / "raw"

    @property
    def raw_massive(self) -> Path:
        return self.raw / "massive"

    @property
    def reference_dir(self) -> Path:
        return self.raw_massive / "reference"

    @property
    def snapshots_dir(self) -> Path:
        return self.reference_dir / "instantanes"

    @property
    def cboe_dir(self) -> Path:
        return self.raw / "cboe"

    @property
    def sec_dir(self) -> Path:
        return self.raw / "sec"

    @property
    def logs_dir(self) -> Path:
        return self.data_root / "logs"

    def dataset_dir(self, dataset: Dataset) -> Path:
        """raw/massive/day_aggs_v1 or raw/massive/minute_aggs_v1."""
        return self.raw_massive / PurePosixPath(FLATFILE_PREFIXES[dataset]).name

    def legacy_listing(self, dataset: Dataset) -> Path:
        """Listing written by the S1 kit. Read-only: never rewritten."""
        return self.dataset_dir(dataset) / LEGACY_LISTING_NAME

    def listings_dir(self, dataset: Dataset) -> Path:
        """Append-only listings written by `noam data download`."""
        return self.dataset_dir(dataset) / LISTINGS_DIR_NAME

    def local_path(self, dataset: Dataset, key: str) -> Path:
        """Local file of an S3 key, e.g. .../day_aggs_v1/2024/01/2024-01-02.csv.gz."""
        prefix = FLATFILE_PREFIXES[dataset]
        if not key.startswith(prefix):
            raise ValueError(f"key {key!r} is not under prefix {prefix!r}")
        relative = PurePosixPath(key[len(prefix) :])
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError(f"unsafe S3 key: {key!r}")
        return self.dataset_dir(dataset).joinpath(*relative.parts)
