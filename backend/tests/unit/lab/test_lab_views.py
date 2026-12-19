"""Aggregated views of the dataset: the cases of `app/test/laboratory/candidate_table_test.dart`,
so that the fixtures of the application and the API follow the same rules (ADR 0104)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from noam.lab.views import LabNotFound, LabTable, Reading

ENTERED = Reading("pivot5", "ent")
FIRST = Reading("pivot5", "sig")
CLEAN = Reading("pivot5", "ent", exclude_flagged=True)
N = 100
Make = Callable[..., LabTable]


def _column(name: str, group: str = "canal", unit: str = "ADR") -> dict[str, str]:
    return {"name": name, "group": group, "unit": unit, "text": name, "known_at": "D-1"}


@pytest.fixture
def make(tmp_path: Path) -> Make:
    """100 candidates whose measure `a` grows from 0 to 99, `b` is its opposite, `flag` is true
    on the last quarter. The result is +1 R from 50 on, -1 R below; one row in five has no
    entry. The rows of the sets carry a mark."""

    def table(
        hr03: Iterable[int] = (),
        macro_unknown: Iterable[int] = (),
        hr04: Iterable[int] = (),
        at_stop: Iterable[int] = (),
        flagged: Iterable[int] = (),
        touched: tuple[str, ...] = ("train",),
    ) -> LabTable:
        r = range(N)
        columns: dict[str, Any] = {
            "session": [date(2020, 3, 2) if i % 2 == 0 else date(2021, 6, 1) for i in r],
            "instrument_id": [f"tkr:S{i}:2018-01-31" for i in r],
            "ticker": [f"S{i:02d}" for i in r],
            "sa_d1": [1.0 if i % 2 == 0 else None for i in r],
            "chan5_a": [None if i == 99 else float(i) for i in r],
            "chan5_b": [float(-i) for i in r],
            "flag": [i >= 75 for i in r],
            "hr03": [None if i in macro_unknown else i in hr03 for i in r],
            "pivot5_signals": [0 if i % 10 == 0 else 1 for i in r],
            "pivot5_ent_r_net": [None if i % 5 == 0 else (1.0 if i >= 50 else -1.0) for i in r],
            "pivot5_sig_r_net": [None if i % 10 == 0 else 0.5 for i in r],
        }
        for w in ("ent", "sig"):
            columns[f"pivot5_{w}_hr04"] = [i in hr04 for i in r]
            columns[f"pivot5_{w}_flagged"] = [i in flagged for i in r]
            columns[f"pivot5_{w}_mfe_r"] = [None if i in at_stop else 1.5 for i in r]
        pl.DataFrame(columns).write_parquet(tmp_path / "t.parquet")
        dictionary = [
            _column("session", "identité"),
            _column("chan5_a"),
            _column("chan5_b"),
            _column("flag", unit="vrai/faux"),
            _column("pivot5_ent_r_net", "pivot pivot5"),
        ]
        manifest = {
            "version": "1",
            "period": {"from": "2020-01-01", "to": "2021-12-31"},
            "periods_touched": list(touched),
            "pivots": ["pivot5"],
        }
        (tmp_path / "t_colonnes.json").write_text(json.dumps(dictionary), encoding="utf-8")
        (tmp_path / "t_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return LabTable(tmp_path, "t")

    return table


def _sum(view: dict[str, Any], key: str) -> int:
    return sum(b[key] for b in view["bins"])


def _bounds(view: dict[str, Any]) -> list[tuple[float, float]]:
    return [(b["from"], b["to"]) for b in view["bins"]]


def test_only_the_training_is_read(make: Make) -> None:
    with pytest.raises(LabNotFound, match="entraînement"):
        make(touched=("train", "test"))


def test_no_dataset(tmp_path: Path) -> None:
    with pytest.raises(LabNotFound, match="noam lab dataset"):
        LabTable(tmp_path, "absent")


def test_ten_bins_of_equal_count_with_the_results_of_their_trades(make: Make) -> None:
    view = make().measure("chan5_a", ENTERED)
    assert len(view["bins"]) == 10
    assert (view["missing"], _sum(view, "candidates"), _sum(view, "trades")) == (1, 99, 79)
    first, last = view["bins"][0], view["bins"][-1]
    assert (first["expectancy_r"], first["win_rate"]) == (-1.0, 0.0)
    assert (last["expectancy_r"], last["win_rate"], last["expectancy_se"]) == (1.0, 1.0, 0.0)


def test_a_decile_is_the_same_range_of_values_whatever_the_filter(make: Make) -> None:
    table = make()
    bounds = _bounds(table.measure("chan5_a", ENTERED))
    assert _bounds(table.measure("chan5_a", ENTERED, year=2021)) == bounds
    none = table.measure("chan5_a", ENTERED, sa=0.25)
    assert _bounds(none) == bounds
    assert _sum(none, "candidates") == 0
    assert none["bins"][0]["expectancy_r"] is None
    assert _sum(table.measure("chan5_a", ENTERED, sa=1.0), "candidates") == 50


def test_a_flag_has_two_bins(make: Make) -> None:
    view = make().measure("flag", ENTERED)
    assert [b["candidates"] for b in view["bins"]] == [75, 25]
    assert [b["from"] for b in view["bins"]] == [0, 1]


def test_the_first_signal_and_the_accepted_one_are_two_results(make: Make) -> None:
    table = make()
    assert _sum(table.measure("chan5_b", ENTERED), "trades") == 80
    assert _sum(table.measure("chan5_b", FIRST), "trades") == 90


def test_what_the_results_leave_out(make: Make) -> None:
    """Row 4 carries two marks and is counted once, for the hard rule."""
    table = make(hr03={1}, macro_unknown={2}, hr04={3, 4}, at_stop={4, 6}, flagged={7})

    def out(reading: Reading) -> tuple[int, int, int, int, int]:
        view = table.measure("chan5_b", reading)
        aside = view["set_aside"]
        trades = _sum(view, "trades")
        return aside["hard_rules"], aside["at_stop"], aside["flagged"], trades, view["flagged"]

    assert out(ENTERED) == (4, 1, 0, 75, 1)
    assert out(CLEAN) == (4, 1, 1, 74, 0)
    assert out(FIRST) == (0, 2, 0, 88, 1)
    items = {i["ticker"]: i for i in table.candidates(ENTERED, status="trade")["items"]}
    assert len(items) == 80
    assert items["S04"]["marks"] == ["hr04", "at_stop"]
    assert items["S07"]["marks"] == ["flagged"]
    assert [items[k]["counted"] for k in ("S04", "S07", "S08")] == [False, True, True]
    months = table.months(ENTERED)["months"]
    assert sum(m["trades"] for m in months) == 75
    assert sum(m["set_aside"] for m in months) == 5


def test_the_list_by_status_session_and_month(make: Make) -> None:
    table = make()
    items = {i["ticker"]: i for i in table.candidates(ENTERED)["items"]}
    assert [items[k]["status"] for k in ("S00", "S05", "S07")] == [
        "no_breakout",
        "rejected",
        "trade",
    ]
    assert len(table.candidates(ENTERED, month="2021-06", status="trade")["items"]) == 40
    assert len(table.candidates(ENTERED, session=date(2020, 3, 2))["items"]) == 50


def test_rank_correlations_on_complete_rows(make: Make) -> None:
    view = make().correlations
    assert (view["keys"], view["candidates"]) == (["chan5_a", "chan5_b", "flag"], 99)
    assert view["matrix"][0][0] == pytest.approx(1.0)
    assert view["matrix"][0][1] == pytest.approx(-1.0)
    assert 0.5 < view["matrix"][0][2] < 1.0


def test_months_count_the_sessions_by_size_an_unknown_one_apart(make: Make) -> None:
    months = make().months(ENTERED)["months"]
    assert [m["month"] for m in months] == ["2020-03", "2021-06"]
    assert [m["sessions_by_size"] for m in months] == [{"1.0": 1}, {}]
    assert [m["blocked"] for m in months] == [0, 1]


def test_unknown_names_are_not_found(make: Make) -> None:
    table = make()
    with pytest.raises(LabNotFound, match="mesure"):
        table.measure("pivot5_ent_r_net", ENTERED)  # a result is never a measure
    # the ceiling of a pivot is a measure of that pivot only (D86)
    assert table.pivot_measures("pivot5") == []
    with pytest.raises(LabNotFound, match="pivot"):
        table.months(Reading("pivot9"))
    with pytest.raises(LabNotFound, match="candidat"):
        table.row("tkr:ZZZ:2018-01-31", date(2020, 3, 2))
