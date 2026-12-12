"""P1-05 acceptance on the real base (run `noam data build-earnings` first).

Sample of 10 companies, 2024: dates and timing of the 8-K item 2.02 filings.
"""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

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
