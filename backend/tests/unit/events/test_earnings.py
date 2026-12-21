from __future__ import annotations

import gzip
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
from noam.core.calendar import xnys
from noam.data.events.earnings import (
    build_earnings,
    earnings_path,
    guard_dates,
    render_earnings_report,
)
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.sec_6k import sixk_file
from noam.data.reference.build import build_reference
from noam.data.reference.links import LinkFixes, build_links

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
    9: [
        ("10-Q", "", "2019-05-08", "2019-05-08T20:10:00.000Z"),  # no 8-K 2.02: approximate
        ("10-Q", "", "2019-08-07", "2019-08-07T20:10:00.000Z"),  # 8-K 2.02 3 days after: covered
        ("8-K", "2.02", "2019-08-10", "2019-08-09T20:05:00.000Z"),
        ("10-K", "", "2019-10-21", "2019-10-21T12:00:00.000Z"),  # 8-K 72 days before: covered
        ("10-Q/A", "", "2019-11-12", "2019-11-12T12:00:00.000Z"),  # amendment: skipped
    ],
    23: [("8-K", "2.02", "2019-05-01", "2019-05-01T20:30:00.000Z")],  # Knight Co
    24: [("8-K", "2.02", "2020-02-03", "2020-02-03T21:30:00.000Z")],  # Knight Swift Co
    11: [  # foreign private issuer (ADR): 6-K, documents in SIXK_DOCUMENTS
        ("6-K", "", "2019-04-18", "2019-04-18T06:00:00.000Z"),  # results, 02:00 EDT
        ("6-K", "", "2019-04-25", "2019-04-25T06:00:00.000Z"),  # follow-up 7 days later
        ("6-K", "", "2019-06-05", "2019-06-05T06:00:00.000Z"),  # voting results
        ("6-K", "", "2019-07-18", "2019-07-18T06:00:00.000Z"),  # not downloaded
        ("6-K", "", "2019-10-17", "2019-10-17T20:30:00.000Z"),  # results, after close
    ],
}
COVER = (
    "<html><body><p>FORM 6-K</p><p>REPORT OF FOREIGN PRIVATE ISSUER</p><p>Indicate by check "
    "mark whether the registrant files or will file annual reports under cover of Form 20-F or "
    "Form 40-F. Form 20-F [X] Form 40-F [ ]</p><p>{exhibits}</p><p>SIGNATURE Pursuant to the "
    "requirements of the Securities Exchange Act of 1934, the registrant has duly caused this "
    "report to be signed on its behalf by the undersigned, thereunto duly authorized.</p>"
    "</body></html>"
)
SIXK_DOCUMENTS = {
    "11-0": "Exhibit 99.1 &#8211; Press Release &#8211; Taiwan Semi Announces First Quarter "
    "2019 Results",
    "11-1": "Exhibit 99.1 &#8211; Transcript of the conference call on the first quarter 2019 "
    "results",
    "11-2": "Exhibit 99.1 &#8211; Voting Results of Annual General Meeting",
    "11-4": "Exhibit 99.1 &#8211; Taiwan Semi Announces Third Quarter 2019 Results",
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
    for accession, exhibits in SIXK_DOCUMENTS.items():
        path = sixk_file(layout, "0000000011", accession)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(COVER.format(exhibits=exhibits).encode()))
    build_links(root, LinkFixes(schema_version=1))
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
    assert table.height == 11
    assert "after_close 6" in report
    assert "8k_202 8, 10q_proxy 1, 6k_exhibit 2" in report
    assert "6-K : 4 documents (raw/sec/6k) sur 5 dépôts, 3 classés résultats, 2 annonces" in (
        report
    )


def test_periodic_report_without_8k_is_an_approximate_date(
    earnings: tuple[Path, pl.DataFrame, str],
) -> None:
    _, table, _ = earnings
    bar = table.filter(pl.col("instrument_id") == "figi:S9").sort("session")
    assert bar.select("session", "form", "source", "proxy").rows() == [
        (date(2019, 5, 8), "10-Q", "10q_proxy", True),
        (date(2019, 8, 9), "8-K", "8k_202", False),
    ]
    assert table.filter(pl.col("instrument_id") == "figi:S1")["proxy"].sum() == 0


def test_6k_results_are_exact_dates_without_follow_ups(
    earnings: tuple[Path, pl.DataFrame, str],
) -> None:
    _, table, _ = earnings
    adr = table.filter(pl.col("instrument_id") == "figi:S11").sort("session")
    assert adr.select("session", "reaction_session", "form", "source", "proxy").rows() == [
        (date(2019, 4, 18), date(2019, 4, 18), "6-K", "6k_exhibit", False),
        (date(2019, 10, 17), date(2019, 10, 18), "6-K", "6k_exhibit", False),
    ]


def _rows() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "source": ["8k_202", "6k_exhibit", "6k_exhibit", "6k_exhibit", "10q_proxy"],
            "session": [
                date(2019, 10, 17),
                date(2019, 10, 17),  # after the close: reacts on Friday 10-18
                date(2019, 11, 18),  # Monday
                date(2019, 7, 5),  # the day after Independence Day
                date(2019, 5, 8),
            ],
            "reaction_session": [
                date(2019, 10, 18),
                date(2019, 10, 18),
                date(2019, 11, 18),
                date(2019, 7, 5),
                date(2019, 5, 9),
            ],
            "timing": ["after_close", "after_close", "before_open", "before_open", "after_close"],
        }
    )


def test_guard_dates_move_6k_one_session_earlier_as_exact_dates() -> None:
    moved = guard_dates(_rows(), sixk_shift_sessions=1, calendar=xnys())
    assert moved.select("session", "reaction_session", "timing", "shifted").rows() == [
        (date(2019, 10, 17), date(2019, 10, 18), "after_close", 0),
        (date(2019, 10, 17), date(2019, 10, 17), "before_open", 1),
        (date(2019, 11, 15), date(2019, 11, 15), "before_open", 1),
        (date(2019, 7, 3), date(2019, 7, 3), "before_open", 1),
        (date(2019, 5, 8), date(2019, 5, 9), "after_close", 0),
    ]


def test_guard_dates_without_shift_keep_the_reaction_session() -> None:
    same = guard_dates(_rows(), sixk_shift_sessions=0, calendar=xnys())
    assert same["reaction_session"].to_list() == _rows()["reaction_session"].to_list()
    with pytest.raises(ValueError, match="sixk_shift_sessions"):
        guard_dates(_rows(), sixk_shift_sessions=-1, calendar=xnys())
