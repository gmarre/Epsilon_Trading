"""Paths kept in the data, portable between Windows and Linux (DEP-01)."""

from __future__ import annotations

from pathlib import Path

import pytest

from noam.core.paths import data_path, stored_path
from noam.engine.pass_a import strategy_path
from noam.settings import REPO_ROOT


def test_a_path_under_data_root_is_kept_relative_with_slashes(tmp_path: Path) -> None:
    root = tmp_path / "data"
    assert stored_path(root, root / "runs" / "funnel" / "x") == "runs/funnel/x"
    assert data_path(root, "runs/funnel/x") == root / "runs" / "funnel" / "x"


def test_a_path_outside_data_root_stays_absolute(tmp_path: Path) -> None:
    # Not under tmp_path: on Linux it lies in /tmp, and `tmp` is a DATA_ROOT folder name.
    root, other = tmp_path / "data", Path(tmp_path.anchor) / "elsewhere" / "file.yaml"
    assert stored_path(root, other) == other.as_posix()
    assert data_path(root, stored_path(root, other)) == other


def test_old_absolute_paths_of_another_machine_lead_into_data_root(tmp_path: Path) -> None:
    root = tmp_path / "data"
    windows = r"N:\Epsilon_Trading\NOAM_DATA\runs\funnel\noam\2018-01-01_2022-12-31_1e1c17f391dc"
    linux = "/srv/noam_data/runs/signals/noam/2018"
    assert data_path(root, windows) == root.joinpath(
        "runs", "funnel", "noam", "2018-01-01_2022-12-31_1e1c17f391dc"
    )
    assert data_path(root, linux) == root.joinpath("runs", "signals", "noam", "2018")


def test_an_absolute_path_of_this_machine_under_data_root_is_kept(tmp_path: Path) -> None:
    root = tmp_path / "data"
    assert data_path(root, str(root / "runs" / "2")) == root / "runs" / "2"


def test_a_strategy_given_relative_to_the_cwd_is_kept_relative_to_the_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(REPO_ROOT / "backend")
    relative = Path("..") / "strategies" / "noam_breakout_long" / "strategy.yaml"
    assert strategy_path(relative) == "strategies/noam_breakout_long/strategy.yaml"
