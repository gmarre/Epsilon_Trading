"""Synthetic raw reference data and daily_raw for the P1-03 tests (2018-2020).

Listings (snapshot validity by month-end, trades by session):

- AAA  common XNAS, FIGI S1; 2:1 split executed 2019-06-03 (100 -> 50);
- DEL  common XNYS, CIK only; 1:10 reverse split 2018-06-01 (1 -> 10); delisted 2019-03-01;
- FB -> META (2019-07-15), same FIGI S3; FB trades to 2019-07-12;
- RE   reused symbol: company A in 2018 (S4), company B in 2020 (S5);
- SPY  ETF on Arca; TSM ADR on XNYS (bogus 4:1 split 2019-06-03 without price move);
- FOO  "Foo Acquisition Corp" with a unit FOOU (SPAC); BAR common, SIC 6770 (SPAC);
- UNT  untyped; AMX common on NYSE American; ZXZZT test symbol (never in a snapshot);
- FND  closed-end fund typed CS in two snapshots only (provider glitch, smoothed);
- WIw  when-issued trading (excluded by default).
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pyarrow.parquet as pq

from noam.data.base.daily_raw import daily_partition
from noam.data.base.schemas import DAILY_RAW_SCHEMA
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.reference import write_jsonl_gz

YEARS = (2018, 2019, 2020)
START, END = date(2018, 1, 31), date(2020, 12, 31)


@dataclass(frozen=True)
class Listing:
    ticker: str
    name: str
    type: str | None
    exchange: str
    cik: str | None = None
    cfigi: str | None = None
    sfigi: str | None = None
    first: date = START  # first month-end snapshot
    last: date = END  # last month-end snapshot


def cik(n: int) -> str:
    return f"{n:010d}"


LISTINGS = [
    Listing("AAA", "Alpha Inc", "CS", "XNAS", cik(1), "C1", "S1"),
    Listing("DEL", "Delisted Corp", "CS", "XNYS", cik(2), last=date(2019, 2, 28)),
    Listing("FB", "Facebook Inc", "CS", "XNAS", cik(3), "C3", "S3", last=date(2019, 6, 30)),
    Listing("META", "Meta Platforms", "CS", "XNAS", cik(3), "C3", "S3", first=date(2019, 7, 31)),
    Listing("RE", "Re A Corp", "CS", "XNYS", cik(4), "C4", "S4", last=date(2018, 12, 31)),
    Listing("RE", "Re B Corp", "CS", "XNYS", cik(5), "C5", "S5", first=date(2020, 1, 31)),
    Listing("SPY", "SPDR S&P 500", "ETF", "ARCX", cik(10), "C10", "S10"),
    Listing("TSM", "Taiwan Semi ADR", "ADRC", "XNYS", cik(11), "C11", "S11"),
    Listing(
        "FOO", "Foo Acquisition Corp", "CS", "XNAS", cik(6), "C6", "S6", last=date(2018, 12, 31)
    ),
    Listing(
        "FOOU",
        "Foo Acquisition Corp Unit",
        "UNIT",
        "XNAS",
        cik(6),
        "C6U",
        "S6U",
        last=date(2018, 12, 31),
    ),
    Listing("BAR", "Bar Holdings", "CS", "XNYS", cik(9), "C9", "S9"),
    Listing("UNT", "Untyped Co", None, "XNAS", cik(7)),
    Listing("AMX", "American Co", "CS", "XASE", cik(8), "C8", "S8"),
    Listing("FND", "Muni Fund", "FUND", "XNYS", cik(12), "C12", "S12"),
    Listing(
        "WIw",
        "Spun Co",
        "CS",
        "XNYS",
        cik(13),
        "C13",
        "S13",
        first=date(2018, 5, 31),
        last=date(2018, 5, 31),
    ),
]
# provider glitch: the fund is typed CS in two snapshots only
GLITCHES = {("FND", date(2019, 4, 30)): "CS", ("FND", date(2019, 5, 31)): "CS"}

S = date  # readability of the trade table
TRADES: dict[str, list[tuple[date, float, float]]] = {  # ticker -> (session, open, close)
    "AAA": [
        (S(2018, 1, 2), 100, 100),
        (S(2018, 6, 1), 100, 100),
        (S(2019, 5, 31), 100, 100),
        (S(2019, 6, 3), 50, 50),
        (S(2020, 6, 1), 50, 50),
    ],
    "DEL": [
        (S(2018, 1, 2), 1, 1),
        (S(2018, 5, 31), 1, 1),
        (S(2018, 6, 1), 10, 10),
        (S(2019, 3, 1), 10, 10),
    ],
    "FB": [(S(2018, 1, 2), 180, 180), (S(2019, 7, 12), 200, 200)],
    "META": [(S(2019, 7, 15), 201, 201), (S(2020, 6, 1), 230, 230)],
    "RE": [(S(2018, 1, 2), 20, 20), (S(2018, 6, 1), 21, 21), (S(2020, 6, 1), 5, 5)],
    "SPY": [(S(2018, 1, 2), 270, 270), (S(2020, 6, 1), 300, 300)],
    "TSM": [
        (S(2018, 1, 2), 40, 40),
        (S(2019, 5, 31), 50, 50),
        (S(2019, 6, 3), 50, 50),
        (S(2020, 6, 1), 60, 60),
    ],
    "FOO": [(S(2018, 1, 2), 10, 10), (S(2018, 6, 1), 10, 10)],
    "BAR": [(S(2018, 1, 2), 10, 10), (S(2020, 6, 1), 10, 10)],
    "UNT": [(S(2018, 1, 2), 5, 5), (S(2020, 6, 1), 5, 5)],
    "AMX": [(S(2018, 1, 2), 7, 7), (S(2020, 6, 1), 7, 7)],
    "ZXZZT": [(S(2018, 1, 2), 10, 10), (S(2020, 6, 1), 10, 10)],
    "FND": [(S(2018, 1, 2), 9, 9), (S(2019, 5, 1), 9, 9), (S(2020, 6, 1), 9, 9)],
    "WIw": [(S(2018, 5, 30), 15, 15), (S(2018, 5, 31), 15, 15)],
}

SPLITS = [
    {
        "ticker": "AAA",
        "execution_date": "2019-06-03",
        "split_from": 1,
        "split_to": 2,
        "adjustment_type": "forward_split",
    },
    {
        "ticker": "DEL",
        "execution_date": "2018-06-01",
        "split_from": 10,
        "split_to": 1,
        "adjustment_type": "reverse_split",
    },
    {
        "ticker": "TSM",
        "execution_date": "2019-06-03",
        "split_from": 1,
        "split_to": 4,
        "adjustment_type": "forward_split",
    },
    {
        "ticker": "AAA",
        "execution_date": "2019-06-03",
        "split_from": 1,
        "split_to": 2,
        "adjustment_type": "forward_split",
    },  # exact duplicate, removed
    {
        "ticker": "OLD",
        "execution_date": "2010-01-04",
        "split_from": 1,
        "split_to": 2,
        "adjustment_type": "forward_split",
    },  # outside the base
]
SIC = {1: "3571", 3: "7370", 9: "6770", 11: "3674"}


def month_ends() -> list[date]:
    out: list[date] = []
    for year in range(START.year, END.year + 1):
        for month in range(1, 13):
            following = date(year + month // 12, month % 12 + 1, 1)
            out.append(date.fromordinal(following.toordinal() - 1))
    return [d for d in out if START <= d <= END]


def snapshot_rows(day: date) -> list[dict[str, Any]]:
    rows = []
    for item in LISTINGS:
        if item.first <= day <= item.last:
            rows.append(
                {
                    "ticker": item.ticker,
                    "name": item.name,
                    "type": GLITCHES.get((item.ticker, day), item.type),
                    "primary_exchange": item.exchange,
                    "cik": item.cik,
                    "composite_figi": item.cfigi,
                    "share_class_figi": item.sfigi,
                    "market": "stocks",
                    "active": True,
                }
            )
    return rows


def write_daily_raw(data_root: Path) -> None:
    for year in YEARS:
        rows = [
            {
                "session": session,
                "ticker": ticker,
                "open": o,
                "high": max(o, c),
                "low": min(o, c),
                "close": c,
                "volume": 1000.0,
                "volume_rth": 900.0,
                "n_bars": 390,
                "source": "day_aggs",
            }
            for ticker, trades in TRADES.items()
            for session, o, c in trades
            if session.year == year
        ]
        frame = pl.DataFrame(rows).sort("session", "ticker")
        path = daily_partition(data_root, year)
        path.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(frame.select(DAILY_RAW_SCHEMA.names).to_arrow().cast(DAILY_RAW_SCHEMA), path)


def write_sec(layout: RawLayout) -> None:
    layout.sec_dir.mkdir(parents=True, exist_ok=True)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for n, sic in SIC.items():
            z.writestr(f"CIK{n:010d}.json", json.dumps({"sic": sic, "sicDescription": "x"}))
    (layout.sec_dir / "2020-12-31_submissions.zip").write_bytes(buffer.getvalue())


def build_reference_fixture(data_root: Path) -> RawLayout:
    layout = RawLayout(data_root)
    for day in month_ends():
        write_jsonl_gz(
            layout.snapshots_dir / f"tickers_{day.isoformat()}.jsonl.gz", snapshot_rows(day)
        )
    write_jsonl_gz(layout.reference_dir / "splits_2020-12-31.jsonl.gz", SPLITS)
    write_sec(layout)
    write_daily_raw(data_root)
    return layout
