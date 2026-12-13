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

Successor securities, all switching from the 2019-08-31 to the 2019-09-30 snapshot, A
trading last on 2019-09-27 and B first on 2019-09-30 (next session):

- SUC  holding reorganisation, same CIK, continuous price: linked;
- RVS  1:10 reverse split with a new FIGI, explained by a Massive split: linked;
- BKR  same name and CIK, continuous, but an 8-K item 1.03 in 2019: not linked;
- JMP  price jump of 2.5 without split: not linked;
- NWC  name and CIK change: not linked;
- ADX  ADR replaced by common shares (type change): not linked;
- KNT  merger keeping the symbol, new CIK, same first name word: linked, two CIKs.

Split dates off in Massive: OFS 2:1 dated 2019-02-01, executed 2 sessions later; HEX 5:4
dated 2019-03-01, executed 11 sessions later (HEI 2018).

Split-like jumps without a split: RSX rises x4 on 2019-04-01 with the volume divided by 4
(excluded from the universe for 252 sessions); DRP falls to 1/3 with the volume x3
(reported only).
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

from noam.data.base.daily_compare import xnys_sessions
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
SWITCH_A, SWITCH_B = date(2019, 8, 31), date(2019, 9, 30)
LAST_A, FIRST_B = date(2019, 9, 27), date(2019, 9, 30)
SUCCESSORS = [  # (ticker, (name, type, cik) of A, (name, type, cik) of B)
    ("SUC", ("Succ Corp", "CS", 14), ("Succ Holdings Inc", "CS", 14)),
    ("RVS", ("Rev Inc", "CS", 16), ("Rev Inc", "CS", 16)),
    ("BKR", ("Bust Co", "CS", 15), ("Bust Co", "CS", 15)),
    ("JMP", ("Jump Inc", "CS", 17), ("Jump Inc", "CS", 17)),
    ("NWC", ("Old Name Corp", "CS", 18), ("Brand Co", "CS", 19)),
    ("ADX", ("Adx Ltd", "ADRC", 20), ("Adx Inc", "CS", 20)),
    ("KNT", ("Knight Co", "CS", 23), ("Knight Swift Co", "CS", 24)),
]
for symbol, (name_a, type_a, cik_a), (name_b, type_b, cik_b) in SUCCESSORS:
    LISTINGS.append(
        Listing(
            symbol,
            name_a,
            type_a,
            "XNYS",
            cik(cik_a),
            f"C{symbol}A",
            f"S{symbol}A",
            date(2019, 1, 31),
            SWITCH_A,
        )
    )
    LISTINGS.append(
        Listing(symbol, name_b, type_b, "XNYS", cik(cik_b), f"C{symbol}B", f"S{symbol}B", SWITCH_B)
    )
LISTINGS += [
    Listing("OFS", "Offset Inc", "CS", "XNYS", cik(21), "C21", "S21", date(2019, 1, 31)),
    Listing("HEX", "Hex Co", "CS", "XNYS", cik(22), "C22", "S22", date(2019, 1, 31)),
    Listing("RSX", "Rise Co", "CS", "XNAS", cik(25), "C25", "S25"),
    Listing("DRP", "Drop Co", "CS", "XNAS", cik(26), "C26", "S26"),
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
SUCCESSOR_PRICES = {"SUC": (30, 30.3), "RVS": (1, 10), "BKR": (5, 5), "JMP": (10, 25)}
for symbol, *_ in SUCCESSORS:
    close_a, open_b = SUCCESSOR_PRICES.get(symbol, (20, 20.2))
    TRADES[symbol] = [
        (S(2019, 2, 1), close_a, close_a),
        (LAST_A, close_a, close_a),
        (FIRST_B, open_b, open_b),
        (S(2020, 6, 1), open_b, open_b),
    ]
_SESSIONS = xnys_sessions(date(2019, 1, 25), date(2019, 3, 29))
_OFS = _SESSIONS.index(date(2019, 2, 1))
TRADES["OFS"] = [  # jump on the 2nd session after the Massive date
    (day, price, price)
    for i, day in enumerate(_SESSIONS)
    for price in [100.0 if i < _OFS + 2 else 50.0]
    if abs(i - _OFS) <= 4
]
JUMP_DAY = date(2019, 4, 1)
TRADES["RSX"] = [
    (S(2018, 1, 2), 2, 2),
    (S(2019, 3, 29), 2, 2),
    (JUMP_DAY, 8, 8),
    (S(2020, 6, 1), 8, 8),
]
TRADES["DRP"] = [(S(2018, 1, 2), 30, 30), (S(2019, 3, 29), 30, 30), (JUMP_DAY, 10, 10)]
TRADES["DRP"] += [(S(2020, 6, 1), 10, 10)]
VOLUMES = {("RSX", JUMP_DAY): 250.0, ("DRP", JUMP_DAY): 3000.0}  # default 1000
_HEX = _SESSIONS.index(date(2019, 3, 1))
TRADES["HEX"] = [  # jump on the 11th session after the Massive date
    (day, price, price)
    for i, day in enumerate(_SESSIONS)
    for price in [100.0 if i < _HEX + 11 else 80.0]
    if _HEX - 16 <= i <= _HEX + 16
]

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
    {
        "ticker": "RVS",
        "execution_date": "2019-09-30",
        "split_from": 10,
        "split_to": 1,
        "adjustment_type": "reverse_split",
    },  # on the first session of the successor
    {
        "ticker": "OFS",
        "execution_date": "2019-02-01",
        "split_from": 1,
        "split_to": 2,
        "adjustment_type": "forward_split",
    },
    {
        "ticker": "HEX",
        "execution_date": "2019-03-01",
        "split_from": 4,
        "split_to": 5,
        "adjustment_type": "forward_split",
    },
]
SIC = {1: "3571", 3: "7370", 9: "6770", 11: "3674"}
BANKRUPTCY_FILINGS = {15: "2019-05-01"}  # 8-K item 1.03 of BKR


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
                "volume": VOLUMES.get((ticker, session), 1000.0),
                "volume_rth": 900.0,
                "n_bars": 390,
                "source": "day_aggs",
                "high_rth": max(o, c),
                "low_rth": min(o, c),
                "high_fixed": False,
                "low_fixed": False,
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
        for n in sorted(set(SIC) | set(BANKRUPTCY_FILINGS)):
            data: dict[str, Any] = {"sic": SIC.get(n), "sicDescription": "x"}
            if n in BANKRUPTCY_FILINGS:
                data["filings"] = {
                    "recent": {
                        "form": ["10-Q", "8-K"],
                        "items": ["", "1.03,9.01"],
                        "filingDate": ["2019-04-15", BANKRUPTCY_FILINGS[n]],
                    },
                    "files": [],
                }
            z.writestr(f"CIK{n:010d}.json", json.dumps(data))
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
