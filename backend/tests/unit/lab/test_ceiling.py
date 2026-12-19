"""The ceiling above a pivot, known at D-1 (D86)."""

from __future__ import annotations

from datetime import date, timedelta

import polars as pl
import pytest

from noam.lab.ceiling import ceiling_frame
from noam.lab.columns import CEILING_SESSIONS, ceiling_columns, ceiling_names

DAYS = [date(2024, 1, 1) + timedelta(days=i) for i in range(66)]  # D-1 = 64, D = 65


def rows(scale: float = 1.0) -> pl.DataFrame:
    body = [95.0] * 66
    body[3] = 110.0  # out of the 60 sessions up to D-1
    body[20] = body[50] = 104.0  # the highest, twice: the most recent gives the age
    body[60] = 101.0
    body[65] = 200.0  # D itself: never read
    return pl.DataFrame(
        {
            "session": DAYS,
            "instrument_id": ["A"] * 66,
            "open": [b * scale - 1.0 for b in body],
            "close": [b * scale for b in body],
            "adj_factor": [scale] * 66,
        }
    )


def keys(**pivots: float | None) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "session": [DAYS[65]],
            "d1": [DAYS[64]],
            "instrument_id": ["A"],
            "adr20": [2.0],
            **{k: [v] for k, v in pivots.items()},
        },
        schema_overrides=dict.fromkeys(pivots, pl.Float64),
    )


def test_the_ceiling_is_the_highest_body_of_sixty_sessions_up_to_d1() -> None:
    got = ceiling_frame(rows(), keys(p=100.0, low=90.0, high=120.0), ["p", "low", "high"]).row(
        0, named=True
    )
    dist, age, above = ceiling_names("p")
    assert got[dist] == pytest.approx(100 * (104 / 100 - 1) / 2.0)
    assert got[age] == 14
    assert got[above] == 3
    dist, age, above = ceiling_names("low")
    assert got[dist] == pytest.approx(100 * (104 / 90 - 1) / 2.0)
    assert got[above] == CEILING_SESSIONS  # every body of the window
    dist, age, above = ceiling_names("high")
    assert got[dist] < 0  # every body under the pivot
    assert got[above] == 0


def test_the_ceiling_is_at_the_scale_of_d() -> None:
    plain = ceiling_frame(rows(), keys(p=100.0), ["p"])
    split = ceiling_frame(rows(scale=2.0), keys(p=100.0), ["p"])
    assert plain.equals(split)


def test_no_ceiling_without_pivot_adr_or_history() -> None:
    names = list(ceiling_names("p"))
    for got in (
        ceiling_frame(rows(), keys(p=None), ["p"]),
        ceiling_frame(rows(), keys(p=100.0).with_columns(adr20=pl.lit(None, pl.Float64)), ["p"]),
        ceiling_frame(rows().head(10), keys(p=100.0), ["p"]),
    ):
        assert got.select(names).row(0) == (None, None, None)


def test_a_row_after_d1_does_not_change_the_ceiling() -> None:
    whole = ceiling_frame(rows(), keys(p=100.0), ["p"])
    cut = ceiling_frame(rows().head(65), keys(p=100.0), ["p"])  # D dropped
    assert cut.select(ceiling_names("p")).row(0) == (None, None, None)  # no factor of D
    changed = rows().with_columns(
        pl.when(pl.col("session") == DAYS[65]).then(500.0).otherwise(pl.col("close")).alias("close")
    )
    assert ceiling_frame(changed, keys(p=100.0), ["p"]).equals(whole)


def test_the_columns_are_known_at_d1() -> None:
    assert [c.name for c in ceiling_columns("p")] == list(ceiling_names("p"))
    assert {c.known_at for c in ceiling_columns("p")} == {"D-1"}
