from __future__ import annotations

import gzip
import json
import logging
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from fixtures.fake_sources import FakeHttp
from fixtures.ingest_factory import snapshot_tree
from noam.data.ingest.errors import AccessDeniedError, AuthenticationError
from noam.data.ingest.free_sources import CBOE_FILES, SEC_FILES, run_free_sources
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.reference import month_ends, paginate, run_reference

LOG = logging.getLogger("test.reference")
API = "https://api.example.test"
TODAY = date(2026, 12, 12)


def massive_handler(url: str, params: Mapping[str, str | int] | None) -> Any:
    """Two pages for every endpoint: page 1 links to `<url>?cursor=2`."""
    if url.endswith("?cursor=2"):
        return {"results": [{"page": 2}]}
    label = dict(params or {}).get("date", "now")
    return {"results": [{"page": 1, "label": label}], "next_url": url + "?cursor=2"}


def read_jsonl_gz(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def test_month_ends_cut_at_today() -> None:
    assert month_ends(date(2026, 10, 15), TODAY) == [
        date(2026, 10, 31),
        date(2026, 11, 30),
        date(2026, 12, 12),
    ]
    assert len(month_ends(date(2017, 1, 1), date(2026, 12, 7))) == 120


def test_paginate_follows_next_url_without_resending_params() -> None:
    http = FakeHttp(json_handler=massive_handler)
    rows = paginate(http, f"{API}/x", {"limit": 1}, LOG, "x")
    assert rows == [{"page": 1, "label": "now"}, {"page": 2}]
    assert http.json_calls == [(f"{API}/x", {"limit": 1}), (f"{API}/x?cursor=2", None)]


@pytest.mark.parametrize(
    ("status", "error"), [(401, AuthenticationError), (403, AccessDeniedError)]
)
def test_paginate_translates_auth_errors(status: int, error: type[Exception]) -> None:
    http = FakeHttp(json_handler=massive_handler, statuses={f"{API}/x": status})
    with pytest.raises(error):
        paginate(http, f"{API}/x", None, LOG, "x")


def test_reference_downloads_then_is_idempotent(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    http = FakeHttp(json_handler=massive_handler)
    kwargs: dict[str, Any] = {
        "api_base": API,
        "today": TODAY,
        "start": date(2026, 11, 1),
        "snapshots": True,
        "simulation": False,
        "log": LOG,
    }
    assert run_reference(layout, http, **kwargs)
    names = sorted(p.name for p in layout.reference_dir.glob("*.jsonl.gz"))
    assert names == [
        "splits_2026-12-12.jsonl.gz",
        "ticker_types_2026-12-12.jsonl.gz",
        "tickers_active_false_2026-12-12.jsonl.gz",
        "tickers_active_true_2026-12-12.jsonl.gz",
    ]
    snaps = sorted(p.name for p in layout.snapshots_dir.glob("*.jsonl.gz"))
    assert snaps == ["tickers_2026-11-30.jsonl.gz", "tickers_2026-12-12.jsonl.gz"]
    assert (
        read_jsonl_gz(layout.snapshots_dir / "tickers_2026-11-30.jsonl.gz")[0]["label"]
        == "2026-11-30"
    )
    before = snapshot_tree(tmp_path)
    second = FakeHttp(json_handler=massive_handler)
    assert run_reference(layout, second, **kwargs)
    assert second.json_calls == []
    assert snapshot_tree(tmp_path) == before


def test_reference_simulation_needs_no_network_and_writes_nothing(tmp_path: Path) -> None:
    assert run_reference(
        RawLayout(tmp_path),
        None,
        api_base=API,
        today=TODAY,
        start=date(2017, 1, 1),
        snapshots=True,
        simulation=True,
        log=LOG,
    )
    assert list(tmp_path.iterdir()) == []


def test_free_sources_download_then_idempotent(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    files = dict.fromkeys([*CBOE_FILES.values(), *SEC_FILES.values()], b"payload")
    cboe, sec = FakeHttp(files=files), FakeHttp(files=files)
    kwargs: dict[str, Any] = {"today": TODAY, "include_sec": True, "simulation": False, "log": LOG}
    assert run_free_sources(layout, cboe_http=cboe, sec_http=sec, **kwargs)
    assert sorted(p.name for p in layout.cboe_dir.iterdir()) == ["2026-12-12_VIX_History.csv"]
    assert len(list(layout.sec_dir.iterdir())) == 3
    again = FakeHttp(files=files)
    assert run_free_sources(layout, cboe_http=again, sec_http=again, **kwargs)
    assert again.downloads == []


def test_free_sources_incomplete_download_leaves_nothing(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    url = CBOE_FILES["VIX_History.csv"]
    http = FakeHttp(files={url: b"short"}, expected_sizes={url: 999})
    ok = run_free_sources(
        layout,
        cboe_http=http,
        sec_http=None,
        today=TODAY,
        include_sec=False,
        simulation=False,
        log=LOG,
    )
    assert not ok
    assert list(layout.cboe_dir.iterdir()) == []


def test_free_sources_sec_403_is_reported(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    files = dict.fromkeys([*CBOE_FILES.values(), *SEC_FILES.values()], b"x")
    sec = FakeHttp(files=files, statuses=dict.fromkeys(SEC_FILES.values(), 403))
    ok = run_free_sources(
        layout,
        cboe_http=FakeHttp(files=files),
        sec_http=sec,
        today=TODAY,
        include_sec=True,
        simulation=False,
        log=LOG,
    )
    assert not ok
    assert not layout.sec_dir.exists() or list(layout.sec_dir.iterdir()) == []


def test_free_sources_simulation_writes_nothing(tmp_path: Path) -> None:
    assert run_free_sources(
        RawLayout(tmp_path),
        cboe_http=None,
        sec_http=None,
        today=TODAY,
        include_sec=True,
        simulation=True,
        log=LOG,
    )
    assert list(tmp_path.iterdir()) == []
