"""A synthetic DATA_ROOT for the laboratory: daily rows, minute bars, events, strategy (D83)."""

from __future__ import annotations

import math
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import yaml

from fixtures.features_factory import bars, write_market
from noam.core.calendar import xnys
from noam.data.base.minute import minute_partition
from noam.data.base.schemas import EARNINGS_SCHEMA
from noam.data.events.earnings import earnings_path
from noam.data.events.macro import macro_calendar_path, repo_macro_calendar
from noam.engine.funnel import compile_plan
from noam.engine.signals import compile_entry
from noam.lab.columns import LINE_PIVOTS
from noam.lab.dataset import Dataset, build_dataset
from noam.research.periods import check_run_period
from noam.settings import REPO_ROOT
from noam.strategy.validate import Loaded

COUNT = 300  # sessions from 2024-01-02 to early 2025
START, END = date(2024, 11, 1), date(2024, 11, 29)
JUMPY = ("S07", "S08")
MINUTES_FROM = date(2024, 10, 1)  # more than 20 sessions before START (volume of 09:30-09:35)
LEVELS = ["pivot3", "pivot5", "pivot_base", "pivot_body3", "pivot_body5"]
PIVOTS = [*LEVELS, *LINE_PIVOTS]
NAME = "candidates_v1"  # the name the API reads


def daily_market(root: Path) -> pl.DataFrame:
    rows = write_market(root, COUNT)
    market = root / "base" / "market"
    proxies = [
        bars(name, [level * math.exp(drift * i) for i in range(COUNT)])
        .with_columns(pl.lit(name).alias("ticker"))
        .drop("in_universe")
        for name, level, drift in (("SPY", 400.0, 0.0005), ("QQQ", 300, 0.0006), ("IWM", 200, 0))
    ]
    pl.concat(proxies).write_parquet(market / "proxies.parquet")
    proxies[0].select(
        "session",
        pl.lit(15.0).alias("open"),
        pl.lit(16.0).alias("high"),
        pl.lit(14.0).alias("low"),
        pl.lit(15.0).alias("close"),
    ).write_parquet(market / "vix.parquet")
    return rows


def write_events(root: Path, instruments: list[str]) -> None:
    """Two announcements after the close: 2024-08-21 and 2024-11-20."""
    rows = [
        {
            "instrument_id": iid,
            "cik": "0000000001",
            "session": day,
            "reaction_session": xnys().next_session(day),
            "timing": "after_close",
            "accepted_at": datetime(day.year, day.month, day.day, 21, 30, tzinfo=UTC),
            "filing_date": day,
            "form": "8-K",
            "accession": f"0000000001-24-{day.month:02d}{i:04d}",
            "source": "8k_202",
            "proxy": False,
        }
        for i, iid in enumerate(instruments)
        for day in (date(2024, 8, 21), date(2024, 11, 20))
    ]
    path = earnings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pl.DataFrame(rows).to_arrow().cast(EARNINGS_SCHEMA)
    pl.from_arrow(table).write_parquet(path)  # pyright: ignore[reportAttributeAccessIssue]
    shutil.copyfile(repo_macro_calendar(), macro_calendar_path(root))


def slot_bar_volume(day: date) -> float:
    """Volume of each of the first five minute bars of a session."""
    return 60_000.0 + 1_000.0 * day.day


def write_minutes(root: Path, daily: pl.DataFrame) -> None:
    """Each session rises by 8 % of its close, one bar a minute, from 98 % of it, or from 100 %
    on even days: the low of the day is then close enough to the pivots for ENT-003. After
    09:35 the stocks of JUMPY gain 0.4 % more a minute for a while: the Open that follows their
    signal is above the limit of the order."""
    calendar = xnys()
    rows = daily.filter(pl.col("session").is_between(MINUTES_FROM, END))
    for part in rows.partition_by("session"):
        day = part.item(0, "session")
        opening, n = calendar.session_open(day), calendar.session_minutes(day)
        start = 0.98 if day.day % 2 else 1.0
        frames: list[pl.DataFrame] = []
        for ticker, close in part.select("instrument_id", "close").iter_rows():
            path = [close * (start + 0.08 * m / n) for m in range(n)]
            if ticker in JUMPY:
                path = [p * (1 + 0.004 * min(max(m - 4, 0), 15)) for m, p in enumerate(path)]
            frames.append(
                pl.DataFrame(
                    {
                        "ticker": [ticker] * n,
                        "ts": [opening + timedelta(minutes=m) for m in range(n)],
                        "open": path,
                        "high": [p * 1.001 for p in path],
                        "low": [p * 0.999 for p in path],
                        "close": path,
                        "volume": [slot_bar_volume(day)] * 5 + [60_000.0] * (n - 5),
                        "transactions": [10] * n,
                        "is_close_bar": [False] * n,
                    }
                )
            )
        out = minute_partition(root, day)
        out.parent.mkdir(parents=True, exist_ok=True)
        pl.concat(frames).with_columns(
            pl.col("ticker").cast(pl.Categorical), pl.col("ts").dt.cast_time_unit("ns")
        ).sort("ticker", "ts").write_parquet(out)


def write_lab_root(root: Path) -> None:
    rows = daily_market(root)
    write_minutes(root, rows)
    write_events(root, rows.get_column("instrument_id").unique().sort().to_list())


def write_lab_strategy(out: Path) -> None:
    """The real file with criteria the synthetic market can meet and 2024 as train period."""
    source = REPO_ROOT / "strategies" / "breakout_lab" / "strategy.yaml"
    doc = yaml.safe_load(source.read_text(encoding="utf-8"))
    doc["universe"]["dollar_volume_min"] = 0
    for stage in doc["funnel"]["stages"]:
        if stage["kind"] == "union":
            for branch in stage["branches"]:
                branch["when"] = "C > 0" if branch["id"] in ("sc_w01", "tous") else "C < 0"
        else:
            when = "RSI14 >= 45" if stage["id"] == "momentum" else "C > 0"
            stage["all"] = [{"id": f"{stage['id']}.ok", "when": when}]
    doc["research"]["periods"] |= {
        "train": {"from": "2024-01-02", "to": "2024-12-31"},
        "test": {"from": "2025-01-01", "to": "2025-06-30"},
        "validation": {"from": "2025-07-01", "to": "2026-12-31"},
    }
    out.mkdir()
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    (out / "strategy.yaml").write_text(text, encoding="utf-8")


def build(root: Path, loaded: Loaded, end: date = END, name: str = NAME) -> Dataset:
    assert loaded.strategy is not None, loaded.issues
    plan = compile_plan(loaded.strategy)
    return build_dataset(
        root,
        loaded,
        plan,
        compile_entry(loaded.strategy, plan),
        xnys(),
        START,
        end,
        check_run_period(loaded.strategy.research.periods, START, end),
        name=name,
        log=lambda _: None,
    )
