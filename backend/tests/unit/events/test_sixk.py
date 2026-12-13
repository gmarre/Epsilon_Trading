from __future__ import annotations

import gzip
from datetime import date, timedelta
from pathlib import Path

import polars as pl
import pytest

from noam.data.events import sixk
from noam.data.events.sixk import (
    body,
    classify_documents,
    document_text,
    exhibit_plan,
    first_of_clusters,
    is_earnings_exhibit,
    is_earnings_text,
    is_untitled_text,
    near_passing,
    technical_filter,
)
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.sec_6k import ex99_file, sixk_file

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


COVER = (
    "FORM 6-K REPORT OF FOREIGN PRIVATE ISSUER Indicate by check mark whether the registrant "
    "files or will file annual reports under cover of Form 20-F or Form 40-F. Form 20-F x "
    "Form 40-F o "
)


@pytest.mark.parametrize(
    "exhibits",
    [
        "Exhibit 99.1 - Press Release - Alibaba Group Announces December Quarter 2023 Results",
        "Exhibit Index Exhibit 99.1-Press Release (Earnings Release)",
        "Financial report for the period 1 January 2024 to 31 March 2024 Novo Nordisk's sales "
        "increased by 22%",
        "Exhibit 99.1 Shopify Inc. - Shopify Q3 2024 Revenue Growth Accelerates to 26%",
        "On January 23, 2024, SAP SE issued a quarterly statement announcing SAP's financial "
        "results for the fourth quarter",
        "Exhibits 99.1 \u201cASML reports \u20ac27.6 billion net sales and \u20ac7.8 billion net "
        "income in 2023. 2024 expected to be a transition year\u201d",
        "List of Materials i) Press release: Quarterly Financial Statements for the Fourth "
        "Quarter Ended March 31, 2024 And Outlook",
    ],
)
def test_results_announcements_are_recognised(exhibits: str) -> None:
    assert is_earnings_text(COVER + exhibits)


@pytest.mark.parametrize(
    "exhibits",
    [
        "Exhibit 99.1 - Voting Results of Annual General Meeting",
        "Results of PDD Holdings Inc.'s 2024 Annual General Meeting",
        "factors that could cause actual results to differ materially. The factors that could "
        "affect SAP's future financial results are discussed",
        "cash dividend (NT$3.50 per common share) for the third quarter of 2023. As a result of "
        "the reclaiming of restricted stock awards",
        "passed the following resolutions: 1. Approved the 2024 first quarter Business Report "
        "and Financial Statements. First quarter consolidated revenue totaled NT$592.64 billion",
        "compared to the operating profit outlook communicated in the financial report for the "
        "period 1 January 2024 to 31 March 2024",
        "Novo Nordisk A/S - Share repurchase programme",
        "News Release dated October 29, 2019. IMV Inc. to Announce Third Quarter 2019 Results "
        "and Host a Conference Call",
        "Exhibits 99.1 Invitation to MorphoSys' Third Quarter and First Nine Months 2023 "
        "Financial Results Conference Call on November 16, 2023",
        "Notification of Earnings Release Conference Call 1) Date & Time : 14:00 (KST)",
    ],
)
def test_other_6k_subjects_are_not_results(exhibits: str) -> None:
    assert not is_earnings_text(COVER + exhibits)


def test_body_skips_the_cover_signature_and_s8_lists() -> None:
    text = (
        COVER + "EXHIBITS ARE INCORPORATED BY REFERENCE IN THE REGISTRATION STATEMENT ON FORM S-8 "
        "(FILE NO. 333-116337), THE REGISTRATION STATEMENT ON FORM S-8 (FILE NO. 333-126340) OF "
        "ASML. SIGNATURE Pursuant to the requirements of the Securities Exchange Act of 1934, "
        "the registrant has duly caused this report to be signed on its behalf by the "
        "undersigned, thereunto duly authorized. Exhibit 99.1"
    )
    part = body(text)
    assert "Form 20-F" not in part
    assert "S-8" not in part
    assert "duly authorized" not in part
    assert part.strip().endswith("Exhibit 99.1")


def test_document_text_strips_tags_and_entities() -> None:
    raw = b"<html><style>p{}</style><p>Q3&nbsp;2024</p>\n<p>Results &amp; more</p></html>"
    assert document_text(raw) == "Q3 2024 Results & more"


def test_a_flagged_6k_within_14_days_of_the_previous_one_is_a_follow_up() -> None:
    flagged = pl.DataFrame(
        {
            "cik": ["1", "1", "1", "1", "2"],
            "filing_date": [
                date(2024, 1, 11),
                date(2024, 1, 17),  # 6 days: follow-up
                date(2024, 4, 18),
                date(2024, 5, 2),  # 14 days: follow-up
                date(2024, 1, 17),  # other CIK
            ],
            "accepted_at": [None] * 5,
        },
        schema_overrides={"accepted_at": pl.Datetime("us", "UTC")},
    )
    kept = first_of_clusters(flagged)
    assert kept.select("cik", "filing_date").rows() == [
        ("1", date(2024, 1, 11)),
        ("1", date(2024, 4, 18)),
        ("2", date(2024, 1, 17)),
    ]


