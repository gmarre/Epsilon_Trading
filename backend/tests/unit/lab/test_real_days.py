"""The days served by the API against the real dataset (reads DATA_ROOT). Messages hold no
result: which rows differ, never by how much."""

from __future__ import annotations

import random

import polars as pl
import pytest

from noam.api import schemas as s
from noam.core.calendar import xnys
from noam.lab.day import DayBuilder
from noam.lab.views import LabNotFound, LabTable, Reading, dataset_dir
from noam.settings import get_settings

PER_EXIT = 3


@pytest.mark.data
@pytest.mark.parametrize("pivot", ["pivot3", "pivot5", "pivot_base"])
def test_the_replay_gives_the_result_of_the_table(pivot: str) -> None:
    root = get_settings().data_root
    try:
        table = LabTable(dataset_dir(root), "candidates_v1")
    except LabNotFound as exc:
        pytest.skip(str(exc))
    days = DayBuilder(root, table, xnys())
    reading = Reading(pivot, "sig")
    prefix = reading.prefix
    rng = random.Random(7)
    rows = table.rows.filter(pl.col(f"{prefix}_r_net").is_not_null())
    picked = [
        group.row(rng.randrange(group.height), named=True)
        for group in rows.partition_by(f"{prefix}_exit_type", maintain_order=True)
        for _ in range(PER_EXIT)
    ]
    wrong: list[str] = []
    for row in picked:
        day = days.day(row["instrument_id"], row["session"], reading)
        s.LabDay.model_validate(day)
        replay, name = day["replay"], f"{row['ticker']} {row['session']}"
        if row[f"{prefix}_mfe_r"] is None:  # filled at its stop or under it
            if replay is not None:
                wrong.append(f"{name} : rejeu inattendu")
        elif replay is None:
            wrong.append(f"{name} : pas de rejeu")
        elif abs(replay["trade"]["result_r"] - row[f"{prefix}_r_net"]) > 1e-9:
            wrong.append(f"{name} : autre résultat")
    assert not wrong, wrong
