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
