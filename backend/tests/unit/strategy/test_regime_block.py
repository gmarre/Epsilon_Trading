"""Regime block (strategy/blocks/regime.py): outcomes, activation, SA daily part."""

from __future__ import annotations

import pytest

from noam.features.expr import compile_expression
from noam.strategy.blocks import regime as rb

OUTCOMES = {"0": 1.0, "1": 0.5, "2+": 0.25}


def test_count_outcome_picks_the_exact_key_then_the_open_ended_one() -> None:
    assert rb.count_outcome({"a": False, "b": False}, OUTCOMES) == rb.Resolved("0", 0)
    assert rb.count_outcome({"a": True, "b": False}, OUTCOMES) == rb.Resolved("1", 1)
    assert rb.count_outcome({"a": True, "b": True, "c": True}, OUTCOMES) == rb.Resolved("2+", 3)


def test_an_unknown_condition_makes_the_outcome_unknown() -> None:
    assert rb.count_outcome({"a": None, "b": True}, OUTCOMES) == rb.Resolved(None, None)
    assert rb.activation_outcome(None) == rb.Resolved(None, None)
    assert rb.activation_outcome(True).outcome == "active"


def test_activation_text_substitutes_whole_names_once() -> None:
    conditions = {"weak": "SPY.C < SPY.AVGC20", "weak_vix": "VIX.C > weak"}
    text = rb.activation_text("weak AND WEAK_VIX", conditions)
    assert text == "(SPY.C < SPY.AVGC20) AND (VIX.C > weak)"


def test_sa_expressions_compile_and_follow_the_parameters() -> None:
    texts = rb.sa_expressions({"vix_max": 25})
    assert texts["vix"] == "VIX.C > 25"
    for name, text in texts.items():
        program = compile_expression(text, "daily")
        assert program.kind == ("bool" if name in rb.SA_CONDITIONS else "num")


def test_unknown_sa_parameters_are_refused() -> None:
    with pytest.raises(ValueError, match="inconnus"):
        rb.sa_params({"vix": 20})
    with pytest.raises(ValueError, match="nombre attendu"):
        rb.sa_params({"vix_max": "high"})
