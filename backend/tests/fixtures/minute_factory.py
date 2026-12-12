"""Synthetic raw minute files (Massive format, 04:00-20:00 ET bars) under tmp_path."""

from __future__ import annotations

import gzip
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from noam.data.base.minute import raw_minute_path

NY = ZoneInfo("America/New_York")
HEADER = "ticker,volume,open,close,high,low,window_start,transactions"


def et_ns(session: date, hhmm: str) -> int:
    return int(datetime.combine(session, et_time(hhmm), tzinfo=NY).timestamp()) * 1_000_000_000


def et_time(hhmm: str) -> time:
    h, m = hhmm.split(":")
    return time(int(h), int(m))


def minute_rows(session: date, ticker: str, first: str = "04:00", last: str = "19:59") -> list[str]:
    start = datetime.combine(session, et_time(first), tzinfo=NY)
    end = datetime.combine(session, et_time(last), tzinfo=NY)
    rows: list[str] = []
    t, i = start, 0
    while t <= end:
        ns = int(t.timestamp()) * 1_000_000_000
        price = 10.0 + i * 0.01
        ohlc = f"{price:.4f},{price + 0.005:.4f},{price + 0.01:.4f},{price - 0.01:.4f}"
        rows.append(f"{ticker},{100 + i}.25,{ohlc},{ns},{i % 7 + 1}")
        t += timedelta(minutes=1)
        i += 1
    return rows


def write_raw_minute(
    data_root: Path,
    session: date,
    tickers: Sequence[str] = ("AAPL", "NA", "NULL", "ZZZ"),
    first: str = "04:00",
    last: str = "19:59",
) -> Path:
    """Write raw/massive/minute_aggs_v1/.../<session>.csv.gz, rows sorted by ticker then time."""
    lines = [HEADER]
    for ticker in sorted(tickers):
        lines += minute_rows(session, ticker, first, last)
    path = raw_minute_path(data_root, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), mtime=0))
    return path


def window_aggregate(
    session: date, ticker: str, first: str, last: str
) -> tuple[float, float, float, float, float]:
    """(open, high, low, close, volume) of the [first, last] bars of write_raw_minute's file."""
    lo, hi = et_ns(session, first), et_ns(session, last)
    bars = [r.split(",") for r in minute_rows(session, ticker)]
    bars = [b for b in bars if lo <= int(b[6]) <= hi]
    return (
        float(bars[0][2]),
        max(float(b[4]) for b in bars),
        min(float(b[5]) for b in bars),
        float(bars[-1][3]),
        sum(float(b[1]) for b in bars),
    )


def write_raw_day(
    data_root: Path, session: date, rows: Sequence[tuple[str, float, float, float, float, float]]
) -> Path:
    """Write raw/massive/day_aggs_v1/.../<session>.csv.gz; rows are (ticker, o, h, l, c, v)."""
    from noam.data.base.daily_compare import raw_day_path

    ns = int(datetime.combine(session, time(0), tzinfo=NY).timestamp()) * 1_000_000_000
    lines = [HEADER] + [f"{t},{v},{o},{c},{h},{lo},{ns},1" for t, o, h, lo, c, v in rows]
    path = raw_day_path(data_root, session)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(("\n".join(lines) + "\n").encode(), mtime=0))
    return path
