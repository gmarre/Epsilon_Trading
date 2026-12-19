"""Phase 2 exploration on a synthetic dataset: no DATA_ROOT, no real result."""

from __future__ import annotations

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest

from noam.lab.explore import (
    D85_MEASURES,
    correlation,
    explore,
    ranks,
    rotations,
    stable_years,
    two_sided_p,
    write_exploration,
)
from noam.lab.views import LabTable

YEARS = (2018, 2019, 2020, 2021, 2022)
PER_YEAR = 160


def _column(name: str, group: str = "canal", known_at: str = "D-1") -> dict[str, str]:
    return {"name": name, "group": group, "unit": "ADR", "text": name, "known_at": known_at}


@pytest.fixture
def table(tmp_path: Path) -> LabTable:
    """Five years of 160 trades. `signal` predicts R every year, `noise` does not, `mkt_cap` is
    a D85 measure, `flat` is constant, `sparse` is known on 10 rows only, `later` is known after
    the entry. Two pivots read the same trades."""
    rng = np.random.default_rng(1)
    rows: dict[str, list[Any]] = {k: [] for k in ("session", "instrument_id", "ticker")}
    n = len(YEARS) * PER_YEAR
    signal = rng.normal(size=n)
    result = 0.8 * signal + rng.normal(size=n)
    for y in YEARS:
        for i in range(PER_YEAR):
            rows["session"].append(date(y, 1, 2) + timedelta(days=2 * i))
            rows["instrument_id"].append(f"tkr:S{i}:{y}")
            rows["ticker"].append("APA" if i == 0 else f"S{i:03d}")
    sa = [0.25, 0.5, 1.0, 1.5]
    columns: dict[str, Any] = {
        **rows,
        "sa_d1": [sa[i % 4] for i in range(n)],
        "hr03": [False] * n,
        "signal": signal.tolist(),
        "noise": rng.normal(size=n).tolist(),
        "mkt_cap": rng.normal(size=n).tolist(),
        "flat": [1.0] * n,
        "sparse": [1.0 if i < 10 else None for i in range(n)],
        "later": result.tolist(),
    }
    for pivot in ("pivot5", "pivot3"):
        columns[f"{pivot}_signals"] = [1] * n
        columns[f"{pivot}_ent_r_net"] = result.tolist()
        columns[f"{pivot}_ent_hr04"] = [False] * n
        columns[f"{pivot}_ent_flagged"] = [False] * n
        columns[f"{pivot}_ent_mfe_r"] = [None if i % 50 == 7 else 1.0 for i in range(n)]
    pl.DataFrame(columns).write_parquet(tmp_path / "t.parquet")
    dictionary = [
        _column("session", "identité"),
        *(_column(k) for k in ("signal", "noise", "mkt_cap", "flat", "sparse")),
        _column("later", known_at="after"),
        _column("pivot5_ent_r_net", "pivot pivot5", "after"),
    ]
    manifest = {
        "version": "2",
        "period": {"from": "2018-01-01", "to": "2022-12-31"},
        "periods_touched": ["train"],
        "pivots": ["pivot5", "pivot3"],
        "strategy": {"content_hash": "abc"},
    }
    (tmp_path / "t_colonnes.json").write_text(json.dumps(dictionary), encoding="utf-8")
    (tmp_path / "t_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return LabTable(tmp_path, "t")


def test_ranks_and_correlation() -> None:
    assert ranks(np.array([3.0, 1.0, 1.0, 2.0])).tolist() == [4.0, 1.5, 1.5, 3.0]
    x = np.arange(5.0)
    rho = correlation(x, np.vstack([x, -x, np.ones(5)]))
    assert rho.tolist() == pytest.approx([1.0, -1.0, 0.0])


def test_rotations_move_results_inside_their_year_only() -> None:
    values = np.arange(20.0)
    years = np.array([2018] * 10 + [2019] * 10, dtype=np.int64)
    shifted = rotations(values, years, 50, seed=3)
    for row in shifted:
        assert sorted(row[:10]) == list(range(10))
        assert sorted(row[10:]) == list(range(10, 20))
        assert not np.array_equal(row[:10], values[:10])  # never shifted by 0
    assert np.array_equal(shifted, rotations(values, years, 50, seed=3))


def test_p_value_and_stable_years() -> None:
    assert two_sided_p(0.5, np.array([0.1, -0.6, 0.2, 0.0])) == pytest.approx(2 / 5)
    assert stable_years(0.2, [0.1, -0.1, None, 0.3, 0.0]) == 2
    assert stable_years(0.0, [0.1, 0.2]) == 0


def test_a_measure_that_predicts_every_year_is_good_and_noise_is_not(table: LabTable) -> None:
    found = explore(table, "t", count=200, seed=5)
    tests = {(t.pivot, t.measure): t for t in found.tests}
    good = tests[("pivot5", "signal")]
    assert good.good and good.rho > 0.3 and good.p < 0.01 and good.stable_years == 5
    assert not tests[("pivot5", "noise")].good
    assert tests[("pivot5", "mkt_cap")].d85 == D85_MEASURES["mkt_cap"]
    # constant, too sparse or known after the entry: never tested
    assert {m for _, m in tests} == {"signal", "noise", "mkt_cap"}
    for summary in found.pivots:
        assert summary.tested == 3
        assert summary.counted == len(YEARS) * PER_YEAR - len(YEARS) * PER_YEAR // 50
        assert summary.set_aside == {"at_stop": len(YEARS) * PER_YEAR // 50}
        assert summary.d85_trades == len(YEARS)  # one APA row a year
        assert 0 <= summary.chance_mean < 1 and summary.chance_q95 <= 1


def test_the_same_seed_gives_the_same_exploration(table: LabTable) -> None:
    one = explore(table, "t", count=60, seed=9)
    two = explore(table, "t", count=60, seed=9)
    assert one.tests == two.tests and one.pivots == two.pivots


def test_deciles_overall_by_year_and_by_sa(table: LabTable) -> None:
    found = explore(table, "t", count=20, seed=1)
    frame = pl.DataFrame(found.deciles)
    one = frame.filter((pl.col("pivot") == "pivot5") & (pl.col("measure") == "signal"))
    assert one.filter(pl.col("slice") == "tout").height == 10
    assert sorted(one.filter(pl.col("slice") == "année").get_column("value").unique()) == [
        float(y) for y in YEARS
    ]
    assert sorted(one.filter(pl.col("slice") == "SA").get_column("value").unique()) == [
        0.25,
        0.5,
        1.0,
        1.5,
    ]
    overall = one.filter(pl.col("slice") == "tout").get_column("trades").sum()
    by_year = one.filter(pl.col("slice") == "année").get_column("trades").sum()
    assert overall == by_year == found.pivots[0].counted


def test_the_report_files(table: LabTable, tmp_path: Path) -> None:
    found = explore(table, "t", count=20, seed=1)
    folder = write_exploration(found, tmp_path / "out", "0123456789abcdef", date(2026, 12, 19))
    assert {p.name for p in folder.iterdir()} == {
        "rapport.md",
        "mesures.csv",
        "deciles.csv",
        "manifest.json",
    }
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["measures"] == 5 and manifest["rotations"] == 20
    assert manifest["rules"]["stable_years"] == 4
    with (folder / "mesures.csv").open(encoding="utf-8") as f:
        assert len(list(csv.DictReader(f))) == 6  # 3 measures x 2 pivots
    report = (folder / "rapport.md").read_text(encoding="utf-8")
    assert "jamais dans le dépôt public" in report
    assert "⚠ mkt_cap" in report
    assert "2026-12-19" in report
