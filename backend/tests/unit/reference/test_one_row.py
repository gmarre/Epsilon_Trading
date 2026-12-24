"""One row per (instrument, session) in daily_adj (data_issues.md § 14)."""

from __future__ import annotations

from datetime import date

import polars as pl

from noam.data.reference.classify import when_issued_expr
from noam.data.reference.one_row import choose, one_row_per_session

D1, D2, D3 = date(2021, 7, 28), date(2021, 7, 29), date(2021, 8, 2)
SCHEMA = {"session": pl.Date, "instrument_id": pl.String, "ticker": pl.String}
NO_UNIVERSE = pl.DataFrame(schema=SCHEMA)


def _rows(*rows: tuple[date, str, str, float]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=SCHEMA | {"volume": pl.Float64}, orient="row")


def test_a_regular_symbol_wins_even_over_the_universe() -> None:
    for wi in ("FVEVV", "FTV.WD", "BBWIw"):
        rows = _rows((D1, "I", "FVE", 10.0), (D1, "I", wi, 99.0))
        universe = pl.DataFrame({"session": [D1], "instrument_id": ["I"], "ticker": [wi]})
        [kept] = choose(rows, universe).rows(named=True)
        assert (kept["ticker"], kept["rule"]) == ("FVE", "not_when_issued")


def test_then_the_symbol_of_the_universe() -> None:
    rows = _rows((D1, "I", "AAN", 10.0), (D1, "I", "PRG", 99.0), (D3, "I", "PRG", 9.0))
    universe = pl.DataFrame({"session": [D1], "instrument_id": ["I"], "ticker": ["AAN"]})
    [kept] = choose(rows, universe).rows(named=True)
    assert (kept["ticker"], kept["rule"]) == ("AAN", "universe")


def test_when_issued_symbols() -> None:
    names = ["BBWIw", "AIMCV", "FVEVV", "FTV.WD", "XYZ.WI", "MKC.V", "SNV", "DISH", "TV", "BRK.B"]
    flags = pl.DataFrame({"ticker": names}).select(when_issued_expr())["ticker"].to_list()
    assert dict(zip(names, flags, strict=True)) == {
        "BBWIw": True,
        "AIMCV": True,
        "FVEVV": True,
        "FTV.WD": True,
        "XYZ.WI": True,
        "MKC.V": False,
        "SNV": False,
        "DISH": False,
        "TV": False,
        "BRK.B": False,
    }


def test_then_a_regular_symbol_then_the_lasting_one_then_the_volume() -> None:
    when_issued = _rows((D1, "I", "LB", 10.0), (D1, "I", "BBWIw", 99.0))
    assert choose(when_issued, NO_UNIVERSE).select("ticker", "rule").row(0) == (
        "LB",
        "not_when_issued",
    )
    renamed = _rows((D1, "J", "AAN", 50.0), (D1, "J", "PRG", 10.0), (D3, "J", "PRG", 10.0))
    assert choose(renamed, NO_UNIVERSE).select("ticker", "rule").row(0) == ("PRG", "lasting")
    merged = _rows((D1, "K", "ZF", 5.0), (D1, "K", "ZTR", 7.0))  # no later session
    assert choose(merged, NO_UNIVERSE).select("ticker", "rule").row(0) == ("ZTR", "volume")
    tie = _rows((D1, "L", "B", 5.0), (D1, "L", "A", 5.0))
    assert choose(tie, NO_UNIVERSE).select("ticker", "rule").row(0) == ("A", "alphabetical")


def test_one_row_per_session_and_the_others_untouched() -> None:
    rows = _rows(
        (D1, "J", "AAN", 50.0),
        (D1, "J", "PRG", 10.0),
        (D2, "J", "AAN", 40.0),
        (D2, "J", "PRG", 12.0),
        (D3, "J", "PRG", 11.0),
        (D1, "X", "XYZ", 1.0),
    )
    out = one_row_per_session(rows, NO_UNIVERSE).sort("instrument_id", "session")
    assert out.select("session", "instrument_id", "ticker").rows() == [
        (D1, "J", "PRG"),
        (D2, "J", "PRG"),
        (D3, "J", "PRG"),
        (D1, "X", "XYZ"),
    ]
    assert one_row_per_session(out, NO_UNIVERSE).equals(out)  # nothing more to drop
