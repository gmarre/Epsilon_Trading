from __future__ import annotations

from datetime import date, timedelta

import polars as pl

from noam.data.events.sixk import near_passing, technical_filter

FILINGS = pl.DataFrame(
    {
        "cik": ["0000000001"] * 4 + ["0000000002"],
        "accession": ["a1", "a2", "a3", "a4", "b1"],
        "filing_date": [
            date(2019, 12, 22),  # 100 days before the passing session: kept
            date(2019, 12, 21),  # 101 days before: dropped
            date(2020, 6, 1),  # 62 days after: kept
            date(2020, 7, 10),  # 101 days after: dropped
            date(2020, 4, 10),  # other CIK, which never passes
        ],
        "document": ["d1", "d2", "d3", "d4", "e1"],
    }
)
PASSING = pl.DataFrame(
    {"cik": ["0000000001", "0000000001"], "session": [date(2020, 3, 31), date(2020, 3, 31)]}
)


def test_near_passing_keeps_filings_within_the_window_of_the_same_cik() -> None:
    kept = near_passing(FILINGS, PASSING, timedelta(days=100))
    assert kept.columns == FILINGS.columns
    assert sorted(kept["accession"].to_list()) == ["a1", "a3"]


def test_near_passing_without_passing_sessions_keeps_nothing() -> None:
    empty = PASSING.clear()
    assert near_passing(FILINGS, empty, timedelta(days=100)).height == 0


def test_technical_filter_requires_aligned_averages_and_adr_above_4() -> None:
    frame = pl.DataFrame(
        {
            "close": [10.0, 10.0, 10.0, None],
            "ma20": [9.0, 9.0, 9.0, 9.0],
            "ma50": [8.0, 8.0, 9.5, 8.0],
            "ma200": [7.0, 7.0, 7.0, 7.0],
            "adr20": [4.5, 4.0, 4.5, 4.5],
        }
    )
    assert frame.select(technical_filter())["close"].to_list() == [True, False, False, False]
