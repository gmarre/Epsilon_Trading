from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from noam.data.ingest.layout import RawLayout
from noam.data.ingest.listing import (
    RemoteObject,
    latest_listing,
    new_listing_path,
    read_listing,
    session_of_key,
    write_listing,
)


def test_layout_paths_follow_kit_tree(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    assert layout.dataset_dir("day") == tmp_path / "raw" / "massive" / "day_aggs_v1"
    assert layout.dataset_dir("minute") == tmp_path / "raw" / "massive" / "minute_aggs_v1"
    assert layout.legacy_listing("day").name == "_listing_s3.csv"
    assert layout.snapshots_dir == tmp_path / "raw" / "massive" / "reference" / "instantanes"
    key = "us_stocks_sip/day_aggs_v1/2024/01/2024-01-02.csv.gz"
    assert (
        layout.local_path("day", key)
        == layout.dataset_dir("day") / "2024" / "01" / "2024-01-02.csv.gz"
    )


@pytest.mark.parametrize(
    "key",
    [
        "us_stocks_sip/minute_aggs_v1/2024/01/2024-01-02.csv.gz",  # wrong dataset
        "us_stocks_sip/day_aggs_v1/../../evil.csv.gz",
        "us_stocks_sip/day_aggs_v1/",
    ],
)
def test_layout_rejects_foreign_or_unsafe_keys(tmp_path: Path, key: str) -> None:
    with pytest.raises(ValueError):
        RawLayout(tmp_path).local_path("day", key)


def test_session_of_key() -> None:
    assert session_of_key("x/2024/01/2024-01-02.csv.gz") == date(2024, 1, 2)
    assert session_of_key("x/2024/01/README.txt") is None


def test_listing_roundtrip_keeps_kit_format(tmp_path: Path) -> None:
    path = tmp_path / "_listing_s3.csv"
    objects = [RemoteObject("p/2024/01/2024-01-02.csv.gz", 123, date(2024, 1, 2))]
    write_listing(path, objects)
    assert path.read_text(encoding="utf-8").splitlines()[0] == "cle,taille,date"
    assert read_listing(path) == objects


def test_write_listing_never_overwrites(tmp_path: Path) -> None:
    path = tmp_path / "listing.csv"
    write_listing(path, [])
    with pytest.raises(FileExistsError):
        write_listing(path, [])


def test_latest_listing_prefers_newest_append_only_listing(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    assert latest_listing(layout, "day") is None
    write_listing(layout.legacy_listing("day"), [])
    assert latest_listing(layout, "day") == layout.legacy_listing("day")
    older = new_listing_path(layout, "day", datetime(2026, 12, 1, 8, 0, tzinfo=UTC))
    newer = new_listing_path(layout, "day", datetime(2026, 12, 12, 8, 0, tzinfo=UTC))
    write_listing(newer, [])
    write_listing(older, [])
    assert newer.name == "listing_20261212T080000Z.csv"
    assert latest_listing(layout, "day") == newer
