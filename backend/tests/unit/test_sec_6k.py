from __future__ import annotations

import gzip
import logging
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from noam.data.ingest.http import HttpStatusError, ProgressCallback
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.sec_6k import SixK, run_sec_6k, sixk_path

LOG = logging.getLogger("test")
PLAN = pl.DataFrame(
    {
        "cik": ["0001046179", "0001046179", "0000937966"],
        "accession": ["0001046179-24-000010", "0001046179-24-000011", "0000937966-24-000001"],
        "document": ["tsm-20240118x6k.htm", "missing.htm", "form6-k.htm"],
    }
)


class FakeHttp:
    def __init__(self) -> None:
        self.urls: list[str] = []

    def get_json(self, url: str, params: Any = None) -> Any:
        raise NotImplementedError

    def probe(self, url: str, params: Any = None) -> int:
        raise NotImplementedError

    def download(
        self, url: str, destination: Path, progress: ProgressCallback | None = None
    ) -> tuple[int, int]:
        self.urls.append(url)
        if url.endswith("missing.htm"):
            raise HttpStatusError(404, url)
        body = f"<html>{url}</html>".encode()
        destination.write_bytes(body)
        return len(body), len(body)


def test_url_follows_edgar_archives() -> None:
    item = SixK("0001046179", "0001046179-24-000010", "tsm-20240118x6k.htm")
    assert item.url == (
        "https://www.sec.gov/Archives/edgar/data/1046179/000104617924000010/tsm-20240118x6k.htm"
    )


def test_downloads_missing_documents_at_the_given_rate(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    present = SixK("0000937966", "0000937966-24-000001", "form6-k.htm")
    sixk_path(layout, present).parent.mkdir(parents=True)
    sixk_path(layout, present).write_bytes(b"already")
    http = FakeHttp()
    waits: list[float] = []
    ok = run_sec_6k(layout, http, PLAN, rate=5.0, simulation=False, log=LOG, sleep=waits.append)
    assert not ok  # one 404
    assert len(http.urls) == 2  # the present file is skipped
    stored = sixk_path(layout, SixK("0001046179", "0001046179-24-000010", "x"))
    assert gzip.decompress(stored.read_bytes()).startswith(b"<html>https://www.sec.gov/")
    assert sixk_path(layout, present).read_bytes() == b"already"
    assert not list(tmp_path.rglob("*.part")) and not list(tmp_path.rglob("*.tmp"))
    assert all(w <= 0.2 for w in waits)


def test_simulation_writes_nothing_and_rate_is_capped(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    assert run_sec_6k(layout, None, PLAN, rate=4.0, simulation=True, log=LOG)
    assert not any(tmp_path.iterdir())
    with pytest.raises(ValueError, match="rate"):
        run_sec_6k(layout, None, PLAN, rate=6.0, simulation=True, log=LOG)
