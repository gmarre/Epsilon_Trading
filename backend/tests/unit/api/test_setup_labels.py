"""Labels of the setup review (laboratory, ADR 0104): stored in DATA_ROOT, training only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from noam.api.app import ApiConfig, create_app
from noam.core.clock import FixedClock
from noam.research.registry import default_db_url

CLOCK = FixedClock(datetime(2026, 12, 15, 10, 0, tzinfo=UTC))
CHART = "/lab/labels/2022-11-14/tkr:HIMS:2018-01-31"


@pytest.fixture
def config(tmp_path: Path) -> ApiConfig:
    return ApiConfig(data_root=tmp_path, db_url=default_db_url(tmp_path), clock=CLOCK)


@pytest.fixture
def client(config: ApiConfig) -> Iterator[TestClient]:
    with TestClient(create_app(config)) as c:
        yield c


def _body(answer: str = "yes", *, rules_shown: bool = False) -> dict[str, object]:
    return {"symbol": "HIMS", "answer": answer, "rules_shown": rules_shown}


def test_a_label_is_saved_replaced_and_deleted(client: TestClient) -> None:
    assert client.get("/lab/labels").json() == {"items": []}
    saved = client.put(CHART, json=_body())
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "session": "2022-11-14",
        "instrument_id": "tkr:HIMS:2018-01-31",
        "symbol": "HIMS",
        "answer": "yes",
        "rules_shown": False,
        "labelled_at": "2026-12-15T10:00:00Z",
        "shown_at": None,
        "blind": True,
    }
    client.put(CHART, json=_body("maybe"))
    items = client.get("/lab/labels", params={"session": "2022-11-14"}).json()["items"]
    assert [i["answer"] for i in items] == ["maybe"]
    assert client.get("/lab/labels", params={"session": "2022-11-15"}).json() == {"items": []}
    assert client.delete(CHART).status_code == 204
    assert client.delete(CHART).status_code == 404
    assert client.get("/lab/labels").json() == {"items": []}


def test_a_label_given_with_the_rules_in_sight_never_becomes_blind(client: TestClient) -> None:
    client.put(CHART, json=_body(rules_shown=True))
    assert client.put(CHART, json=_body("no")).json()["rules_shown"] is True


@pytest.mark.parametrize("session", ["2017-12-29", "2023-01-03", "2025-06-02"])
def test_labels_are_for_the_training_only(client: TestClient, session: str) -> None:
    refused = client.put(CHART.replace("2022-11-14", session), json=_body())
    assert refused.status_code == 422
    assert "entraînement" in refused.json()["detail"]


def test_an_unknown_answer_is_refused(client: TestClient) -> None:
    assert client.put(CHART, json=_body("perhaps")).status_code == 422


def test_labels_live_in_the_database_of_data_root(config: ApiConfig, tmp_path: Path) -> None:
    with TestClient(create_app(config)) as first:
        first.put(CHART, json=_body())
    assert (tmp_path / "db" / "noam.sqlite").is_file()
    with TestClient(create_app(config)) as second:
        assert len(second.get("/lab/labels").json()["items"]) == 1
