"""P1-05 acceptance on the real base (run `noam data build-earnings` first).

Sample of 10 companies, 2024: dates and timing of the 8-K item 2.02 filings.
"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from noam.core.calendar import xnys
from noam.data.events.earnings import earnings_path
from noam.data.reference.build import reference_dir
from noam.settings import get_settings

pytestmark = pytest.mark.data

AFTER, BEFORE = "after_close", "before_open"
SAMPLE = {
    "AAPL": (["02-01", "05-02", "08-01", "10-31"], AFTER),
    "MSFT": (["01-30", "04-25", "07-30", "10-30"], AFTER),
    "NVDA": (["02-21", "05-22", "08-28", "11-20"], AFTER),
    "AMZN": (["02-01", "04-30", "08-01", "10-31"], AFTER),
    "GOOGL": (["01-30", "04-25", "07-23", "10-29"], AFTER),
    "JPM": (["01-12", "04-12", "07-12", "10-11"], BEFORE),
    "XOM": (["02-02", "04-26", "08-02", "11-01"], BEFORE),
    "WMT": (["02-20", "05-16", "08-15", "11-19"], BEFORE),
    "KO": (["02-13", "04-30", "07-23", "10-23"], BEFORE),
    # Tesla also files its quarterly deliveries under item 2.02 (01-02, 04-02, 07-02, 10-02)
    "TSLA": (["01-24", "04-23", "07-23", "10-23"], AFTER),
}


@pytest.mark.parametrize("ticker", sorted(SAMPLE))
def test_2024_earnings_sample(ticker: str) -> None:
    root = get_settings().data_root
    listings = pl.read_parquet(reference_dir(root) / "listings.parquet").filter(
        (pl.col("ticker") == ticker) & (pl.col("last_session") >= date(2024, 12, 31))
    )
    earnings = pl.read_parquet(earnings_path(root)).filter(
        pl.col("instrument_id").is_in(listings["instrument_id"].to_list())
        & (pl.col("session").dt.year() == 2024)
    )
    days, timing = SAMPLE[ticker]
    quarterly = earnings.filter(pl.col("timing") == timing)
    found = {f"{d:%m-%d}" for d in quarterly["session"]}
    assert set(days) <= found
    if ticker != "TSLA":
        assert earnings.height == 4
    after = quarterly.filter(pl.col("timing") == AFTER)
    assert (after["reaction_session"] > after["session"]).all()


def test_2024_approximate_dates_from_periodic_reports() -> None:
    """Catalyst Pharmaceuticals files no 8-K 2.02: its 10-Q / 10-K stand for the results."""
    root = get_settings().data_root
    listings = pl.read_parquet(reference_dir(root) / "listings.parquet")
    earnings = pl.read_parquet(earnings_path(root)).filter(pl.col("session").dt.year() == 2024)
    cprx = earnings.join(
        listings.filter(pl.col("ticker") == "CPRX").select("instrument_id").unique(),
        on="instrument_id",
    ).sort("session")
    assert cprx.select("form", "proxy").rows() == [
        ("10-K", True),
        ("10-Q", True),
        ("10-Q", True),
        ("10-Q", True),
    ]
    assert [f"{d:%m-%d}" for d in cprx["session"]] == ["02-28", "05-08", "08-07", "11-06"]
    sample = listings.filter(pl.col("ticker").is_in(sorted(SAMPLE)))["instrument_id"].unique()
    assert earnings.filter(pl.col("instrument_id").is_in(sample.to_list()))["proxy"].sum() == 0


# Foreign private issuers (6-K, ADR 0012): first US session that can react to the 2024
# results, as published by the companies. The 6-K can come one session later.
ADR_2024 = {
    "TSM": ["01-18", "04-18", "07-18", "10-17"],
    "BABA": ["02-07", "05-14", "08-15", "11-15"],
    "ASML": ["01-24", "04-17", "07-17", "10-15"],
    "NVO": ["01-31", "05-02", "08-07", "11-06"],
    "SHOP": ["02-13", "05-08", "08-07", "11-12"],
    "SAP": ["01-24", "04-23", "07-23", "10-22"],
    "SONY": ["02-14", "05-14", "08-07", "11-08"],
    "TM": ["02-06", "05-08", "08-01", "11-06"],
    "INFY": ["01-11", "04-18", "07-18", "10-17"],
    "PDD": ["03-20", "05-22", "08-26", "11-21"],
}


@pytest.mark.parametrize("ticker", sorted(ADR_2024))
def test_2024_results_of_foreign_issuers_from_6k(ticker: str) -> None:
    root = get_settings().data_root
    calendar = xnys()
    listings = pl.read_parquet(reference_dir(root) / "listings.parquet").filter(
        (pl.col("ticker") == ticker) & (pl.col("last_session") >= date(2024, 12, 31))
    )
    earnings = pl.read_parquet(earnings_path(root)).filter(
        pl.col("instrument_id").is_in(listings["instrument_id"].to_list())
        & (pl.col("reaction_session").dt.year() == 2024)
    )
    assert earnings.select("source", "proxy").unique().rows() == [("6k_exhibit", False)]
    reactions = set(earnings["reaction_session"].to_list())
    assert len(reactions) == 4
    for day in ADR_2024[ticker]:
        known = date.fromisoformat(f"2024-{day}")
        assert reactions & {known, calendar.next_session(known)}, day
