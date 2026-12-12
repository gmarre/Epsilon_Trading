"""P1-03 acceptance on the real base (run `noam data build-reference` first)."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from noam.data.reference.build import universe
from noam.data.reference.report import manual_checks, split_continuity
from noam.settings import get_settings

pytestmark = pytest.mark.data


@pytest.mark.parametrize("check", ["manual", "splits"])
def test_manual_and_split_checks(check: str) -> None:
    root = get_settings().data_root
    checks = manual_checks(root) if check == "manual" else split_continuity(root)
    failed = [f"{c.label} : {c.detail}" for c in checks if not c.ok]
    assert failed == []


def test_universe_has_no_etf_test_symbol_or_otc() -> None:
    root = get_settings().data_root
    members = universe(root, date(2021, 3, 1))
    assert members.height > 3000
    assert set(members["exchange"].unique()) <= {"XNYS", "XNAS"}
    assert set(members["security_class"].unique()) <= {"common", "adr"}
    tickers = set(members["ticker"].to_list())
    assert not tickers & {"SPY", "QQQ", "IWM", "ATEST.G", "ZXZZT", "ZVZZT"}
    assert members.filter(pl.col("ticker").str.contains(r"\.WS|\.U$")).height == 0
