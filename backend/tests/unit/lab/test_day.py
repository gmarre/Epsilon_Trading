"""Stock by day and review on the synthetic DATA_ROOT: the day computed again is the trade of
the table, its replay is coherent, and a review never shows the session nor a result."""

from __future__ import annotations

import json
import shutil
from datetime import date, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from fixtures.cli_runner import Cli
from fixtures.lab_factory import END, NAME, build
from noam.api.app import ApiConfig, create_app
from noam.core.calendar import xnys
from noam.lab.dataset import Dataset
from noam.lab.day import DayBuilder
from noam.lab.review import (
    DrawError,
    draw_extra,
    draw_sessions,
    review_charts,
    reviewed_sessions,
)
from noam.lab.views import LabNotFound, LabTable, Reading, dataset_dir
from noam.settings import REPO_ROOT
from noam.strategy.validate import load_strategy

REVIEWED = date(2024, 11, 14)


@pytest.fixture(scope="module")
def table(built: Dataset) -> LabTable:
    return LabTable(built.out, NAME)


@pytest.fixture(scope="module")
def days(data_root: Path, table: LabTable) -> DayBuilder:
    return DayBuilder(data_root, table, xnys())


def _picked(table: LabTable, reading: Reading, count: int = 12) -> list[dict[str, Any]]:
    """Trades of every exit type of the table, then others, spread over the period."""
    col = f"{reading.prefix}_exit_type"
    rows = table.rows.filter(pl.col(f"{reading.prefix}_r_net").is_not_null())
    each = rows.unique(subset=col, keep="first", maintain_order=True)
    spread = rows.gather_every(max(1, rows.height // count))
    return pl.concat([each, spread]).unique(["session", "instrument_id"]).to_dicts()


@pytest.mark.parametrize("signal", ["ent", "sig"])
@pytest.mark.parametrize("pivot", ["pivot3", "pivot5", "pivot_body3", "pivot_line5"])
def test_the_day_is_the_trade_of_the_table(
    table: LabTable, days: DayBuilder, pivot: str, signal: str
) -> None:
    reading = Reading(pivot, signal)
    rows = _picked(table, reading)
    assert rows
    seen: set[str] = set()
    for row in rows:
        day = days.day(row["instrument_id"], row["session"], reading)
        assert day["status"] == "trade"
        assert day["threshold"] == pytest.approx(row[f"{reading.prefix}_threshold"])
        assert len(day["signals"]) == row[f"{pivot}_signals"]
        (entered,) = [s for s in day["signals"] if s["entered"]]
        at = datetime.fromisoformat(entered["time"])
        opening = xnys().session_open(row["session"])
        assert (at - opening).total_seconds() == 60 * row[f"{reading.prefix}_minute"]
        verdicts = {f["id"]: f["verdict"] for f in entered["filters"]}
        assert verdicts["ENT-002"] == row[f"{reading.prefix}_ent002"]
        assert verdicts["ENT-003"] == row[f"{reading.prefix}_ent003"]
        replay = day["replay"]
        assert replay is not None
        trade = replay["trade"]
        assert trade["result_r"] == pytest.approx(row[f"{reading.prefix}_r_net"], abs=1e-12)
        assert trade["exit_time"][:10] == row[f"{reading.prefix}_exit_session"].isoformat()
        seen.add(row[f"{reading.prefix}_exit_type"])
        _check_replay(replay)
    assert seen


def _check_replay(replay: dict[str, Any]) -> None:
    trade, events, stops = replay["trade"], replay["events"], replay["stops"]
    assert events[0]["kind"] == "entry"
    assert events[0]["remaining"] == events[0]["qty"] == trade["shares"]
    assert events[-1]["remaining"] == 0
    assert [e["time"] for e in events] == sorted(e["time"] for e in events)
    sold = [e for e in events if e["price"] is not None and e["kind"] != "entry"]
    assert sum(e["qty"] for e in sold) == trade["shares"]
    average = sum(e["qty"] * e["price"] for e in sold) / trade["shares"]
    assert trade["exit_price"] == pytest.approx(average, rel=1e-9)
    # the orders at the broker cover the shares held, at every instant
    assert all(o["to"] is not None and o["from"] < o["to"] for o in stops)
    for e in events[:-1]:
        held = [
            o for o in stops if o["managed_by"] == "broker" and o["from"] <= e["time"] < o["to"]
        ]
        assert sum(o["qty"] for o in held) == _last_remaining(events, e["time"])
    for b in replay["intraday"]:
        assert trade["entry_time"][:10] <= b["time"][:10] <= trade["exit_time"][:10]
    assert max(b["time"] for b in replay["daily"]) <= END.isoformat()


def _last_remaining(events: list[dict[str, Any]], at: str) -> int:
    return [e for e in events if e["time"] <= at][-1]["remaining"]


def test_a_day_without_entry_has_no_replay(table: LabTable, days: DayBuilder) -> None:
    reading = Reading("pivot5", "ent")
    none = table.rows.filter(pl.col("pivot5_ent_r_net").is_null())
    quiet = none.filter(pl.col("pivot5_signals") == 0)
    refused = none.filter(pl.col("pivot5_signals") > 0)
    for rows, status in ((quiet, "no_breakout"), (refused, "rejected")):
        assert rows.height, status
        row = rows.row(0, named=True)
        day = days.day(row["instrument_id"], row["session"], reading)
        assert (day["status"], day["replay"]) == (status, None)
        assert {b["time"][:10] for b in day["intraday"]} == {row["session"].isoformat()}


def test_the_conditions_are_read_from_the_strategy(table: LabTable, days: DayBuilder) -> None:
    row = table.rows.filter(pl.col("pivot5_sig_r_net").is_not_null()).row(0, named=True)
    day = days.day(row["instrument_id"], row["session"], Reading("pivot5", "sig"))
    texts = {f["id"]: f["when"] for f in day["signals"][0]["filters"]}
    assert texts["ENT-002"].startswith("> ") or texts["ENT-002"].startswith("exempt")
    assert texts["ENT-003"].startswith("≤ 0,")


def test_another_strategy_is_refused(data_root: Path, folder: Path, tmp_path: Path) -> None:
    other = build(data_root, load_strategy(folder), end=REVIEWED, name="changed")
    copy = other.out / "_changed_strategie" / "strategy.yaml"
    copy.write_text(
        copy.read_text(encoding="utf-8").replace("RSI14 >= 45", "RSI14 >= 46"), encoding="utf-8"
    )
    with pytest.raises(LabNotFound, match="stratégie"):
        DayBuilder(data_root, LabTable(other.out, "changed"), xnys())


# --- review ----------------------------------------------------------------------------------


def _review(data_root: Path, table: LabTable) -> dict[str, Any]:
    store = data_root / "features" / str(table.manifest["feature_store"])
    return review_charts(table, store, REPO_ROOT / "strategies", xnys(), REVIEWED)


def test_a_review_is_blind(data_root: Path, table: LabTable) -> None:
    review = _review(data_root, table)
    rows = table.rows.filter(pl.col("session") == REVIEWED)
    assert [i["ticker"] for i in review["items"]] == sorted(rows.get_column("ticker").to_list())
    d1 = xnys().previous_session(REVIEWED).isoformat()
    results = {c["name"] for c in table.dictionary if c["known_at"] != "D-1"}
    for item in review["items"]:
        assert len(item["daily"]) == 70
        assert item["daily"][-1]["time"] == d1
        assert item["daily"][-1]["ma50"] is not None
        assert not results & set(item["measures"])
        base, earlier = item["verdicts"]
        assert base["key"] == "v2_base" and earlier["checks"]
    assert "r_net" not in json.dumps(review, default=str)


def test_a_review_reads_nothing_of_the_day(
    data_root: Path, table: LabTable, tmp_path: Path
) -> None:
    """The prices of D and later are replaced: the charts do not move."""
    key = str(table.manifest["feature_store"])
    shutil.copytree(data_root / "features" / key, tmp_path / "features" / key)
    for file in (tmp_path / "features" / key / "buckets").glob("*.parquet"):
        later = pl.col("session") >= REVIEWED
        pl.read_parquet(file).with_columns(
            pl.when(later).then(pl.col(c) * 3).otherwise(pl.col(c)).alias(c)
            for c in ("open", "high", "low", "close", "volume")
        ).write_parquet(file)
    assert _review(tmp_path, table) == _review(data_root, table)


def _sessions(good: dict[int, int]) -> pl.DataFrame:
    """20 sessions a year, the first `good[year]` ones with a SA of 1."""
    rows = [
        (date(y, 1 + k // 10, 1 + k % 10), 1.0 if k < n else 0.25, 5)
        for y, n in good.items()
        for k in range(20)
    ]
    return pl.DataFrame(rows, schema=["session", "sa_d1", "candidates"], orient="row")


def test_the_draw_is_one_session_a_year_two_of_them_favourable() -> None:
    frame = _sessions({2018: 0, 2019: 2, 2020: 1, 2021: 0, 2022: 3})
    drawn = draw_sessions(frame, range(2018, 2023), seed=1)
    assert drawn.get_column("session").dt.year().to_list() == [2018, 2019, 2020, 2021, 2022]
    assert drawn.filter(pl.col("sa_d1") >= 1).height >= 2
    assert drawn.equals(draw_sessions(frame.reverse(), range(2018, 2023), seed=1))
    others = {draw_sessions(frame, range(2018, 2023), seed=k).item(0, "session") for k in range(9)}
    assert len(others) > 1


def test_an_impossible_draw_is_refused() -> None:
    with pytest.raises(DrawError, match="SA"):
        draw_sessions(_sessions({2018: 0, 2019: 2}), [2018, 2019])
    with pytest.raises(DrawError, match="aucune séance"):
        draw_sessions(_sessions({2018: 1, 2019: 2}), [2018, 2019, 2020])


def test_an_extra_draw_takes_another_sa_of_the_same_year() -> None:
    frame = _sessions({2019: 4, 2020: 4})  # SA 1 then 0.25
    reviewed = [(date(2019, 1, 1), 1.0), (date(2020, 1, 1), 0.25)]
    drawn = draw_extra(frame, reviewed, [2019, 2020], seed=3)
    assert drawn.get_column("session").dt.year().to_list() == [2019, 2020]
    assert drawn.get_column("sa_d1").to_list() == [0.25, 1.0]
    assert drawn.equals(draw_extra(frame.reverse(), reviewed, [2019, 2020], seed=3))
    with pytest.raises(DrawError, match="2019"):
        draw_extra(_sessions({2019: 20}), [(date(2019, 1, 1), 1.0)], [2019])


def test_extra_sessions_are_added_to_the_list(tmp_path: Path) -> None:
    review = tmp_path / "review"
    review.mkdir()
    (review / "sessions.json").write_text(
        json.dumps({"sessions": [{"session": "2019-01-17"}]}), encoding="utf-8"
    )
    (review / "sessions_extra.json").write_text(
        json.dumps({"draws": [{"decision": "D86", "sessions": [{"session": "2019-03-04"}]}]}),
        encoding="utf-8",
    )
    assert reviewed_sessions(tmp_path) == [date(2019, 1, 17), date(2019, 3, 4)]


# --- commands and API --------------------------------------------------------------------------


def test_the_list_to_label_is_never_replaced(cli: Cli, settings: Path, built: Dataset) -> None:
    path = settings / "review" / "sessions.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text('{"sessions": []}', encoding="utf-8")
    try:
        refused = cli(["lab", "sessions"])
        assert refused.exit_code == 1 and "existe déjà" in refused.output
        assert path.read_text(encoding="utf-8") == '{"sessions": []}'
    finally:
        path.unlink()
    # one year only in the synthetic dataset: no draw can hold two favourable years
    assert cli(["lab", "sessions"]).exit_code == 1
    assert not path.exists()


def test_the_seven_reads(data_root: Path, table: LabTable, tmp_path: Path) -> None:
    sessions = data_root / "review" / "sessions.json"
    sessions.parent.mkdir(exist_ok=True)
    sessions.write_text(
        json.dumps({"sessions": [{"session": REVIEWED.isoformat()}]}), encoding="utf-8"
    )
    db = f"sqlite:///{(tmp_path / 'noam.sqlite').as_posix()}"
    config = ApiConfig(data_root=data_root, db_url=db, strategies_root=REPO_ROOT / "strategies")
    row = table.rows.filter(pl.col("pivot3_sig_r_net").is_not_null()).row(0, named=True)
    reading = {"pivot": "pivot3", "signal": "sig"}
    chart = f"/lab/days/{row['instrument_id']}/{row['session']}"
    try:
        with TestClient(create_app(config)) as client:
            head = client.get("/lab/dataset").json()
            assert head["rows"] == table.rows.height
            assert head["reviewed_sessions"] == [REVIEWED.isoformat()]
            assert {c["name"] for c in head["dictionary"]} == set(table.rows.columns)
            for key in table.measures:
                got = client.get(f"/lab/measures/{key}", params=reading)
                empty = table.rows.get_column(key).null_count() == table.rows.height
                assert got.status_code == (404 if empty else 200), (key, got.text)
            for path in ("/lab/correlations", "/lab/regime", "/lab/candidates", chart):
                got = client.get(path, params=reading)
                assert got.status_code == 200, (path, got.text)
            assert client.get(chart, params=reading).json()["replay"] is not None
            review = client.get(f"/lab/review/{REVIEWED}")
            assert review.status_code == 200, review.text
            known = table.rows.filter(pl.col("pivot_line5").is_not_null()).row(0, named=True)
            path = f"/lab/lines/{known['instrument_id']}/{known['session']}"
            got = client.get(path)
            assert got.status_code == 200, got.text
            line = got.json()["lines"][0]
            assert (line["key"], line["end"]["date"]) == ("pivot_line5", known["d1"].isoformat())
            assert line["value"] == pytest.approx(known["pivot_line5"])
            missing = [
                f"/lab/lines/tkr:ZZZ:2018-01-31/{REVIEWED}",
                f"/lab/lines/{known['instrument_id']}/2024-11-16",  # a Saturday
                f"/lab/lines/{known['instrument_id']}/2025-01-06",  # out of the dataset
                "/lab/measures/inconnue",
                "/lab/regime?pivot=pivot9",
                f"/lab/days/tkr:ZZZ:2018-01-31/{REVIEWED}",
                "/lab/review/2024-11-15",
            ]
            for path in missing:
                got = client.get(path)
                assert got.status_code == 404 and got.json()["detail"], path
            assert client.get("/lab/regime", params={"signal": "autre"}).status_code == 422
    finally:
        sessions.unlink()


def test_without_dataset_the_reads_say_so(tmp_path: Path) -> None:
    config = ApiConfig(data_root=tmp_path, db_url="sqlite://")
    assert not dataset_dir(tmp_path).exists()
    with TestClient(create_app(config)) as client:
        got = client.get("/lab/dataset")
        assert got.status_code == 404
        assert "noam lab dataset" in got.json()["detail"]
