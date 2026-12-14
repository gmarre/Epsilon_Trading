"""Read performance of the real Parquet base under DATA_ROOT (P1-02 acceptance).

The USB disk makes these limits unstable: they run on demand only, `pytest -m perf` (D73)."""

from __future__ import annotations

import time
from datetime import date

import polars as pl
import pytest

from noam.data.base.daily_raw import daily_partition
from noam.data.base.minute import minute_partition, read_minute_bars
from noam.settings import get_settings

pytestmark = [pytest.mark.data, pytest.mark.perf]

N_TICKERS = 200
# DATA_ROOT is on a USB hard disk (~30 MB/s cold): a cold read is bounded by the disk,
# a cached one by decoding (ADR 0007).
MAX_COLD_SECONDS = 2.0
MAX_CACHED_SECONDS = 0.2  # measured 0.05-0.085 s: room for a busy machine
# (previous session, session) across the history, both sources of daily_raw
SESSIONS = [
    (date(2017, 1, 3), date(2017, 1, 4)),
    (date(2018, 12, 4), date(2018, 12, 6)),  # 2018-12-05 closed
    (date(2020, 3, 13), date(2020, 3, 16)),  # Covid crash volumes
    (date(2019, 5, 14), date(2019, 5, 15)),
    (date(2022, 9, 13), date(2022, 9, 14)),
    (date(2023, 6, 14), date(2023, 6, 15)),
    (date(2025, 4, 8), date(2025, 4, 9)),  # tariff-pause rally, record volumes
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
def test_read_200_tickers_of_a_session(previous: date, session: date) -> None:
    root = get_settings().data_root
    assert minute_partition(root, session).is_file()
    tickers = _top_tickers(previous)
    assert len(tickers) == N_TICKERS
    started = time.perf_counter()
    bars = read_minute_bars(root, session, tickers)
    cold = time.perf_counter() - started
    started = time.perf_counter()
    again = read_minute_bars(root, session, tickers)
    cached = time.perf_counter() - started
    print(
        f"{session}: {bars.height:,} barres de {N_TICKERS} titres "
        f"en {cold:.3f} s (froid), {cached:.3f} s (cache)"
    )
    assert bars["ticker"].n_unique() >= N_TICKERS - 5  # a few may not trade that session
    assert bars.height > N_TICKERS * 300
    assert again.equals(bars)
    assert cold < MAX_COLD_SECONDS
    assert cached < MAX_CACHED_SECONDS
