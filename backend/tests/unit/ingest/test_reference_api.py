from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from fixtures.fake_sources import FakeHttp
from noam.data.ingest import reference_api
from noam.data.ingest.errors import AccessDeniedError
from noam.data.ingest.http import HttpStatusError
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.reference import write_jsonl_gz
from noam.data.ingest.reference_api import (
    COMPLETE_MARKER,
    detail_requests,
    event_requests,
    read_jsonl_gz,
    run_reference_api,
)

LOG = logging.getLogger("test")
API = "https://api.test"
JAN, FEB = date(2020, 1, 31), date(2020, 2, 29)


def listing(ticker: str, **fields: Any) -> dict[str, Any]:
    return {"ticker": ticker, "type": "CS", "primary_exchange": "XNAS", **fields}


SNAPSHOTS = {
    JAN: [
        listing("FB", share_class_figi="S1", composite_figi="C1", cik="1"),
        listing("OLD", cik="2", name="Old Co"),
        listing("SPY", type="ETF", primary_exchange="ARCX", composite_figi="C9"),
        listing("WRT", type="WARRANT", composite_figi="C8"),
    ],
    FEB: [
        listing("FB", share_class_figi="S1", composite_figi="C1", cik="1"),
        listing("NEW", type=None, name="New Co"),
    ],
}
DELISTED = [
    {
        "ticker": "OLD",
        "type": "CS",
        "primary_exchange": "XNAS",
        "delisted_utc": "2020-02-10T00:00:00Z",
    },
    {
        "ticker": "FLASH",
        "type": "CS",
        "primary_exchange": "XNYS",
        "delisted_utc": "2020-02-12T00:00:00Z",
        "cik": "7",
    },
    {
        "ticker": "OTC",
        "type": "CS",
        "primary_exchange": None,
        "delisted_utc": "2020-02-12T00:00:00Z",
    },
    {
        "ticker": "GONE",
        "type": "CS",
        "primary_exchange": "XNYS",
        "delisted_utc": "2015-02-12T00:00:00Z",
    },
]


def test_detail_requests_one_per_listing_at_its_last_month_end() -> None:
    requests = detail_requests(SNAPSHOTS, DELISTED, start=date(2017, 1, 1))
    assert [(r.path, r.params["date"]) for r in requests] == [
        ("/v3/reference/tickers/FB", "2020-02-29"),
        ("/v3/reference/tickers/FLASH", "2020-02-11"),  # never in a snapshot: day before
        ("/v3/reference/tickers/NEW", "2020-02-29"),  # untyped listings are kept
        ("/v3/reference/tickers/OLD", "2020-01-31"),
    ]
    assert requests[0].key == "FB|share_class_figi:S1|2020-02-29"


def test_event_requests_by_figi_then_by_symbol_for_active_listings() -> None:
    requests = event_requests(SNAPSHOTS, latest=FEB)
    assert [r.key for r in requests] == ["figi:C1", "ticker:NEW"]
    assert requests[0].path == "/vX/reference/tickers/C1/events"
    assert requests[0].params == {"types": "ticker_change"}


def write_reference(layout: RawLayout) -> None:
    for day, rows in SNAPSHOTS.items():
        write_jsonl_gz(layout.snapshots_dir / f"tickers_{day.isoformat()}.jsonl.gz", rows)
    write_jsonl_gz(layout.reference_dir / "tickers_active_false_2020-03-01.jsonl.gz", DELISTED)


def handler(url: str, params: Mapping[str, str | int] | None) -> Any:
    if "/events" in url:
        return {"results": {"events": [{"type": "ticker_change", "date": "2020-01-01"}]}}
    if url.startswith(f"{API}/v3/reference/tickers/"):
        return {"results": {"ticker": url.rsplit("/", 1)[1], "sic_code": "3571"}}
    return {"results": [{"url": url, "page": 1}]}  # paginated lists: one page


@pytest.fixture
def layout(tmp_path: Path) -> RawLayout:
    layout = RawLayout(tmp_path)
    write_reference(layout)
    return layout


