from __future__ import annotations

import gzip
import logging
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from noam.data.ingest.http import HttpStatusError, ProgressCallback
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.sec_6k import (
    SixK,
    ex99_file,
    ex99_index_file,
    exhibit_url,
    run_sec_6k,
    run_sec_6k_exhibits,
    sixk_path,
)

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
    # (last + 0.2) - now can exceed 0.2 by a rounding error when the clock has not moved
    assert all(w <= 0.2 + 1e-9 for w in waits)


def test_simulation_writes_nothing_and_rate_is_capped(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    assert run_sec_6k(layout, None, PLAN, rate=4.0, simulation=True, log=LOG)
    assert not any(tmp_path.iterdir())
    with pytest.raises(ValueError, match="rate"):
        run_sec_6k(layout, None, PLAN, rate=6.0, simulation=True, log=LOG)


def _index(*rows: tuple[str, str, str]) -> str:
    """EDGAR filing index page: (description, document, type) per row."""
    body = "".join(
        f'<tr><td scope="row">{i}</td><td scope="row">{desc}</td><td scope="row">'
        f'<a href="/Archives/edgar/data/1737806/000110465919046897/{doc}">{doc}</a></td>'
        f'<td scope="row">{kind}</td><td scope="row">100</td></tr>'
        for i, (desc, doc, kind) in enumerate(rows, start=1)
    )
    return f'<table class="tableFile"><tr><th>Seq</th><th>Type</th></tr>{body}</table>'


def test_exhibit_url_prefers_ex_99_1_and_skips_unreadable_documents() -> None:
    base = "https://www.sec.gov/Archives/edgar/data/1737806/000110465919046897/"
    page = _index(
        ("6-K", "a_6k.htm", "6-K"),
        ("EX-99.2", "a_ex99d2.htm", "EX-99.2"),
        ("EX-99.1", "a_ex99d1.htm", "EX-99.1"),
        ("GRAPHIC", "g1.jpg", "GRAPHIC"),
    )
    assert exhibit_url(page) == base + "a_ex99d1.htm"
    assert exhibit_url(_index(("EX-99", "b.htm", "EX-99"))) == base + "b.htm"
    assert exhibit_url(_index(("EX-99.1", "c.pdf", "EX-99.1"))) is None
    assert exhibit_url(_index(("6-K", "a_6k.htm", "6-K"))) is None


class IndexHttp(FakeHttp):
    def download(
        self, url: str, destination: Path, progress: ProgressCallback | None = None
    ) -> tuple[int, int]:
        self.urls.append(url)
        if url.endswith("-index.htm"):
            body = _index(("EX-99.1", "ex99.htm", "EX-99.1")).encode()
            if "000000002" in url:
                body = _index(("6-K", "only.htm", "6-K")).encode()
        else:
            body = b"<p>Foo Announces Q1 2024 Results</p>"
        destination.write_bytes(body)
        return len(body), len(body)


def test_exhibits_are_downloaded_once_with_their_index(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    plan = pl.DataFrame(
        {"cik": ["0001737806", "0001737806"], "accession": ["0000000001-19-1", "0000000002-19-2"]}
    )
    http = IndexHttp()
    ok = run_sec_6k_exhibits(
        layout, http, plan, rate=5.0, simulation=False, log=LOG, sleep=lambda _: None
    )
    assert ok
    assert len(http.urls) == 3  # two index pages, one exhibit (none in the second filing)
    assert ex99_index_file(layout, "0001737806", "0000000002-19-2").is_file()
    assert not ex99_file(layout, "0001737806", "0000000002-19-2").exists()
    exhibit = ex99_file(layout, "0001737806", "0000000001-19-1")
    assert gzip.decompress(exhibit.read_bytes()) == b"<p>Foo Announces Q1 2024 Results</p>"
    again = IndexHttp()
    run_sec_6k_exhibits(
        layout, again, plan, rate=5.0, simulation=False, log=LOG, sleep=lambda _: None
    )
    assert again.urls == []  # the second filing's index is kept: nothing requested again
