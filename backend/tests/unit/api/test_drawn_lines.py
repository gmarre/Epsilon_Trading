"""Lines drawn by the owner on the charts to label (D84): stored in DATA_ROOT, training only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from noam.api.app import ApiConfig, create_app
from noam.api.drawn_lines import DrawnLineStore
from noam.core.clock import FixedClock
from noam.research.registry import default_db_url, open_engine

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
        "start": {**A, "snapped": None},  # no flag sent
        "end": {**B, "snapped": None},
        "drawn_at": "2026-12-16T10:00:00Z",
        "shown_at": None,
        "blind": True,
        "kind": "resistance",  # by default
        "role": None,
        "id": 1,
        "ended_at": None,
        "ended": None,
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


def test_each_point_records_whether_it_was_snapped(client: TestClient) -> None:
    saved = client.put(CHART, json=_body({**B, "snapped": False}, {**A, "snapped": True}))
    assert saved.status_code == 200, saved.text
    assert (saved.json()["start"]["snapped"], saved.json()["end"]["snapped"]) == (True, False)
    item = client.get("/lab/drawn-lines").json()["items"][0]
    assert (item["start"]["snapped"], item["end"]["snapped"]) == (True, False)
    refused = client.put(CHART, json=_body({**A, "snapped": "oui"}, B))
    assert refused.status_code == 422


def test_a_table_without_the_flag_is_migrated_in_place(config: ApiConfig) -> None:
    # setup_lines as created before the flag, with one line already drawn
    engine = open_engine(config.db_url)
    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "CREATE TABLE setup_lines (session VARCHAR(10) NOT NULL, "
                "instrument_id VARCHAR(64) NOT NULL, symbol VARCHAR(16) NOT NULL, "
                "start_date VARCHAR(10) NOT NULL, start_price FLOAT NOT NULL, "
                "end_date VARCHAR(10) NOT NULL, end_price FLOAT NOT NULL, "
                "drawn_at VARCHAR(32) NOT NULL, PRIMARY KEY (session, instrument_id))"
            )
        )
        conn.execute(
            sa.text(
                "INSERT INTO setup_lines VALUES ('2019-01-17', 'tkr:CROX:2018-01-31', 'CROX', "
                "'2019-01-04', 27.5, '2019-01-16', 28.25, '2026-12-16T10:00:00+00:00')"
            )
        )
    store = DrawnLineStore(engine, CLOCK)
    DrawnLineStore(engine, CLOCK)  # a second opening changes nothing
    [old] = store.list()
    assert (old.start.price, old.start.snapped, old.end.snapped) == (27.5, None, None)
    with TestClient(create_app(config)) as c:
        new = c.put(CHART, json=_body({**A, "snapped": False}, {**B, "snapped": False}))
        assert new.json()["end"]["snapped"] is False
        history = c.get("/lab/drawn-lines", params={"history": True}).json()["items"]
        assert [(i["kind"], i["ended"]) for i in history] == [
            ("resistance", "replaced"),  # the old one, copied with its instant
            ("resistance", None),
        ]
        assert history[0]["drawn_at"] == "2026-12-16T10:00:00Z"
    with engine.begin() as conn:  # setup_lines is left as it was
        assert conn.execute(
            sa.text("SELECT count(*), max(start_snapped) FROM setup_lines")
        ).one() == (1, None)
    DrawnLineStore(engine, CLOCK)  # nor copied twice
    assert len(store.list(history=True)) == 2


def _slot(kind: str, role: str | None = None) -> dict[str, Any]:
    return {"kind": kind, **({} if role is None else {"role": role})}


def test_a_resistance_and_two_supports_per_chart(client: TestClient) -> None:
    low = {**A, "price": 25.0}, {**B, "price": 25.5}
    assert client.put(CHART, json=_body(A, B)).status_code == 200
    for role in ("consolidation_low", "wider"):
        saved = client.put(CHART, json=_body(*low) | _slot("support", role))
        assert saved.status_code == 200, saved.text
        assert (saved.json()["kind"], saved.json()["role"]) == ("support", role)
    again = client.put(CHART, json=_body(*low) | _slot("support", "wider"))  # drawn again
    assert again.status_code == 200
    items = client.get("/lab/drawn-lines").json()["items"]
    assert sorted((i["kind"], i["role"]) for i in items) == [
        ("resistance", None),
        ("support", "consolidation_low"),
        ("support", "wider"),
    ]
    gone = client.delete(CHART, params={"kind": "support", "role": "wider"})
    assert gone.status_code == 204
    assert client.delete(CHART, params={"kind": "support", "role": "wider"}).status_code == 404
    items = client.get("/lab/drawn-lines").json()["items"]
    assert sorted((i["kind"], i["role"]) for i in items) == [
        ("resistance", None),
        ("support", "consolidation_low"),
    ]
    history = client.get("/lab/drawn-lines", params={"history": True}).json()["items"]
    assert [(i["role"], i["ended"]) for i in history if i["role"] == "wider"] == [
        ("wider", "replaced"),
        ("wider", "deleted"),
    ]


@pytest.mark.parametrize(
    "slot",
    [
        {"kind": "support"},  # no role
        {"kind": "support", "role": "deep"},
        {"kind": "resistance", "role": "wider"},
        {"kind": "trend"},
    ],
)
def test_a_slot_the_chart_does_not_have_is_refused(
    client: TestClient, slot: dict[str, Any]
) -> None:
    assert client.put(CHART, json=_body(A, B) | slot).status_code == 422
    assert client.get("/lab/drawn-lines").json() == {"items": []}
