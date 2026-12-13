"""Scan catalogue and funnel cascade on a small synthetic market."""

from __future__ import annotations

import math
from datetime import date
from itertools import pairwise

import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from noam.core.calendar import xnys
from noam.features import scans
from noam.features.cascade import STAGES, cascade, top_eliminations, yearly
from noam.features.evaluate import evaluate

N = 320


def _stock(name: str, drift: float, width: float) -> pl.DataFrame:
    close = [20.0 * math.exp(drift * i) * (1 + 0.03 * math.sin(i / 3)) for i in range(N)]
    high = [c * (1 + width) for c in close]
    low = [c * (1 - width) for c in close]
    open_ = [c * (1 - width / 2) for c in close]
    return bars(name, close, high=high, low=low, open_=open_, volume=[3e6] * N)


@pytest.fixture(scope="module")
def market() -> tuple[pl.DataFrame, dict[str, pl.DataFrame]]:
    parts = [_stock("LEAD", 0.004, 0.03)]
    parts += [_stock(f"S{i:02d}", 0.0002 * i - 0.001, 0.01) for i in range(12)]
    spy = bars("SPY", [400.0 * math.exp(0.0005 * i) for i in range(N)])
    df = frame(*parts)
    results = evaluate(df, scans.programs(), {"SPY": spy})
    # A smooth exponential trend never forms a base: the base filters (tested on their own
    # in test_patterns) are forced true for the leader to exercise the whole cascade.
    lead = pl.col("instrument_id") == "LEAD"
    results = results.with_columns(
        [pl.when(lead).then(True).otherwise(pl.col(c)).alias(c) for c in ("CON-001", "TEC-007")]
    )
    return results, {"SPY": spy}


def test_every_rule_of_the_catalogue_compiles() -> None:
    programs = scans.programs()
    assert set(programs) == {r.id for r in scans.all_rules()} | {scans.RANK_BY}
    assert programs[scans.GAP.id].space == "open"


def test_leader_is_detected_and_actionable(market: tuple[pl.DataFrame, dict]) -> None:
    results, _ = market
    result = cascade(results, xnys(), start=date(2025, 1, 2))
    per = result.per_session
    assert per.height > 0
    # Counts never grow along the cascade.
    for a, b in pairwise(STAGES[1:]):
        assert (per[a] >= per[b]).all(), (a, b)
    assert (per["univers"] >= per["scans"]).all()
    weekly = per.filter(pl.col("week_end"))
    assert (weekly["SCN-002"] >= weekly["SC-W04"]).all()
    lead = result.actionable.filter(pl.col("instrument_id") == "LEAD")
    assert lead.height > 0
    assert "SC-W04" in lead["labels"][0]


def test_actionable_list_is_capped_and_ranked(market: tuple[pl.DataFrame, dict]) -> None:
    results, _ = market
    capped = cascade(results, xnys(), start=date(2025, 1, 2), max_size=1)
    assert (capped.per_session["actionnable"] <= 1).all()
    assert capped.actionable.group_by("session").len()["len"].max() == 1


def test_yearly_statistics_and_eliminations(market: tuple[pl.DataFrame, dict]) -> None:
    results, _ = market
    result = cascade(results, xnys(), start=date(2025, 1, 2))
    stats = yearly(result.per_session, ["univers", "SCN-002", "actionnable"])
    assert set(stats.columns) == {"count", "year", "sessions", "min", "median", "p95", "max"}
    assert stats.filter(pl.col("count") == "univers")["max"][0] == 13
    top = top_eliminations(result.eliminations)
    assert set(top["stage"].unique()) <= {stage for stage, _ in scans.FILTER_STAGES}
    assert set(top.columns) == {"year", "stage", "rule", "false", "unknown"}


def test_a_rule_unknown_because_another_fails_is_not_counted_false(
    market: tuple[pl.DataFrame, dict],
) -> None:
    results, _ = market
    # CON-001 fails everywhere: TEC-007, which needs its base, is UNKNOWN, never FALSE.
    no_base = results.with_columns(
        pl.lit(False).alias("CON-001"), pl.lit(None, dtype=pl.Boolean).alias("TEC-007")
    )
    result = cascade(no_base, xnys(), start=date(2025, 1, 2))
    top = top_eliminations(result.eliminations).filter(pl.col("stage") == "base")
    by_rule = {row["rule"]: row for row in top.iter_rows(named=True)}
    assert by_rule["TEC-007"]["false"] == 0
    assert by_rule["TEC-007"]["unknown"] == by_rule["CON-001"]["false"] > 0
    assert top["rule"][0] == "CON-001"


def test_filters_use_the_row_of_the_previous_session(market: tuple[pl.DataFrame, dict]) -> None:
    results, _ = market
    # Breaking the trend filter on a single day removes the leader from ACTIONNABLE on the
    # next session only; the cohort keeps it as a candidate.
    day = date(2025, 2, 12)  # a Wednesday
    broken = results.with_columns(
        pl.when((pl.col("instrument_id") == "LEAD") & (pl.col("session") == day))
        .then(False)
        .otherwise(pl.col("TEC-002"))
        .alias("TEC-002")
    )
    result = cascade(broken, xnys(), start=date(2025, 1, 2))
    act = result.actionable.filter(pl.col("instrument_id") == "LEAD")["session"].to_list()
    nxt = xnys().next_session(day)
    assert day in act and nxt not in act and xnys().next_session(nxt) in act


def test_size_alert_is_on_the_watchlist_not_on_actionable() -> None:
    from noam.features.report import WATCHLIST_MAX, _alerts  # pyright: ignore[reportPrivateUsage]

    per = pl.DataFrame({"scans": [120, WATCHLIST_MAX + 1, 90], "actionnable": [3, 0, 2]})
    text = "\n".join(_alerts(per))
    assert f"ALERTE : 1 séances avec plus de {WATCHLIST_MAX}" in text
    assert "ACTIONNABLE : médiane 2.0 ; séances sans aucun ACTIONNABLE : 1 sur 3" in text
    quiet = "\n".join(_alerts(per.with_columns(pl.lit(80).alias("scans"))))
    assert "ALERTE" not in quiet
