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


def test_successor_reorganisations_keep_one_instrument() -> None:
    root = get_settings().data_root
    for ticker, before, after in (
        ("ODP", date(2020, 7, 30), date(2020, 8, 3)),  # holding reorganisation, same CIK
        ("XRX", date(2019, 7, 31), date(2019, 8, 2)),  # holding with the same name
        ("CLDX", date(2019, 2, 8), date(2019, 2, 12)),  # 1:15 reverse split, new FIGI
    ):
        ids = {
            universe(root, day).filter(pl.col("ticker") == ticker)["instrument_id"].item()
            for day in (before, after)
        }
        assert len(ids) == 1, ticker
    whiting = [
        universe(root, day).filter(pl.col("ticker") == "WLL")["instrument_id"].item()
        for day in (date(2020, 3, 2), date(2020, 10, 1))
    ]
    assert whiting[0] != whiting[1]  # bankruptcy emergence of 2020: not linked


def test_hei_split_dated_off_by_massive_is_applied_on_the_jump() -> None:
    from noam.data.reference.build import reference_dir

    splits = pl.read_parquet(reference_dir(get_settings().data_root) / "splits.parquet")
    hei = splits.filter(
        (pl.col("ticker") == "HEI") & (pl.col("execution_date") == date(2018, 1, 2))
    )
    assert hei.select("status", "session", "offset").row(0) == ("validated", date(2018, 1, 18), 11)
