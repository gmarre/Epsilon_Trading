"""P1-04 acceptance on the real base (run `noam data build-market` first)."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from noam.core.calendar import xnys
from noam.data.market.build import PROXIES, SECTOR_ETFS, market_dir
from noam.settings import get_settings

pytestmark = pytest.mark.data


def gaps(sessions: list[date]) -> list[date]:
    have = set(sessions)
    return [s for s in xnys().sessions_in_range(min(have), max(have)) if s not in have]


def test_vix_has_no_gap_over_ten_years() -> None:
    vix = pl.read_parquet(market_dir(get_settings().data_root) / "vix.parquet")
    sessions = vix["session"].to_list()
    assert min(sessions) == date(2017, 1, 3)
    assert gaps(sessions) == []
    closes = vix["close"].to_list()
    assert min(closes) > 5 and max(closes) < 90  # 82.69 on 2020-03-16


@pytest.mark.parametrize("ticker", PROXIES + SECTOR_ETFS)
def test_proxy_has_no_gap(ticker: str) -> None:
    proxies = pl.read_parquet(market_dir(get_settings().data_root) / "proxies.parquet")
    rows = proxies.filter(pl.col("ticker") == ticker)
    assert rows.height > 2000  # XLC since 2018-06-19
    assert rows["instrument_id"].n_unique() == 1
    assert gaps(rows["session"].to_list()) == []
