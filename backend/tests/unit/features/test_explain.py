"""`explain` pieces and the TC2000 parity harness on a fixture."""

from __future__ import annotations

import math
from datetime import date

import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from noam.features import scans
from noam.features.explain import (
    Explainer,
    parity,
    pieces,
    read_export,
    render,
    render_parity,
    scan_rules,
)

N = 300
DAY = date(2025, 2, 28)  # a Friday, 290 sessions after the start


def _stock(name: str, drift: float, width: float) -> pl.DataFrame:
    close = [20.0 * math.exp(drift * i) * (1 + 0.03 * math.sin(i / 3)) for i in range(N)]
    return bars(
        name,
        close,
        high=[c * (1 + width) for c in close],
        low=[c * (1 - width) for c in close],
        volume=[3e6] * N,
    )


@pytest.fixture(scope="module")
def evaluated() -> tuple[pl.DataFrame, Explainer]:
    parts = [_stock("LEAD", 0.004, 0.03)]
    parts += [_stock(f"S{i:02d}", 0.0002 * i - 0.001, 0.01) for i in range(12)]
    parts.append(_stock("ETF", 0.004, 0.03).with_columns(pl.lit(False).alias("in_universe")))
    df = frame(*parts).with_columns(pl.col("instrument_id").alias("ticker"))
    spy = bars("SPY", [400.0 * math.exp(0.0005 * i) for i in range(N)])
    explainer = Explainer(scans.all_rules())
    return explainer.evaluate(df, {"SPY": spy}), explainer


def test_pieces_split_conjunctions_and_chains() -> None:
    got = pieces("C > 1 AND C > AVGC20 > AVGC50 AND NR7")
    assert [p.text for p in got] == ["C > 1", "C > AVGC20", "AVGC20 > AVGC50", "NR7"]
    assert got[1].operands == ("C", "AVGC20")
    assert got[3].operands == ()


def test_explain_shows_values_and_status(evaluated: tuple[pl.DataFrame, Explainer]) -> None:
    df, explainer = evaluated
    lead = df.filter(pl.col("instrument_id") == "LEAD")
    result = explainer.explain(lead, scans.BASE, DAY)
    assert result.status == "VRAI"
    lines = render(result)
    assert lines[0].startswith("SCN-001 Socle des scans Weekly — VRAI")
    assert any(line.strip().startswith("VRAI    ADR20 > 4   [ADR20 = ") for line in lines)
    flat = df.filter(pl.col("instrument_id") == "S00")
    rejected = explainer.explain(flat, scans.BASE, DAY)
    assert rejected.status == "FAUX"
    assert any(p.status == "FAUX" for p in rejected.pieces)


def test_explain_of_a_missing_row_is_unknown(evaluated: tuple[pl.DataFrame, Explainer]) -> None:
    df, explainer = evaluated
    lead = df.filter(pl.col("instrument_id") == "LEAD")
    assert explainer.explain(lead, scans.BASE, date(2030, 1, 2)).status == "INCONNU"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Symbol,Name,Price\nLEAD,Lead Inc,10\nS01,One,5\n", ["LEAD", "S01"]),
        ("Ticker;Last\nbrk.b;1\n", ["BRK.B"]),
        ("LEAD\nS01\n\nS01\n", ["LEAD", "S01"]),
    ],
)
def test_read_export(text: str, expected: list[str]) -> None:
    assert read_export(text) == expected


def test_read_export_without_symbol_column() -> None:
    with pytest.raises(ValueError, match="aucune colonne"):
        read_export("Name,Price\nLead,10\n")


def test_parity_report(evaluated: tuple[pl.DataFrame, Explainer]) -> None:
    df, explainer = evaluated
    report = parity(df, explainer, "SC-W04", DAY, ["LEAD", "S01", "ETF", "ZZZZ"])
    assert report.common == ("LEAD",)
    assert report.ours_only == ()
    assert report.theirs_only == ("ETF", "S01")
    assert report.unknown == ("ZZZZ",)
    assert report.details["ETF"][0] == "hors univers MAR-001 ce jour-là"
    s01 = "\n".join(report.details["S01"])
    assert "FAUX" in s01 and "rank_pct(MOM) >= 90" in s01
    text = render_parity(report)
    assert "seulement TC2000    : 2" in text
    assert "Symboles TC2000 inconnus : ZZZZ" in text


def test_parity_lists_our_extra_selections(evaluated: tuple[pl.DataFrame, Explainer]) -> None:
    df, explainer = evaluated
    report = parity(df, explainer, "SCN-002", DAY, [])
    assert report.ours_only == ("LEAD",)
    assert any("SC-W04" in line and "VRAI" in line for line in report.details["LEAD"])


def test_scan_rules() -> None:
    assert [r.id for r in scan_rules("SC-W03")] == ["SCN-001", "SC-W03"]
    assert len(scan_rules("SCN-002")) == 7
    with pytest.raises(ValueError, match="scan inconnu"):
        scan_rules("SCN-009")
