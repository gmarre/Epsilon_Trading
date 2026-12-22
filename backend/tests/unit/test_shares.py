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
    ShareCountFix,
    ShareCountFixes,
    attach_shares,
    check_scale,
    facts_rows,
    load_share_count_fixes,
    read_shares,
    statement_rows,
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
            "raw_shares": [1.0, 2.0, 3.0],
            "wavg_shares": [None, None, None],
            "balance_shares": [None, None, None],
            "fix": [None, None, None],
        },
        schema_overrides={
            "wavg_shares": pl.Float64,
            "balance_shares": pl.Float64,
            "fix": pl.String,
        },
    )
    links = pl.DataFrame({"instrument_id": ["A", "B", "B"], "cik": ["1", "1", "2"]}).with_columns(
        valid_from=pl.lit(None, pl.Date), valid_to=pl.lit(None, pl.Date)
    )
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


def _filings(*rows: tuple[str, str, float, float | None]) -> pl.DataFrame:
    """(cik, filing date, published count, weighted average of the same filing)."""
    return pl.DataFrame(
        {
            "cik": [r[0] for r in rows],
            "accession": [f"a{i}" for i in range(len(rows))],
            "form": ["10-Q"] * len(rows),
            "end": [date.fromisoformat(r[1]) for r in rows],
            "filed": [date.fromisoformat(r[1]) for r in rows],
            "shares": [r[2] for r in rows],
            "wavg_shares": [r[3] for r in rows],
            "balance_shares": [None] * len(rows),
        },
        schema_overrides={"wavg_shares": pl.Float64, "balance_shares": pl.Float64},
    )


def test_a_count_1000_times_too_large_is_corrected_when_both_references_agree() -> None:
    # VSLR: 125.4 M shares, then a cover page of 125.4 G
    out = check_scale(
        _filings(
            ("v", "2020-05-07", 124.7e6, 124.0e6),
            ("v", "2020-08-05", 125.4e9, 125.0e6),
        )
    )
    assert out.select("shares", "raw_shares", "fix").rows() == [
        (124.7e6, 124.7e6, None),
        (125.4e6, 125.4e9, "scale_1000^1"),
    ]


def test_a_first_filing_needs_the_manual_table() -> None:
    # BNTX: the first two 20-F give 226.8 G and 241.5 G shares, the third 246.8 M; without a
    # previous filing, the statements alone (often tagged in thousands) prove nothing
    filings = _filings(
        ("b", "2020-03-31", 226.8e9, 229.0e6),
        ("b", "2021-03-30", 241.5e9, 241.0e6),
        ("b", "2022-03-30", 246.8e6, 243.0e6),
    )
    assert check_scale(filings)["fix"].to_list() == [None, None, None]
    fixes = ShareCountFixes(
        schema_version=1,
        filings=tuple(
            ShareCountFix(cik="b", accession=a, action="divide", factor=1000) for a in ("a0", "a1")
        ),
    )
    out = check_scale(filings, fixes)
    assert out["shares"].to_list() == [226.8e6, 241.5e6, 246.8e6]
    assert out["fix"].to_list() == ["manual_divide", "manual_divide", None]


def test_statements_in_thousands_alone_change_nothing() -> None:
    # DB: 2.07 G shares, weighted average tagged 2 070 (in millions) year after year
    out = check_scale(
        _filings(
            ("d", "2018-03-16", 2.07e9, 1.97e3),
            ("d", "2019-03-25", 2.07e9, 2.10e3),
        )
    )
    assert out["fix"].to_list() == [None, None]


def test_the_repository_share_count_table_loads() -> None:
    assert load_share_count_fixes().filings
    with pytest.raises(ValueError, match="factor"):
        ShareCountFix(cik="1", accession="a", action="ignore", factor=1000)


def test_a_wrong_weighted_average_alone_changes_nothing() -> None:
    # CCL 2022: the count is right, the weighted average is published 1 000 times too small
    out = check_scale(
        _filings(
            ("c", "2022-06-29", 994.6e6, 980.0e6),
            ("c", "2022-09-30", 1113.0e6, 1.1e6),
        )
    )
    assert out["fix"].to_list() == [None, None]
    assert out["shares"].to_list() == [994.6e6, 1113.0e6]


def test_a_placeholder_count_is_ignored() -> None:
    # Apache after the holding: 1 000 shares; AZPN's first filing: 1 000 shares
    out = check_scale(
        _filings(
            ("p", "2021-02-26", 377.9e6, 378.0e6),
            ("p", "2021-05-07", 1000.0, None),
            ("p", "2021-08-05", 1000.0, None),
        )
    )
    assert out["shares"].to_list() == [377.9e6, None, None]
    assert out["fix"].to_list() == [None, "ignored_too_small", "ignored_too_small"]


def test_a_count_1000_times_too_small_is_ignored() -> None:
    out = check_scale(
        _filings(
            ("s", "2020-01-10", 50e6, 50e6),
            ("s", "2020-04-10", 50e3, 50e6),
        )
    )
    assert out["shares"].to_list() == [50e6, None]
    assert out["fix"].to_list() == [None, "ignored_scale"]


def test_the_check_never_looks_at_a_later_filing() -> None:
    first = _filings(("x", "2020-01-10", 80e9, None))
    later = _filings(("x", "2020-01-10", 80e9, None), ("x", "2020-04-10", 80e6, 80e6))
    assert check_scale(first).row(0) == check_scale(later).row(0)


def test_statement_rows_take_the_latest_period_of_each_filing() -> None:
    facts = {
        "facts": {
            "us-gaap": {
                "WeightedAverageNumberOfSharesOutstandingBasic": {
                    "units": {
                        "shares": [
                            {"accn": "a", "end": "2024-03-31", "val": 100},
                            {"accn": "a", "end": "2024-06-30", "val": 110},
                            {"accn": "a", "end": "2024-06-30", "val": 130},
                            {"accn": "b", "end": "2024-09-30", "val": 0},
                        ]
                    }
                }
            }
        }
    }
    assert statement_rows("1", facts) == [
        {"cik": "1", "accession": "a", "wavg_shares": 120.0, "balance_shares": None}
    ]
