"""The simulation kept until the dataset is written: reused only with the same key."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from noam.lab.dataset import SimulationCheckpoint, simulation_code_hash


def test_a_checkpoint_is_reused_only_with_the_same_key(tmp_path: Path) -> None:
    results = pl.DataFrame({"session": [1], "x": [2.0]})
    opening = pl.DataFrame({"session": [1], "sa_0930": [0.5]})
    saved = SimulationCheckpoint(tmp_path, "v", {"code": "a"})
    assert saved.read() is None
    saved.write(results, opening)
    again = SimulationCheckpoint(tmp_path, "v", {"code": "a"}).read()
    assert again is not None and again[0].equals(results) and again[1].equals(opening)
    assert SimulationCheckpoint(tmp_path, "v", {"code": "b"}).read() is None
    assert SimulationCheckpoint(tmp_path, "w", {"code": "a"}).read() is None
    saved.remove()
    assert not list((tmp_path / "tmp").iterdir())


def test_the_code_hash_is_stable() -> None:
    assert simulation_code_hash() == simulation_code_hash()


def test_a_duplicated_key_stops_the_build() -> None:
    import pytest

    from noam.lab.dataset import check_unique
    from noam.lab.trades import LabError

    check_unique("ok", pl.DataFrame({"session": [1, 2], "x": [1, 1]}), ["session"])
    with pytest.raises(LabError, match="mesures"):
        check_unique("mesures", pl.DataFrame({"session": [1, 1], "x": [1, 2]}), ["session"])


def test_a_stock_with_two_rows_a_session_is_left_out_over_its_window() -> None:
    from datetime import date

    from noam.core.calendar import xnys
    from noam.lab.dataset import duplicated_windows

    cal = xnys()
    days = cal.sessions_in_range(date(2021, 7, 19), date(2021, 7, 30))
    rows = pl.DataFrame(
        {
            "instrument_id": ["LB"] * len(days) + ["LB", "LB"] + ["OK"] * len(days),
            "session": [*days, days[2], days[4], *days],  # two symbols on the 3rd and 5th
        }
    )
    [w] = duplicated_windows(rows, cal, 252).rows(named=True)
    assert (w["instrument_id"], w["__from"]) == ("LB", days[2])
    assert w["__until"] == cal.session_offset(days[4], 252)
