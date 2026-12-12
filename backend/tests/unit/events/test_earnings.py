from __future__ import annotations

import io
import json
import logging
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from fixtures.reference_factory import YEARS, build_reference_fixture
from noam.data.events.earnings import (
    build_earnings,
    earnings_path,
    render_earnings_report,
)
from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import build_reference

LOG = logging.getLogger("test")

FILINGS: dict[int, list[tuple[str, str, str, str | None]]] = {
    # cik -> (form, items, filing date, acceptance time UTC)
    1: [
        ("8-K", "2.02,9.01", "2019-01-31", "2019-01-31T21:05:00.000Z"),  # 16:05 EST: after close
        ("8-K", "2.02", "2019-05-02", "2019-05-02T11:00:00.000Z"),  # 07:00 EDT: before open
        ("8-K", "2.02", "2019-07-30", "2019-07-30T15:00:00.000Z"),  # 11:00 EDT: during
        ("8-K", "2.02", "2019-11-04", "2019-11-02T14:00:00.000Z"),  # Saturday: next session
        ("8-K", "2.02", "2019-12-25", None),  # unknown time, holiday: next session
        ("8-K/A", "2.02", "2019-08-01", "2019-08-01T12:00:00.000Z"),  # amendment: skipped
        ("8-K", "9.01", "2019-09-03", "2019-09-03T12:00:00.000Z"),  # not item 2.02
        ("8-K", "2.02", "2016-05-02", "2016-05-02T11:00:00.000Z"),  # before the period
    ],
    23: [("8-K", "2.02", "2019-05-01", "2019-05-01T20:30:00.000Z")],  # Knight Co
    24: [("8-K", "2.02", "2020-02-03", "2020-02-03T21:30:00.000Z")],  # Knight Swift Co
}


def submissions(cik: int) -> dict[str, Any]:
    rows = FILINGS[cik]
    return {
        "filings": {
            "recent": {
                "form": [r[0] for r in rows],
                "items": [r[1] for r in rows],
                "filingDate": [r[2] for r in rows],
                "acceptanceDateTime": [r[3] for r in rows],
                "accessionNumber": [f"{cik}-{i}" for i in range(len(rows))],
            },
            "files": [],
        }
    }


@pytest.fixture(scope="module")
def earnings(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, pl.DataFrame, str]:
    root = tmp_path_factory.mktemp("events")
    layout: RawLayout = build_reference_fixture(root)
    build_reference(root, YEARS, log=LOG)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for cik in FILINGS:
            z.writestr(f"CIK{cik:010d}.json", json.dumps(submissions(cik)))
    (layout.sec_dir / "2021-01-04_submissions.zip").write_bytes(buffer.getvalue())
    result = build_earnings(root, YEARS, log=LOG)
    return root, pl.read_parquet(earnings_path(root)), render_earnings_report(result)


def test_announcements_are_placed_on_the_calendar(
    earnings: tuple[Path, pl.DataFrame, str],
) -> None:
    _, table, _ = earnings
    alpha = table.filter(pl.col("instrument_id") == "figi:S1").sort("session")
    assert alpha.select("session", "reaction_session", "timing").rows() == [
        (date(2019, 1, 31), date(2019, 2, 1), "after_close"),
        (date(2019, 5, 2), date(2019, 5, 2), "before_open"),
        (date(2019, 7, 30), date(2019, 7, 30), "during_session"),
        (date(2019, 11, 4), date(2019, 11, 4), "before_open"),
        (date(2019, 12, 26), date(2019, 12, 26), "unknown"),
    ]


def test_linked_successor_gets_the_earnings_of_both_issuers(
    earnings: tuple[Path, pl.DataFrame, str],
) -> None:
    _, table, report = earnings
    knight = table.filter(pl.col("instrument_id") == "figi:SKNTA").sort("session")
    assert knight.select("cik", "session").rows() == [
        ("0000000023", date(2019, 5, 1)),
        ("0000000024", date(2020, 2, 3)),
    ]
    assert table.height == 7
    assert "after_close 3" in report
