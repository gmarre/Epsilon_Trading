"""Read performance of the real Parquet base under DATA_ROOT (P1-02 acceptance)."""

from __future__ import annotations

import time
from datetime import date

import polars as pl
import pytest

from noam.data.base.daily_raw import daily_partition
from noam.data.base.minute import minute_partition, read_minute_bars
from noam.settings import get_settings

pytestmark = pytest.mark.data

N_TICKERS = 200
MAX_SECONDS = 1.0
# (previous session, session) across the history, both sources of daily_raw
SESSIONS = [
    (date(2017, 1, 3), date(2017, 1, 4)),
    (date(2018, 12, 4), date(2018, 12, 6)),  # 2018-12-05 closed
    (date(2020, 3, 13), date(2020, 3, 16)),  # Covid crash volumes
    (date(2023, 6, 14), date(2023, 6, 15)),
    (date(2026, 11, 27), date(2026, 11, 30)),
    (date(2026, 12, 10), date(2026, 12, 11)),
]


def _top_tickers(previous: date) -> list[str]:
    """The 200 largest dollar volumes of the previous session (a realistic funnel output)."""
    root = get_settings().data_root
    daily = pl.read_parquet(daily_partition(root, previous.year)).filter(
        pl.col("session") == previous
    )
    top = daily.sort(pl.col("close") * pl.col("volume"), descending=True).head(N_TICKERS)
    return top["ticker"].cast(pl.String).to_list()


@pytest.mark.parametrize(("previous", "session"), SESSIONS, ids=[str(s) for _, s in SESSIONS])
def test_read_200_tickers_of_a_session_under_one_second(previous: date, session: date) -> None:
    root = get_settings().data_root
    assert minute_partition(root, session).is_file()
    tickers = _top_tickers(previous)
    assert len(tickers) == N_TICKERS
    started = time.perf_counter()
    table = read_minute_bars(root, session, tickers)
    elapsed = time.perf_counter() - started
    print(f"{session}: {table.num_rows:,} barres de {N_TICKERS} titres en {elapsed:.3f} s")
    assert len(set(table.column("ticker").to_pylist())) >= N_TICKERS - 5  # a few may not trade
    assert table.num_rows > N_TICKERS * 300
    assert elapsed < MAX_SECONDS