def _store(layout: RawLayout, cik: str, accession: str, exhibits: str) -> None:
    path = sixk_file(layout, cik, accession)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress((COVER + exhibits).encode()))


def test_classification_is_cached_and_redone_when_the_rules_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    layout = RawLayout(tmp_path)
    cache = tmp_path / "events" / "sixk_flags.parquet"
    _store(layout, "0000000001", "a-1", "Exhibit 99.1 - Foo Announces Q1 2024 Results")
    _store(layout, "0000000001", "a-2", "Exhibit 99.1 - Voting Results of Annual General Meeting")
    table, read = classify_documents(layout, cache)
    assert read == 2
    assert table.select("accession", "earnings").rows() == [("a-1", True), ("a-2", False)]
    _store(layout, "0000000002", "b-1", "Exhibit 99.1 - Bar Reports Second Quarter 2024 Results")
    table, read = classify_documents(layout, cache)
    assert read == 1
    assert table.height == 3
    assert classify_documents(layout, cache)[1] == 0
    monkeypatch.setattr(sixk, "RULES_VERSION", "test")
    table, read = classify_documents(layout, cache)
    assert read == 3
    assert set(table["rules"].to_list()) == {"test"}


def test_untitled_cover_is_classified_from_its_exhibit(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    cache = tmp_path / "events" / "sixk_flags.parquet"
    untitled = "Exhibit Index Exhibit 99.1 - Press Release 2 PINDUODUO INC. By : /s/ Zheng Huang"
    assert is_untitled_text(COVER + untitled)
    assert not is_untitled_text(COVER + "Exhibit 99.1 - Foo Announces Q1 2024 Results")
    _store(layout, "0000000001", "a-1", untitled)
    _store(layout, "0000000001", "a-2", untitled)
    table, _ = classify_documents(layout, cache)
    assert table.select("untitled", "exhibit", "earnings").rows() == [(True, None, False)] * 2
    assert exhibit_plan(table)["accession"].to_list() == ["a-1", "a-2"]
    for accession, text in [
        ("a-1", "Exhibit 99.1 Pinduoduo Announces Second Quarter 2019 Unaudited Financial Results"),
        ("a-2", "Exhibit 99.1 Pinduoduo Names New CEO"),
    ]:
        path = ex99_file(layout, "0000000001", accession)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(gzip.compress(f"<p>{text}</p>".encode()))
    table, read = classify_documents(layout, cache)
    assert read == 2  # the exhibits arrived since: both are read again
    assert table.select("accession", "exhibit", "earnings").rows() == [
        ("a-1", True, True),
        ("a-2", False, False),
    ]
    assert classify_documents(layout, cache)[1] == 0


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Exhibit 99.1 Futu Announces First Quarter 2021 Unaudited Financial Results", True),
        ("Exhibit 99.1 Daqo New Energy Announces Unaudited Fourth Quarter 2018 Results", True),
        (
            "Exhibit 99.1 Profound Medical to Release Second Quarter 2024 Financial Results on "
            "August 8 - Conference Call to Follow. The company will discuss its financial "
            "results for the second quarter of 2024.",
            False,
        ),
        (
            "Exhibit 99.1 IAMGOLD PROVIDES NOTICE OF SECOND QUARTER 2022 RESULTS AND CONFERENCE "
            "CALL. IAMGOLD will release its second quarter results after market close.",
            False,
        ),
        ("Exhibit 99.1 IAMGOLD ANNOUNCES DATES FOR ITS SECOND QUARTER 2019 RESULTS", False),
        ("Exhibit 99.1 JinkoSolar to Report First Quarter 2025 Results on April 29, 2025", False),
        ("Exhibit 99.1 GFL Environmental Sets Date for First Quarter 2021 Earnings Release", False),
        ("Exhibit 99.1 Cellectis to Hold First Quarter 2020 Earnings Call on May 7", False),
        ("Exhibit 99.1 Aptose Reports Results for the First Quarter Ended March 31, 2018", True),
    ],
)
def test_an_exhibit_that_only_gives_the_date_is_not_results(text: str, expected: bool) -> None:
    assert is_earnings_exhibit(text) is expected


def test_a_cache_of_another_schema_is_ignored(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    cache = tmp_path / "events" / "sixk_flags.parquet"
    cache.parent.mkdir(parents=True)
    pl.DataFrame(
        {"cik": ["0000000001"], "accession": ["a-1"], "earnings": [True], "rules": ["3"]}
    ).write_parquet(cache)
    _store(layout, "0000000001", "a-1", "Exhibit 99.1 - Voting Results of Annual General Meeting")
    table, read = classify_documents(layout, cache)
    assert read == 1
    assert table["earnings"].to_list() == [False]
