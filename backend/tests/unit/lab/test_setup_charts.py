"""Chart of a stock on any day (ADR 0105): the one of the review, up to D-1, whatever D."""

from __future__ import annotations

import copy
import shutil
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from fixtures.lab_factory import NAME
from noam.api import schemas as s
from noam.api.app import ApiConfig, create_app
from noam.api.setup_charts import setup_chart
from noam.core.calendar import xnys
from noam.lab.dataset import Dataset
from noam.lab.review import review_charts
from noam.lab.views import LabNotFound, LabTable
from noam.settings import REPO_ROOT

REVIEWED = date(2024, 11, 14)
STRATEGIES = REPO_ROOT / "strategies"


@pytest.fixture(scope="module")
def table(built: Dataset) -> LabTable:
    return LabTable(built.out, NAME)


def _chart(root: Path, table: LabTable, instrument_id: str, session: date) -> dict[str, Any]:
    store = root / "features" / str(table.manifest["feature_store"])
    chart = setup_chart(table, store, STRATEGIES, xnys(), instrument_id, session)
    s.ReviewChart.model_validate(chart)
    return chart


def test_on_a_reviewed_day_it_is_the_chart_of_the_review(data_root: Path, table: LabTable) -> None:
    store = data_root / "features" / str(table.manifest["feature_store"])
    review = review_charts(table, store, STRATEGIES, xnys(), REVIEWED)
    beside = {
        "previous_session": xnys().previous_session(REVIEWED),
        "next_session": xnys().next_session(REVIEWED),
    }
    for item in review["items"]:
        assert _chart(data_root, table, item["instrument_id"], REVIEWED) == {**item, **beside}


def test_the_last_bars_give_the_horizontal_pivots(data_root: Path, table: LabTable) -> None:
    """The application reads them on the chart: the same as the columns of the table."""
    rows = table.rows.filter(pl.col("session") == REVIEWED)
    assert rows.height
    for row in rows.iter_rows(named=True):
        bars = _chart(data_root, table, row["instrument_id"], REVIEWED)["daily"]
        for n in (3, 5):
            last = bars[-n:]
            assert row[f"pivot{n}"] == pytest.approx(max(b["high"] for b in last), abs=1e-5)
            body = max(max(b["open"], b["close"]) for b in last)
            assert row[f"pivot_body{n}"] == pytest.approx(body, abs=1e-5)


def test_from_a_day_to_the_next(data_root: Path, table: LabTable) -> None:
    """Every day of a stock, kept by the funnel or not, ends the session before."""
    days = xnys().sessions_in_range(table.start, table.end)
    iid = table.rows.filter(pl.col("session") == REVIEWED).item(0, "instrument_id")
    dropped = xnys().next_session(REVIEWED)
    less = copy.copy(table)
    less.rows = table.rows.filter(pl.col("session") != dropped)
    kept = set(less.rows.filter(pl.col("instrument_id") == iid).get_column("session"))
    assert dropped not in kept
    for day in (days[0], REVIEWED, dropped, days[-1]):
        chart = _chart(data_root, less, iid, day)
        assert chart["session"] == day
        assert chart["daily"][-1]["time"] == xnys().previous_session(day).isoformat()
        assert (chart["previous_session"] is None) == (day == days[0])
        assert (chart["next_session"] is None) == (day == days[-1])
        first = chart["verdicts"][0]["key"]
        assert first == "v2_base" if day in kept else first.startswith("v0.")
        assert bool(chart["measures"]) == (day in kept)


def test_it_reads_nothing_of_the_day(data_root: Path, table: LabTable, tmp_path: Path) -> None:
    """The prices of D and later are replaced: the chart does not move."""
    key = str(table.manifest["feature_store"])
    shutil.copytree(data_root / "features" / key, tmp_path / "features" / key)
    iid = table.rows.filter(pl.col("session") == REVIEWED).item(0, "instrument_id")
    day = xnys().next_session(REVIEWED)
    for file in (tmp_path / "features" / key / "buckets").glob("*.parquet"):
        later = pl.col("session") >= day
        pl.read_parquet(file).with_columns(
            pl.when(later).then(pl.col(c) * 3).otherwise(pl.col(c)).alias(c)
            for c in ("open", "high", "low", "close", "volume")
        ).write_parquet(file)
    assert _chart(tmp_path, table, iid, day) == _chart(data_root, table, iid, day)


def test_other_days_and_stocks_are_refused(data_root: Path, table: LabTable) -> None:
    iid = table.rows.item(0, "instrument_id")
    for day in (date(2024, 11, 16), date(2030, 1, 2), date(2017, 1, 3)):
        with pytest.raises(LabNotFound, match="entraînement"):
            _chart(data_root, table, iid, day)
    with pytest.raises(LabNotFound, match="jeu de données"):
        _chart(data_root, table, "tkr:ZZZ:2018-01-31", REVIEWED)


def test_the_route(data_root: Path, table: LabTable) -> None:
    config = ApiConfig(data_root=data_root, db_url="sqlite://", strategies_root=STRATEGIES)
    iid = table.rows.filter(pl.col("session") == REVIEWED).item(0, "instrument_id")
    with TestClient(create_app(config)) as client:
        got = client.get(f"/lab/charts/{iid}/{REVIEWED}")
        assert got.status_code == 200, got.text
        assert got.json()["next_session"] == xnys().next_session(REVIEWED).isoformat()
        assert client.get(f"/lab/charts/{iid}/2024-11-16").status_code == 404
