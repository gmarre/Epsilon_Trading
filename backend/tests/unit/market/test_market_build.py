from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq

from noam.core.calendar import xnys
from noam.data.base.schemas import DAILY_ADJ_SCHEMA
from noam.data.ingest.layout import RawLayout
from noam.data.market.build import build_market, market_dir, render_market_report
from noam.data.reference.build import daily_adj_partition

LOG = logging.getLogger("test")
JANUARY = xnys().sessions_in_range(date(2019, 1, 1), date(2019, 1, 31))
HOLE = date(2019, 1, 15)


def write_inputs(root: Path) -> None:
    rows = [
        {
            "session": s,
            "instrument_id": f"figi:{ticker}",
            "ticker": ticker,
            "open": 10.0,
            "high": 11.0,
            "low": 9.0,
            "close": 10.0,
            "volume": 1e6,
            "volume_rth": 9e5,
            "adj_factor": 1.0,
            "close_raw": 10.0,
        }
        for ticker in ("SPY", "QQQ", "IWM", "AAPL")
        for s in JANUARY
        if not (ticker == "QQQ" and s == HOLE)
    ]
    path = daily_adj_partition(root, 2019)
    path.parent.mkdir(parents=True)
    pq.write_table(
        pl.DataFrame(rows).to_arrow().select(DAILY_ADJ_SCHEMA.names).cast(DAILY_ADJ_SCHEMA), path
    )
    cboe = RawLayout(root).cboe_dir
    cboe.mkdir(parents=True)
    vix_days = [date(2019, 1, 1), *[s for s in JANUARY if s <= date(2019, 1, 25)]]  # 1/1: holiday
    lines = ["DATE,OPEN,HIGH,LOW,CLOSE"] + [
        f"{d:%m/%d/%Y},20.000000,21.000000,19.000000,20.500000" for d in vix_days
    ]
    (cboe / "2019-01-28_VIX_History.csv").write_text("\n".join(lines) + "\n")


def test_market_series_are_written_and_checked_against_the_calendar(tmp_path: Path) -> None:
    write_inputs(tmp_path)
    result = build_market(tmp_path, [2019], tickers=("SPY", "QQQ", "IWM"), log=LOG)
    checks = {c.name: c for c in result.checks}
    assert checks["SPY"].ok and checks["IWM"].ok
    assert checks["QQQ"].missing == [HOLE] and not checks["QQQ"].ok
    vix = checks["VIX"]
    assert vix.ok and vix.dropped == 1  # New Year's Day row is not a session
    assert vix.last == date(2019, 1, 25) and vix.not_covered == 4
    assert not result.ok

    proxies = pl.read_parquet(market_dir(tmp_path) / "proxies.parquet")
    assert sorted(proxies["ticker"].unique().to_list()) == ["IWM", "QQQ", "SPY"]  # no AAPL
    stored = pl.read_parquet(market_dir(tmp_path) / "vix.parquet")
    assert stored.height == len([s for s in JANUARY if s <= date(2019, 1, 25)])
    assert stored["close"].unique().to_list() == [20.5]
    report = render_market_report(result)
    assert "2019-01-15" in report and "VIX 4" in report
