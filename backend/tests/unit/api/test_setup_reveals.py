"""Blind review proved by the server (D85, ADR 0105): what was saved before the server showed
the lines of D or the bar of D is blind, and only that."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient

from noam.api.app import ApiConfig, create_app
from noam.api.setup_reveals import RevealStore, is_blind
from noam.research.registry import default_db_url

D = date(2019, 9, 24)
IID = "tkr:AXON:2018-01-31"
T0 = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)


class Ticking:
    """A clock moved by hand."""

    def __init__(self) -> None:
        self.at = T0

    def now(self) -> datetime:
        return self.at

    def to(self, minutes: int) -> str:
        self.at = T0 + timedelta(minutes=minutes)
        return self.at.isoformat().replace("+00:00", "Z")


def test_the_first_instant_of_the_lines_or_of_a_later_bar_ends_the_blind_review() -> None:
    clock = Ticking()
    store = RevealStore(sa.create_engine("sqlite://"), clock)
    assert store.first_shown([(D, IID)]) == {}

    clock.to(1)
    store.bars_shown([(IID, date(2019, 9, 23))])  # the chart of D itself: up to D-1
    assert store.first_shown([(D, IID)]) == {}
    clock.to(2)
    store.lines_shown(IID, date(2019, 9, 25))  # the lines of another day
    store.lines_shown("tkr:CELH:2018-01-31", D)  # another stock
    assert store.first_shown([(D, IID)]) == {}

    clock.to(3)
    store.bars_shown([(IID, date(2019, 9, 27))])  # a later chart shows the bar of D
    clock.to(4)
    store.lines_shown(IID, D)
    store.bars_shown([(IID, date(2019, 9, 27))])  # shown again: the first instant stays
    shown = store.first_shown([(D, IID), (date(2019, 9, 26), IID), (date(2019, 9, 30), IID)])
    assert shown == {
        (D, IID): clock.at - timedelta(minutes=1),
        (date(2019, 9, 26), IID): T0 + timedelta(minutes=3),
    }

    assert is_blind(T0, None)
    assert is_blind(T0, T0 + timedelta(seconds=1))
    assert not is_blind(T0, T0)


@pytest.fixture
def config(tmp_path: Path) -> ApiConfig:
    return ApiConfig(data_root=tmp_path, db_url=default_db_url(tmp_path), clock=Ticking())


def _marks(client: TestClient, route: str) -> list[tuple[Any, Any]]:
    items = client.get(f"/lab/{route}", params={"session": D.isoformat()}).json()["items"]
    return [(i["blind"], i["shown_at"]) for i in items]


def test_labels_lines_and_notes_carry_the_mark_and_keep_it(config: ApiConfig) -> None:
    clock = config.clock
    assert isinstance(clock, Ticking)
    chart = f"{D}/{IID}"
    with TestClient(create_app(config)) as client:
        reveals: RevealStore = client.app.state.services.reveals  # type: ignore[attr-defined]
        clock.to(1)
        label = client.put(
            f"/lab/labels/{chart}", json={"symbol": "AXON", "answer": "yes", "rules_shown": False}
        )
        assert (label.json()["blind"], label.json()["shown_at"]) == (True, None)
        clock.to(2)
        points = [{"date": "2019-09-11", "price": 206.07}, {"date": "2019-09-23", "price": 201.82}]
        client.put(f"/lab/drawn-lines/{chart}", json={"symbol": "AXON", "points": points})

        shown = clock.to(3)  # the answer is given: the application asks for the lines
        reveals.lines_shown(IID, D)

        clock.to(4)  # a line moved and a note written after: not blind
        note = client.put(f"/lab/notes/{chart}", json={"symbol": "AXON", "comment": "drapeau"})
        assert (note.json()["blind"], note.json()["shown_at"]) == (False, shown)
        assert _marks(client, "labels") == [(True, shown)]
        assert _marks(client, "drawn-lines") == [(True, shown)]
        clock.to(5)
        client.put(f"/lab/drawn-lines/{chart}", json={"symbol": "AXON", "points": points})
        assert _marks(client, "drawn-lines") == [(False, shown)]

        # what the application says still counts: a label it marks seen is never blind
        other = f"{D}/tkr:CELH:2018-01-31"
        told = client.put(
            f"/lab/labels/{other}", json={"symbol": "CELH", "answer": "no", "rules_shown": True}
        )
        assert told.json()["blind"] is False

    with TestClient(create_app(config)) as client:  # a restart, or a reload of the page
        assert _marks(client, "labels") == [(True, shown), (False, None)]
        assert _marks(client, "notes") == [(False, shown)]