def run(layout: RawLayout, http: FakeHttp | None, *, simulation: bool = False) -> bool:
    return run_reference_api(
        layout,
        None if http is None else (lambda: http),
        api_base=API,
        today=date(2026, 12, 12),
        start=date(2017, 1, 1),
        workers=2,
        simulation=simulation,
        log=LOG,
    )


def files_under(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def test_simulation_calls_nothing_and_writes_nothing(layout: RawLayout) -> None:
    before = files_under(layout.data_root)
    assert run(layout, None, simulation=True)
    assert files_under(layout.data_root) == before


def test_full_run_writes_lists_manifests_parts_and_marker(
    layout: RawLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference_api, "PART_SIZE", 3)
    http = FakeHttp(json_handler=handler, statuses={f"{API}/v3/reference/tickers/FLASH": 404})
    assert run(layout, http)
    api = layout.reference_dir / "api_2026-12-12"
    assert files_under(api) == [
        COMPLETE_MARKER,
        "details/part-00001.jsonl.gz",
        "details/part-00002.jsonl.gz",
        "dividends.jsonl.gz",
        "events/part-00001.jsonl.gz",
        "manifest_details.jsonl.gz",
        "manifest_events.jsonl.gz",
        "splits.jsonl.gz",
        "tickers_2026-12-12.jsonl.gz",
        "tickers_active_false.jsonl.gz",
        "tickers_active_true.jsonl.gz",
    ]
    details = read_jsonl_gz(api / "details/part-00001.jsonl.gz")
    assert [(r["key"].split("|")[0], r["status"]) for r in details] == [
        ("FB", 200),
        ("FLASH", 404),
        ("NEW", 200),
    ]
    assert details[0]["results"]["sic_code"] == "3571"
    assert details[1]["results"] is None
    dividends = [c for c in http.json_calls if c[0].endswith("/stocks/v1/dividends")]
    assert dividends[0][1] == {"limit": 5000, "ex_dividend_date.gte": "2016-01-01"}


def test_rerun_of_a_complete_directory_calls_nothing(layout: RawLayout) -> None:
    http = FakeHttp(json_handler=handler)
    assert run(layout, http)
    api = layout.reference_dir / "api_2026-12-12"
    before = {p: p.stat().st_mtime_ns for p in api.rglob("*")}
    again = FakeHttp(json_handler=handler)
    assert run(layout, again)
    assert again.json_calls == []
    assert {p: p.stat().st_mtime_ns for p in api.rglob("*")} == before


def test_interrupted_run_resumes_without_refetching_finished_parts(
    layout: RawLayout, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reference_api, "PART_SIZE", 2)
    failing = FakeHttp(json_handler=handler, statuses={f"{API}/v3/reference/tickers/NEW": 500})
    with pytest.raises(HttpStatusError):
        run(layout, failing)
    api = layout.reference_dir / "api_2026-12-12"
    assert (api / "details/part-00001.jsonl.gz").exists()
    assert not (api / COMPLETE_MARKER).exists()

    resumed = FakeHttp(json_handler=handler)
    assert run_reference_api(
        layout,
        lambda: resumed,
        api_base=API,
        today=date(2026, 12, 13),  # another day: the unfinished directory is resumed
        start=date(2017, 1, 1),
        workers=1,
        simulation=False,
        log=LOG,
    )
    urls = [url for url, _ in resumed.json_calls]
    assert f"{API}/v3/reference/tickers/FB" not in urls  # part 1 kept
    assert f"{API}/v3/reference/tickers/NEW" in urls
    assert not any(u.endswith("/splits") for u in urls)  # lists already written
    assert (api / COMPLETE_MARKER).exists()
    assert not (layout.reference_dir / "api_2026-12-13").exists()


def test_access_denied_stops_the_run(layout: RawLayout) -> None:
    http = FakeHttp(json_handler=handler, statuses={f"{API}/vX/reference/tickers/C1/events": 403})
    with pytest.raises(AccessDeniedError):
        run(layout, http)
