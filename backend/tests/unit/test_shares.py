"""Shares outstanding from SEC companyfacts and the point-in-time market cap (D69)."""

from __future__ import annotations

import json
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from fixtures.features_factory import bars, frame, sessions
from noam.data.fundamentals.shares import (
    SHARES_FORMS,
    attach_shares,
    facts_rows,
    read_shares,
    to_instruments,
)
from noam.features import library as lib
from noam.features.evaluate import evaluate
from noam.features.expr import ExpressionError, compile_expression


def _fact(form: str, end: str, filed: str, val: float, accn: str) -> dict[str, Any]:
    return {"form": form, "end": end, "filed": filed, "val": val, "accn": accn}


def _doc(*facts: dict[str, Any]) -> dict[str, Any]:
    concept = {"units": {"shares": list(facts)}}
    return {"facts": {"dei": {"EntityCommonStockSharesOutstanding": concept}}}


def test_facts_rows_keep_the_forms_of_d70_and_the_latest_count_of_a_filing() -> None:
    doc = _doc(
        _fact("10-K", "2023-06-30", "2024-02-20", 900.0, "a1"),  # older count, same filing
        _fact("10-K", "2024-02-15", "2024-02-20", 1000.0, "a1"),
        _fact("10-Q", "2024-05-01", "2024-05-05", 1100.0, "a2"),
        _fact("20-F", "2024-04-01", "2024-04-10", 50.0, "a3"),
        _fact("40-F", "2024-03-01", "2024-03-10", 60.0, "a7"),
        _fact("10-Q/A", "2024-05-01", "2024-06-01", 1200.0, "a4"),  # amendment: not in D69
        _fact("8-K", "2024-05-01", "2024-06-01", 1200.0, "a5"),
        _fact("10-Q", "2024-08-01", "2024-08-05", 0.0, "a6"),  # no count
    )
    rows = {r["accession"]: r for r in facts_rows("0000000001", doc, SHARES_FORMS)}
    assert sorted(rows) == ["a1", "a2", "a3", "a7"]
    assert rows["a1"]["shares"] == 1000.0
    assert rows["a1"]["end"] == date(2024, 2, 15)


def test_read_shares_from_an_archive(tmp_path: Path) -> None:
    archive = tmp_path / "companyfacts.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(
            "CIK0000000001.json",
            json.dumps(_doc(_fact("10-Q", "2024-05-01", "2024-05-05", 7.0, "x"))),
        )
        z.writestr("CIK0000000002.json", json.dumps({"facts": {}}))
    shares = read_shares(archive, ["0000000001", "2", "0000000003"])
    assert shares.select("cik", "shares").rows() == [("0000000001", 7.0)]


def test_to_instruments_keeps_one_filing_per_filing_date() -> None:
    shares = pl.DataFrame(
        {
            "cik": ["1", "1", "2"],
            "accession": ["a", "b", "c"],
            "form": ["10-Q", "10-K", "10-Q"],
            "end": [date(2024, 1, 1), date(2024, 1, 5), date(2024, 1, 1)],
            "filed": [date(2024, 1, 10)] * 3,
            "shares": [1.0, 2.0, 3.0],
        }
    )
    links = pl.DataFrame({"instrument_id": ["A", "B", "B"], "cik": ["1", "1", "2"]})
    out = to_instruments(shares, links).sort("instrument_id")
    assert out.select("instrument_id", "accession").rows() == [("A", "b"), ("B", "b")]


def _shares(instrument: str, *rows: tuple[date, date, float], form: str = "10-K") -> pl.DataFrame:
    return pl.DataFrame(
        {
            "instrument_id": [instrument] * len(rows),
            "form": [form] * len(rows),
            "end": [r[0] for r in rows],
            "filed": [r[1] for r in rows],
            "shares": [r[2] for r in rows],
        }
    )


def test_attach_shares_is_point_in_time_and_split_safe() -> None:
    days = sessions(6)
    # raw close 100 then 50 after a 2:1 split on days[3]: adjusted close 50 throughout
    df = frame(bars("A", [50.0] * 6, factor=[0.5, 0.5, 0.5, 1.0, 1.0, 1.0]))
    shares = _shares(
        "A",
        (days[0], days[1], 1000.0),  # count before the split, known from days[1]
        (days[3], days[4], 2000.0),  # count after the split, known from days[4]
    )
    out = attach_shares(df, shares)
    assert out.height == df.height and out.columns[:-1] == df.columns
    assert out[lib.SHARES].to_list() == [None, 2000.0, 2000.0, 2000.0, 2000.0, 2000.0]
    cap = evaluate(out, {"cap": compile_expression("MKT_CAP")})["cap"].to_list()
    # 100 x 1000 before the split, 50 x 2000 after: the same 100 000 every day
    assert cap == [None, 100_000.0, 100_000.0, 100_000.0, 100_000.0, 100_000.0]


def test_attach_shares_of_a_count_older_than_the_history() -> None:
    days = sessions(3)
    df = frame(bars("A", [10.0] * 3, factor=[0.25, 0.25, 0.25]))
    out = attach_shares(df, _shares("A", (date(2020, 1, 1), days[0], 100.0)))
    assert out[lib.SHARES].to_list() == [400.0] * 3  # F of the first session


def test_attach_shares_of_an_instrument_without_filing() -> None:
    df = frame(bars("A", [10.0] * 2), bars("B", [10.0] * 2))
    out = attach_shares(df, _shares("B", (sessions(1)[0], sessions(1)[0], 5.0)))
    assert out.sort("instrument_id", "session")[lib.SHARES].to_list() == [None, None, 5.0, 5.0]


def test_a_count_older_than_the_age_of_its_form_is_unknown() -> None:
    # FON-001 (D70): 180 days after a 10-Q, 550 after an annual report, the last filing only
    df = frame(bars("A", [10.0] * 3), bars("B", [10.0] * 3))
    first = df.get_column(lib.SESSION).min()
    assert isinstance(first, date)
    filed = date.fromordinal(first.toordinal() - 180)
    out = attach_shares(
        df,
        pl.concat(
            [
                _shares("A", (filed, filed, 5.0), form="10-Q"),
                _shares("B", (filed, filed, 7.0), form="10-K"),
            ]
        ),
    ).sort("instrument_id", "session")
    # A: 180 days old on the first session (kept), older after; B: an annual report
    assert out[lib.SHARES].to_list() == [5.0, None, None, 7.0, 7.0, 7.0]
    assert attach_shares(df, _shares("A", (filed, filed, 5.0), form="10-Q"), {})[
        lib.SHARES
    ].to_list() == [5.0, 5.0, 5.0, None, None, None]


def test_market_cap_without_shares_column_is_unknown() -> None:
    df = frame(bars("A", [10.0, 11.0]))
    out = evaluate(df, {"x": compile_expression("MKT_CAP > 0")})
    assert out["x"].to_list() == [None, None]


def test_known_is_never_unknown() -> None:
    df = frame(bars("A", [10.0, 11.0]))
    df = df.with_columns(pl.Series(lib.SHARES, [None, 3.0], pl.Float64))
    program = compile_expression("known(MKT_CAP) AND MKT_CAP >= 30")
    assert lib.SHARES in program.inputs
    out = evaluate(df, {"x": program, "k": compile_expression("known(MKT_CAP)")})
    assert out["x"].to_list() == [False, True]
    assert out["k"].to_list() == [False, True]


def test_market_cap_is_refused_on_a_reference_series() -> None:
    with pytest.raises(ExpressionError, match="série de référence"):
        compile_expression("SPY.MKT_CAP > 0")
