"""D62 period guard and the block registry (P1-07)."""

from __future__ import annotations

from datetime import date

import pytest

from noam.research.periods import LockedPeriodError, check_run_period
from noam.settings import REPO_ROOT
from noam.strategy.registry import MODELS, Registry, missing_implementations, used_blocks
from noam.strategy.schema import Periods
from noam.strategy.validate import load_strategy

PERIODS = Periods.model_validate(
    {
        "warmup_sessions": 252,
        "train": {"from": "2018-01-01", "to": "2022-12-31"},
        "test": {"from": "2023-01-01", "to": "2024-12-31"},
        "validation": {"from": "2025-01-01", "to": "2026-12-31"},
    }
)


def test_a_run_on_train_is_free() -> None:
    use = check_run_period(PERIODS, date(2018, 1, 2), date(2022, 12, 30))
    assert use.touched == ("train",)
    assert not use.counts_as_trial and not use.unlocks_validation


def test_a_run_touching_test_counts_as_a_trial() -> None:
    use = check_run_period(PERIODS, date(2022, 6, 1), date(2023, 1, 3))
    assert use.touched == ("train", "test")
    assert use.counts_as_trial


def test_a_run_touching_validation_is_locked() -> None:
    with pytest.raises(LockedPeriodError, match="--unlock-validation"):
        check_run_period(PERIODS, date(2024, 1, 2), date(2025, 1, 2))
    use = check_run_period(PERIODS, date(2024, 1, 2), date(2025, 1, 2), unlock_validation=True)
    assert use.touched == ("test", "validation")
    assert use.unlocks_validation and use.counts_as_trial


def test_a_reversed_run_is_refused() -> None:
    with pytest.raises(ValueError, match="précède"):
        check_run_period(PERIODS, date(2020, 1, 2), date(2019, 1, 2))


def test_the_registry_knows_every_block_type() -> None:
    assert {"opening_range_breakout", "daily_level_break", "level_breakdown"} <= set(
        MODELS["trigger"]
    )
    assert set(MODELS["stage"]) == {"union", "filter", "rank"}
    assert {"lod", "hod", "expression"} <= set(MODELS["initial_stop"])
    assert {"move_stops_to_be", "trailing_atr", "time_exit"} <= set(MODELS["management"])


def test_missing_implementations_shrink_as_blocks_register() -> None:
    loaded = load_strategy(REPO_ROOT / "strategies" / "_template")
    assert loaded.strategy is not None
    registry = Registry()
    used = used_blocks(loaded.strategy)
    assert ("trigger", "level_breakout") in used
    before = missing_implementations(loaded.strategy, registry)
    registry.register("trigger", "level_breakout", lambda: None)
    after = missing_implementations(loaded.strategy, registry)
    assert set(before) - set(after) == {"trigger/level_breakout"}
    with pytest.raises(KeyError):
        registry.register("trigger", "moon_breakout", lambda: None)
