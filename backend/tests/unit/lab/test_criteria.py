"""Criteria of the strict funnel as columns of the widened dataset (D87)."""

from __future__ import annotations

import polars as pl

from noam.lab.criteria import STRICT, context_columns, criterion_names, with_context_columns
from noam.settings import REPO_ROOT
from noam.strategy.validate import load_strategy


def _strategy():
    loaded = load_strategy(REPO_ROOT / "strategies" / "breakout_lab")
    assert loaded.strategy is not None
    return loaded.strategy


def test_the_lab_strategy_is_widened_and_keeps_every_strict_criterion() -> None:
    strategy = _strategy()
    momentum = next(st for st in strategy.funnel.stages if st.id == "momentum")
    rules = {c.id: c.when for c in momentum.all}  # pyright: ignore[reportAttributeAccessIssue]
    assert rules == {
        "MOM-001": "RS25 > 0",
        "MOM-002": "MOM_RATING > 75",
        "MOM-003": "ADR20 > 3",
        "TEC-004": "RSI14 >= 50",
    }
    assert criterion_names(strategy) == [
        "noam_tec002",
        "noam_tec003",
        "noam_mom001",
        "noam_mom002",
        "noam_mom003",
        "noam_mom004",
        "noam_tec004",
        "noam_tec005",
    ]
    assert strategy.funnel.context["noam_mom002"] == "MOM_RATING > 85"
    names = [c.name for c in context_columns(strategy)]
    assert names[-1] == STRICT.name and "avgc200" in names and "base_len" not in names


def test_strict_is_the_and_of_the_criteria_with_unknowns() -> None:
    strategy = _strategy()
    criteria = criterion_names(strategy)
    rows = pl.DataFrame(
        {
            "ctx_base_len": [5, 0, 3],
            **{f"ctx_{n}": [True, True, True] for n in criteria},
            "ctx_avgc20": [1.0, 2.0, 3.0],
            "ctx_avgc50": [1.0, 2.0, 3.0],
            "ctx_avgc200": [1.0, 2.0, 3.0],
        }
    ).with_columns(
        pl.Series("ctx_noam_mom004", [True, False, None]),
        pl.Series("ctx_noam_tec005", [True, None, None]),
    )
    out = with_context_columns(rows, strategy)
    assert "ctx_base_len" in out.columns and "noam_mom004" in out.columns
    assert out.get_column(STRICT.name).to_list() == [True, False, None]
