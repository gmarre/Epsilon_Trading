from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl
import pytest

from noam.data.fundamentals.shares import to_instruments
from noam.data.reference.links import (
    LINKS_FILE,
    LinkFix,
    LinkFixes,
    corrected_links,
    links_version,
    load_link_fixes,
)


def _links(*rows: tuple[str, str, date, date]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={
            "instrument_id": pl.String,
            "cik": pl.String,
            "first_snapshot": pl.Date,
            "last_snapshot": pl.Date,
        },
        orient="row",
    )


NONE = LinkFixes(schema_version=1)


def test_a_change_of_company_bounds_both_links() -> None:
    # APA: Apache until the snapshot of 2021-02-28, APA Corp from 2021-03-31
    out = corrected_links(
        _links(
            ("APA", "apache", date(2017, 1, 31), date(2021, 2, 28)),
            ("APA", "apa", date(2021, 3, 31), date(2026, 12, 12)),
            ("XOM", "exxon", date(2017, 1, 31), date(2026, 12, 12)),
        ),
        NONE,
    )
    rows = out.select("instrument_id", "cik", "valid_from", "valid_to").rows()
    assert rows == [
        ("APA", "apache", None, date(2021, 3, 31)),
        ("APA", "apa", date(2021, 2, 28), None),
        ("XOM", "exxon", None, None),
    ]


def test_overlapping_links_leave_no_gap() -> None:
    out = corrected_links(
        _links(
            ("I", "a", date(2017, 1, 31), date(2020, 12, 31)),
            ("I", "b", date(2019, 1, 31), date(2026, 12, 12)),
        ),
        NONE,
    )
    assert out.select("cik", "valid_from", "valid_to").rows() == [
        ("a", None, date(2019, 1, 31)),
        ("b", date(2019, 1, 31), None),
    ]


def test_the_table_replaces_drops_and_merges() -> None:
    fixes = LinkFixes(
        schema_version=1,
        links=(
            LinkFix(instrument_id="NNDM", cik="amsc", action="replace", by="nano"),
            LinkFix(instrument_id="HIFS", cik="fund", action="drop"),
            LinkFix(instrument_id="APA", cik="apache", action="predecessor"),
        ),
    )
    out = corrected_links(
        _links(
            ("NNDM", "amsc", date(2017, 1, 31), date(2019, 9, 30)),
            ("NNDM", "nano", date(2019, 10, 31), date(2026, 12, 12)),
            ("HIFS", "fund", date(2017, 1, 31), date(2026, 12, 12)),
            ("APA", "apache", date(2017, 1, 31), date(2021, 2, 28)),
            ("APA", "apa", date(2021, 3, 31), date(2026, 12, 12)),
        ),
        fixes,
    )
    rows = out.select("instrument_id", "cik", "first_snapshot", "valid_to", "fix").rows()
    assert rows == [
        ("APA", "apache", date(2017, 1, 31), date(2021, 3, 31), "predecessor"),
        ("APA", "apa", date(2021, 3, 31), None, None),
        # the wrong link is merged into the right one: one link, never bounded
        ("NNDM", "nano", date(2017, 1, 31), None, "replace"),
    ]
    assert out.filter(pl.col("instrument_id") == "NNDM")["original_cik"].to_list() == ["amsc"]


def test_filings_of_a_former_company_stop_at_the_change() -> None:
    links = corrected_links(
        _links(
            ("APA", "apache", date(2017, 1, 31), date(2021, 2, 28)),
            ("APA", "apa", date(2021, 3, 31), date(2026, 12, 12)),
        ),
        NONE,
    )
    filed = [date(2021, 2, 26), date(2021, 3, 15), date(2021, 5, 7), date(2021, 5, 10)]
    shares = pl.DataFrame(
        {
            "cik": ["apache", "apa", "apache", "apa"],
            "accession": ["1", "2", "3", "4"],
            "form": ["10-K"] * 4,
            "end": filed,
            "filed": filed,
            "shares": [378e6, 378e6, 1000.0, 378e6],
            "raw_shares": [378e6, 378e6, 1000.0, 378e6],
            "wavg_shares": [None] * 4,
            "balance_shares": [None] * 4,
            "fix": [None] * 4,
        },
        schema_overrides={
            "wavg_shares": pl.Float64,
            "balance_shares": pl.Float64,
            "fix": pl.String,
        },
    )
    out = to_instruments(shares, links)
    # Apache's 10-Q of May 2021 (1 000 shares of the subsidiary) is no longer read
    assert out["accession"].to_list() == ["1", "2", "4"]


def test_a_fix_is_validated() -> None:
    with pytest.raises(ValueError, match="by"):
        LinkFix(instrument_id="A", cik="1", action="replace")
    with pytest.raises(ValueError, match="by"):
        LinkFix(instrument_id="A", cik="1", action="drop", by="2")


def test_the_repository_table_loads_and_has_a_version(tmp_path: Path) -> None:
    fixes = load_link_fixes(LINKS_FILE)
    assert fixes.links
    assert links_version(fixes).startswith("l1-")
    doubled = tmp_path / "doubled.yaml"
    doubled.write_text(
        "schema_version: 1\nlinks:\n" + "  - {instrument_id: A, cik: '1', action: drop}\n" * 2,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="deux fois"):
        load_link_fixes(doubled)
