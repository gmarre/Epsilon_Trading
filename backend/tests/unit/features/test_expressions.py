"""Parser and compiler of the expression language: grammar, errors, spaces."""

from __future__ import annotations

import pytest

from fixtures.features_factory import bars, frame
from noam.features.evaluate import evaluate
from noam.features.expr import ExpressionError, compile_expression, parse, to_text


def test_canonical_text() -> None:
    assert to_text(parse("c>avgc20 and  (spy.c > SPY.AVGC50)")) == (
        "(C > AVGC20) AND (SPY.C > SPY.AVGC50)"
    )
    assert to_text(parse("1 + 2 * 3")) == "1 + (2 * 3)"
    assert to_text(parse("Rank_Pct(PERF126) >= 90")) == "rank_pct(PERF126) >= 90"


def test_precedence_and_unary_minus() -> None:
    df = frame(bars("A", [2.0]))
    out = evaluate(
        df,
        {
            "a": compile_expression("1 + 2 * 3"),
            "b": compile_expression("(1 + 2) * 3"),
            "c": compile_expression("-C * 2"),
            "d": compile_expression("NOT C > 1 OR C > 1 AND C < 1"),
        },
    )
    assert (out["a"][0], out["b"][0]) == (7.0, 9.0)
    assert out["c"][0] == -4.0
    assert out["d"][0] is False


def test_chained_comparison_is_a_conjunction() -> None:
    df = frame(bars("A", [3.0, 2.0, 1.0]))
    assert evaluate(df, {"x": compile_expression("C1 > C > 1")})["x"].to_list() == [
        None,
        True,
        False,
    ]


def test_booleans_count_one_in_a_sum() -> None:
    df = frame(bars("A", [5.0]))
    expr = "(C > 1) + (C > 2) + (C > 10)"
    assert evaluate(df, {"x": compile_expression(expr)})["x"][0] == 2.0


def test_functions() -> None:
    df = frame(bars("A", [1.0, 2.0, 3.0, 4.0]))
    out = evaluate(
        df,
        {
            "slope": compile_expression("slope(C, 2)"),
            "count": compile_expression("count(C > C1, 3)"),
            "max": compile_expression("max(C, 2)"),
            "ema": compile_expression("ema(C, 2)"),
        },
    )
    assert out["slope"].to_list() == [None, None, 2.0, 1.0]
    assert out["count"].to_list() == [None, None, None, 3]
    assert out["max"].to_list() == [None, 2.0, 3.0, 4.0]
    assert out["ema"].to_list()[-1] == pytest.approx(2 / 3 * 4 + 1 / 3 * (2 / 3 * 3 + 1 / 3 * 1.5))


@pytest.mark.parametrize(
    ("text", "message", "caret"),
    [
        (
            "AVGC5O > 1",
            "« AVGC5O » : champ ou indicateur inconnu. Vouliez-vous dire « AVGC50 » ?",
            0,
        ),
        ("C > (AVGC20", "Parenthèse non fermée.", 4),
        ("C > AVGC20)", "Parenthèse fermante sans parenthèse ouvrante.", 10),
        ("C = 5", "Opérateur « = » inconnu : utilisez « == ».", 2),
        ("C >", "Expression incomplète", 3),
        ("", "Expression vide.", 0),
        ("C > 1 AND", "Expression incomplète", 9),
        ("C AVGC20", "« AVGC20 » inattendu : opérateur manquant ?", 2),
        ("smaa(C, 5) > 1", "Fonction « smaa » inconnue. Vouliez-vous dire « sma( » ?", 0),
        ("sma(C) > 1", "« sma( » attend 2 argument(s), 1 reçu(s).", 0),
        ("sma(C, 2.5) > 1", "l'argument 2 doit être un entier écrit en clair", 7),
        ("sma(C, 0) > 1", "l'argument 2 doit valoir au moins 1", 7),
        ("C > 1 AND 5", "Condition attendue avec « AND »", 10),
        ("XYZ.C > 1", "Série de référence « XYZ » inconnue", 0),
        ("SPY.MOM_RATING > 1", "Rang impossible sur une série de référence", 0),
        ("C $ 1", "Caractère inattendu « $ ».", 2),
    ],
)
def test_readable_errors(text: str, message: str, caret: int) -> None:
    with pytest.raises(ExpressionError) as info:
        compile_expression(text)
    assert message in info.value.message
    assert info.value.position == caret
    lines = str(info.value).splitlines()
    assert lines[1] == f"  {text}"
    assert lines[2].index("^") == caret + 2


def test_a_condition_is_required_when_asked() -> None:
    with pytest.raises(ExpressionError, match="Une condition est attendue"):
        compile_expression("AVGC20", want="bool")


@pytest.mark.parametrize("name", ["price", "VWAP", "LOD", "minutes_since_open", "gap_pct"])
def test_intraday_names_are_refused_in_daily_stages(name: str) -> None:
    with pytest.raises(ExpressionError, match="champ intraday, interdit dans un étage daily"):
        compile_expression(f"{name} > 1")


def test_open_space_allows_only_the_gap() -> None:
    compile_expression("gap_pct >= 2 AND C > 1", "open")
    with pytest.raises(ExpressionError, match="interdit dans un étage open"):
        compile_expression("VWAP > C", "open")


def test_intraday_space_reads_frozen_daily_values() -> None:
    program = compile_expression("price > VWAP AND RVOL_DAY > 40 AND ATR14 > 0", "intraday")
    assert program.kind == "bool"
    with pytest.raises(ExpressionError, match="inconnu"):
        compile_expression("price > AVGC5O", "intraday")
    with pytest.raises(ExpressionError, match="fonction daily"):
        compile_expression("price > sma(C, 5)", "intraday")


def test_template_examples_compile() -> None:
    examples = [
        "rank_pct(PERF126) >= 90 AND C > 1",
        "NR7 AND V > 90000",
        "C > AVGC20 AND C > AVGC50 AND C > AVGC200",
        "AVGC20 > AVGC50 AND AVGC50 > AVGC200",
        "ADR20 >= 4",
        "EXT50 < 5",
        "(SPY.C > SPY.AVGC20) + (QQQ.C > QQQ.AVGC20) >= 1",
        "rank_pct(MOM) >= 80 AND C > AVGC20 AND AVGC20 > AVGC50 AND AVGC50 > AVGC200 AND "
        "ADR20 > 4 AND AVGV90 > 500000",
        "base_len(5, 20, 15) >= 5",
        "NOT bear_div(2, 2, 3, 10)",
        "MOM_RATING > 85 AND RS25 > 0 AND RSI14 >= 50 AND QG_SCORE >= 0",
    ]
    for text in examples:
        assert compile_expression(text, want="bool").kind == "bool"
    assert compile_expression("base_high(5, 20, 15)").kind == "num"
