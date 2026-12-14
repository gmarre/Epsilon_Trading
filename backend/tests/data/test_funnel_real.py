"""P1-08 acceptance on the real data: pass A from Noam's rules as written (V0, D70) gives the
P1-06 cascade, in less than two minutes over 2018-2024 (run `noam features build` and
`noam funnel --strategy strategies/_drafts/noam_breakout_long_v0 ...` first: both feature
stores must exist). The reference YAML is V2 since D70: its base differs from P1-06."""

from __future__ import annotations

import time
from datetime import date

import polars as pl
import pytest

from noam.core.calendar import xnys
from noam.engine.funnel import compile_plan, run_funnel
from noam.engine.pass_a import strategy_folder, strategy_store
from noam.features import report
from noam.features.cascade import cascade
from noam.settings import get_settings
from noam.strategy.validate import load_strategy

pytestmark = pytest.mark.data

START, END = date(2018, 1, 2), date(2024, 12, 31)  # train and test (D62)


def test_pass_a_gives_the_p1_06_cascade_in_less_than_two_minutes() -> None:
    root = get_settings().data_root
    loaded = load_strategy(strategy_folder("_drafts/noam_breakout_long_v0"))
    assert loaded.ok and loaded.strategy is not None
    plan = compile_plan(loaded.strategy)
    new_store = strategy_store(root, plan)
    old_store = report.store(root)
    if not (new_store.is_built() and old_store.is_built()):
        pytest.skip("feature stores not built")
    calendar = xnys()

    began = time.perf_counter()
    columns = ["session", "instrument_id", "ticker", "in_universe", *plan.programs]
    results = new_store.results(columns).filter(pl.col("session") <= END).collect()
    new = run_funnel(results, new_store.references(), calendar, plan, start=START, end=END)
    elapsed = time.perf_counter() - began
    assert elapsed < 120, elapsed

    old_columns = ["session", "instrument_id", "in_universe", *old_store.programs]
    old_results = old_store.results(old_columns).filter(pl.col("session") <= END).collect()
    old = cascade(old_results, calendar, start=START)

    pairs = ["session", "instrument_id"]
    assert new.log.select(pairs).sort(pairs).equals(old.candidates.select(pairs).sort(pairs))
    selected = new.log.filter(pl.col("selected")).select(*pairs, "rank").sort(pairs)
    listed = old.actionable.select(*pairs, pl.col("rank").cast(pl.Int32)).sort(pairs)
    assert selected.equals(listed)
