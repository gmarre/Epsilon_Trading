"""Lines drawn by the owner on the charts to label (D84): stored in DATA_ROOT, training only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from noam.api.app import ApiConfig, create_app
from noam.core.clock import FixedClock
from noam.research.registry import default_db_url

CLOCK = FixedClock(datetime(2026, 12, 16, 10, 0, tzinfo=UTC))
CHART = "/lab/drawn-lines/2019-01-17/tkr:CROX:2018-01-31"
A, B = {"date": "2019-01-04", "price": 27.5}, {"date": "2019-01-16", "price": 28.25}


@pytest.fixture
def config(tmp_path: Path) -> ApiConfig:
    return ApiConfig(data_root=tmp_path, db_url=default_db_url(tmp_path), clock=CLOCK)


@pytest.fixture
def client(config: ApiConfig) -> Iterator[TestClient]:
    with TestClient(create_app(config)) as c:
        yield c


def _body(*points: dict[str, Any]) -> dict[str, Any]:
    return {"symbol": "CROX", "points": list(points)}


def test_a_line_is_saved_replaced_and_deleted(client: TestClient) -> None:
    saved = client.put(CHART, json=_body(B, A))  # the two clicks, in any order
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "session": "2019-01-17",
        "instrument_id": "tkr:CROX:2018-01-31",
        "symbol": "CROX",
        "start": A,
        "end": B,
        "drawn_at": "2026-12-16T10:00:00Z",
        "shown_at": None,
        "blind": True,
    }
    client.put(CHART, json=_body(A, {**B, "price": 29.0}))
    items = client.get("/lab/drawn-lines", params={"session": "2019-01-17"}).json()["items"]
    assert [i["end"]["price"] for i in items] == [29.0]
    assert client.get("/lab/drawn-lines", params={"session": "2019-01-18"}).json() == {"items": []}
    assert client.delete(CHART).status_code == 204
    assert client.delete(CHART).status_code == 404
    assert client.get("/lab/drawn-lines").json() == {"items": []}


@pytest.mark.parametrize(
    ("points", "why"),
    [
        ([A, {**A, "price": 30.0}], "dates différentes"),
        ([A, {"date": "2019-01-17", "price": 30.0}], "s'arrête avant"),  # D itself
        ([A], None),
        ([A, B, B], None),
        ([A, {**B, "price": 0}], None),
    ],
)
def test_other_points_are_refused(
    client: TestClient, points: list[dict[str, Any]], why: str | None
) -> None:
    refused = client.put(CHART, json=_body(*points))
    assert refused.status_code == 422
    if why is not None:
        assert why in refused.json()["detail"]


@pytest.mark.parametrize("session", ["2017-12-29", "2023-01-03", "2025-06-02"])
def test_lines_are_for_the_training_only(client: TestClient, session: str) -> None:
    refused = client.put(CHART.replace("2019-01-17", session), json=_body(A, B))
    assert refused.status_code == 422
    assert "entraînement" in refused.json()["detail"]


def test_lines_live_in_the_database_of_data_root(config: ApiConfig) -> None:
    with TestClient(create_app(config)) as first:
        first.put(CHART, json=_body(A, B))
    with TestClient(create_app(config)) as second:
        assert len(second.get("/lab/drawn-lines").json()["items"]) == 1
