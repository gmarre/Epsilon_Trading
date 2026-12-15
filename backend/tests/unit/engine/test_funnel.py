"""Pass A (engine/funnel.py) on a small synthetic market: the Noam YAML gives the P1-06
cascade, failed criteria, ranking, regime, causality and replay."""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl
import pytest
import yaml

from fixtures.features_factory import bars, frame
from noam.core.calendar import xnys
from noam.engine.funnel import (
    TRADABLE,
    FilterStep,
    FunnelError,
    FunnelPlan,
    RankStep,
    compile_plan,
    regime_sessions,
    run_funnel,
)
from noam.engine.session_note import off_watchlist_ids, open_scan_ids
from noam.features import scans
from noam.features.cascade import cascade
from noam.features.evaluate import evaluate
from noam.features.expr import compile_expression
from noam.features.store import vix_frame
from noam.settings import REPO_ROOT
from noam.strategy.schema import FilterStage, RegimeSituationalAwareness, Strategy, UnionStage
from noam.strategy.validate import load_strategy

CAL = xnys()
N = 320
START = date(2025, 1, 2)
END = date(2025, 3, 31)
STRATEGIES = REPO_ROOT / "strategies"
FORCED = ("CON-001", "TEC-007")  # a smooth trend never forms a base (see test_cascade)
V0 = STRATEGIES / "_drafts" / "noam_breakout_long_v0"  # the P1-06 catalogue, as written (D70)
V2 = STRATEGIES / "_drafts" / "noam_breakout_long_v2"  # first verdict (D78)


def _stock(name: str, drift: float, width: float) -> pl.DataFrame:
    close = [20.0 * math.exp(drift * i) * (1 + 0.03 * math.sin(i / 3)) for i in range(N)]
    return bars(
        name,
        close,
        high=[c * (1 + width) for c in close],
        low=[c * (1 - width) for c in close],
        open_=[c * (1 - width / 2) for c in close],
        volume=[3e6] * N,
    )


def _index(name: str, level: float, drift: float) -> pl.DataFrame:
    close = [level * math.exp(drift * i) * (1 + 0.01 * math.sin(i / 5)) for i in range(N)]
    return bars(name, close).with_columns(pl.lit(name).alias("ticker"))


def _vix(values: Sequence[float | None]) -> pl.DataFrame:
    days = bars("SPY", [1.0] * N).get_column("session")
    raw = pl.DataFrame(
        {"session": days, "open": values, "high": values, "low": values, "close": values},
        schema={
            "session": pl.Date,
            "open": pl.Float64,
            "high": pl.Float64,
            "low": pl.Float64,
            "close": pl.Float64,
        },
    )
    return vix_frame(raw.filter(pl.col("close").is_not_null()))


def references(vix: Sequence[float | None] | None = None) -> dict[str, pl.DataFrame]:
    return {
        "SPY": _index("SPY", 400.0, 0.0005),
        "QQQ": _index("QQQ", 300.0, 0.0006),
        "IWM": _index("IWM", 200.0, -0.0002),
        "VIX": _vix(vix if vix is not None else [15.0] * N),
    }


@pytest.fixture(scope="module")
def daily() -> pl.DataFrame:
    parts = [_stock("LEAD", 0.004, 0.03)]
    parts += [_stock(f"S{i:02d}", 0.0002 * i - 0.001, 0.01) for i in range(12)]
    return frame(*parts).with_columns(pl.col("instrument_id").alias("ticker"))


@pytest.fixture(scope="module")
def strategy() -> Strategy:
    loaded = load_strategy(V0)
    assert loaded.ok, loaded.issues
    assert loaded.strategy is not None
    return loaded.strategy


@pytest.fixture(scope="module")
def plan(strategy: Strategy) -> FunnelPlan:
    return compile_plan(strategy)


def _force_bases(results: pl.DataFrame, columns: list[str]) -> pl.DataFrame:
    lead = pl.col("instrument_id") == "LEAD"
    return results.with_columns(
        [pl.when(lead).then(True).otherwise(pl.col(c)).alias(c) for c in columns]
    )


def evaluated(daily: pl.DataFrame, plan: FunnelPlan, refs: dict[str, pl.DataFrame]) -> pl.DataFrame:
    results = evaluate(daily, plan.programs, refs)
    return _force_bases(results, [f"crit:{c}" for c in FORCED])


# --- plan ---------------------------------------------------------------------------------


def test_the_noam_plan_has_the_stages_of_the_cascade(plan: FunnelPlan) -> None:
    assert [s.id for s in plan.steps] == ["tendance", "momentum", "base", TRADABLE, "classement"]
    tradable = plan.steps[3]
    assert isinstance(tradable, FilterStep)
    assert (
        plan.programs[tradable.criteria[0][1]].canonical
        == compile_expression("C >= 5 AND DVOL20 >= 20000000").canonical
    )
    rank = plan.steps[4]
    assert isinstance(rank, RankStep)
    assert rank.keys == (("rank:classement:0", True), ("instrument_id", False))
    assert rank.max_size == scans.MAX_SIZE
    assert plan.branches["gap"].at == "open"
    assert plan.programs["branch:scans:gap"].space == "open"
    assert plan.branches["sc_w01"].cadence == "weekly"
    assert plan.branches["power"].cadence == "daily"
    assert plan.regime.kind == "situational_awareness"


def test_the_noam_yaml_carries_the_p1_06_catalogue(plan: FunnelPlan) -> None:
    def canonical(text: str, space: str = "daily") -> str:
        return compile_expression(text, space).canonical  # pyright: ignore[reportArgumentType]

    for _, rules in scans.FILTER_STAGES[:-1]:
        for rule in rules:
            assert plan.programs[f"crit:{rule.id}"].canonical == canonical(rule.expr), rule.id
    for rule in scans.WEEKLY:
        branch = f"branch:scans:sc_w0{rule.id[-1]}"
        expected = canonical(f"{scans.BASE.expr} AND {rule.expr}")
        assert plan.programs[branch].canonical == expected, rule.id
    assert plan.programs["branch:scans:power"].canonical == canonical(scans.POWER.expr)
    assert plan.programs["branch:scans:gap"].canonical == canonical(scans.GAP.expr, "open")
    assert plan.programs["keep:scans"].canonical == canonical(scans.KEEP.expr)
    assert plan.programs["rank:classement:0"].canonical == canonical(scans.RANK_BY)
    assert plan.programs["level:pivot"].canonical == canonical(scans.PIVOT)


def test_the_v2_draft_is_v0_with_the_base_of_d70() -> None:
    def document(folder: Path) -> dict[str, Any]:
        return yaml.safe_load((folder / "strategy.yaml").read_text(encoding="utf-8"))

    v0, v2 = document(V0), document(V2)
    base = "base_len(5, 25, least(4 * ADR20, 35), 20, 15) >= 5"
    stages = {s["id"]: s for s in v2["funnel"]["stages"]}
    assert stages["base"]["all"] == [{"id": "CON-001", "label": "Base", "when": base}]
    assert stages["base"]["bonus"] == [
        {"when": "base_updown(5, 25, least(4 * ADR20, 35), 20, 15) >= 1.2"}
    ]
    assert stages["classement"]["by"] == ["-BONUS", "-MOM_RATING", "instrument_id"]
    assert v2["funnel"]["levels"]["pivot"] == "base_high(5, 25, least(4 * ADR20, 35), 20, 15)"
    # everything else is the V0 profile
    for doc in (v0, v2):
        del doc["meta"]["id"], doc["meta"]["name"]
        doc["funnel"]["stages"] = [
            s for s in doc["funnel"]["stages"] if s["id"] not in ("base", "classement")
        ]
        del doc["funnel"]["levels"]["pivot"], doc["funnel"]["context"]
    assert v2 == v0


def test_the_plan_version_has_every_mandatory_criterion() -> None:
    """D79: the criteria of the plan of Noam are filters, the titles found in session are
    candidates without entering the watchlist of the session note."""
    strategy = load_strategy(STRATEGIES / "noam_breakout_long").strategy
    assert strategy is not None
    stages = {st.id: st for st in strategy.funnel.stages}
    ids = [cid for st in stages.values() if isinstance(st, FilterStage) for cid, _ in st.criteria()]
    assert ids == [
        *("TEC-002", "TEC-003", "TEC-003-PENTE"),
        *("MOM-001", "MOM-001-MM50", "MOM-002", "MOM-003", "MOM-004", "TEC-004", "TEC-005"),
        "CON-001",
        *("TEC-001", "TEC-006", "TEC-007"),  # impulse: the sessions before the base (D81)
        *("CON-002", "CON-003"),  # the base
    ]
    branches = {
        b.id: b.when for st in stages.values() if isinstance(st, UnionStage) for b in st.branches
    }
    for scan in ("sc_w01", "sc_w02", "sc_w03"):
        assert ">= 95" in branches[scan] and "MOM" not in branches[scan]
    regime = strategy.regime
    assert isinstance(regime, RegimeSituationalAwareness)
    assert (regime.note_watchlist, regime.empty_watchlist) == ("scans", "neutral")
    assert off_watchlist_ids(strategy) == {"live_rvol"}
    assert open_scan_ids(strategy) == {"gap", "live_rvol"}
    assert [fid for fid, _ in strategy.entry.named_filters()] == ["ENT-002", "ENT-003"]


def _with(strategy: Strategy, path: list[str], value: object) -> Strategy:
    document: dict[str, Any] = strategy.model_dump(mode="json", by_alias=True)
    node = document
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = value
    return Strategy.model_validate(yaml.safe_load(yaml.safe_dump(document)))


def test_unsupported_universes_are_refused(strategy: Strategy) -> None:
    other = _with(strategy, ["universe", "exchanges"], ["NASDAQ"])
    with pytest.raises(FunnelError, match="MAR-001"):
        compile_plan(other)


# --- equivalence with the P1-06 cascade ---------------------------------------------------


@pytest.fixture(scope="module")
def run(daily: pl.DataFrame, plan: FunnelPlan):
    refs = references()
    return run_funnel(evaluated(daily, plan, refs), refs, CAL, plan, start=START, end=END)


def test_pass_a_gives_the_candidates_and_the_list_of_the_cascade(
    daily: pl.DataFrame, plan: FunnelPlan, run
) -> None:
    refs = {"SPY": references()["SPY"]}
    old_results = _force_bases(evaluate(daily, scans.programs(), refs), list(FORCED))
    old = cascade(old_results.filter(pl.col("session") <= END), CAL, start=START)
    log = run.log
    assert log.height > 0
    pairs = ["session", "instrument_id"]
    assert log.select(pairs).sort(pairs).equals(old.candidates.select(pairs).sort(pairs))
    new_list = log.filter(pl.col("selected")).select(*pairs, "rank").sort(pairs)
    old_list = old.actionable.select(*pairs, pl.col("rank").cast(pl.Int32)).sort(pairs)
    assert new_list.height > 0
    assert new_list.equals(old_list)
    counts = run.sessions.select("session", "scans", "tendance", "momentum", "base", TRADABLE)
    expected = old.per_session.select(
        "session",
        pl.col("scans").cast(pl.Int64),
        pl.col("tendance").cast(pl.Int64),
        pl.col("momentum").cast(pl.Int64),
        pl.col("base").cast(pl.Int64),
        pl.col("achat").cast(pl.Int64).alias(TRADABLE),
    )
    assert counts.sort("session").equals(expected.sort("session"))


def test_labels_are_the_branches_that_hold_the_candidate(run) -> None:
    lead = run.log.filter(pl.col("instrument_id") == "LEAD")
    labels = set(lead.get_column("labels").explode().to_list())
    assert "sc_w04" in labels


# --- failed criteria (D65) ----------------------------------------------------------------


def test_failed_criteria_list_every_false_and_unknown_criterion(
    daily: pl.DataFrame, plan: FunnelPlan
) -> None:
    refs = references()
    # declining or flat stocks made candidates by a forced Power detection
    weak = pl.col("instrument_id").is_in(["S00", "S03", "S06"])
    results = evaluated(daily, plan, refs).with_columns(
        (weak | pl.col("branch:scans:power")).alias("branch:scans:power")
    )
    log = run_funnel(results, refs, CAL, plan, start=START, end=END).log
    ids = {cid for cid, _ in plan.criteria}
    for row in log.iter_rows(named=True):
        failed, unknown = set(row["failed"]), set(row["unknown"])
        assert failed <= ids and unknown <= ids and not failed & unknown
        assert row["n_failed"] == len(failed) + len(unknown)
        assert (row["n_failed"] == 0) == (row["stopped_at"] in (None, "regime", "classement"))
    # the stage that stopped a row holds one of its failed criteria, earlier stages none
    stages = [s for s in plan.steps if isinstance(s, FilterStep)]
    stopped = log.filter(pl.col("stopped_at").is_in([s.id for s in stages]))
    assert stopped.height > 0
    for row in stopped.iter_rows(named=True):
        missed = set(row["failed"] + row["unknown"])
        position = [s.id for s in stages].index(row["stopped_at"])
        assert missed & {cid for cid, _ in stages[position].criteria}
        for earlier in stages[:position]:
            assert not missed & {cid for cid, _ in earlier.criteria}


def test_levels_are_frozen_at_d_minus_1(daily: pl.DataFrame, strategy: Strategy) -> None:
    plan = compile_plan(_with(strategy, ["funnel", "levels"], {"pivot": "MAXH20"}))
    refs = references()
    results = evaluated(daily, plan, refs)
    log = run_funnel(results, refs, CAL, plan, start=START, end=END).log
    values = results.select(
        pl.col("session").alias("d1"), "instrument_id", pl.col("level:pivot").alias("expected")
    )
    log = log.with_columns(
        pl.col("session").map_elements(CAL.previous_session, return_dtype=pl.Date).alias("d1")
    ).join(values, on=["d1", "instrument_id"], how="left")
    assert log.height > 0
    assert log.get_column("level_pivot").null_count() == 0
    assert (log.get_column("level_pivot") == log.get_column("expected")).all()


def test_context_values_are_written_at_d_minus_1(daily: pl.DataFrame, strategy: Strategy) -> None:
    context = {"base_sessions": "base_len(5, 20, 15)", "range20": "MAXH20 / MINL20"}
    plan = compile_plan(_with(strategy, ["funnel", "context"], context))
    refs = references()
    results = evaluated(daily, plan, refs)
    log = run_funnel(results, refs, CAL, plan, start=START, end=END).log
    values = results.select(
        pl.col("session").alias("d1"), "instrument_id", pl.col("ctx:range20").alias("expected")
    )
    log = log.with_columns(
        pl.col("session").map_elements(CAL.previous_session, return_dtype=pl.Date).alias("d1")
    ).join(values, on=["d1", "instrument_id"], how="left")
    assert log.height > 0 and {"ctx_base_sessions", "ctx_range20"} <= set(log.columns)
    assert (log.get_column("ctx_range20") == log.get_column("expected")).all()
    assert log.get_column("ctx_base_sessions").min() >= 0  # pyright: ignore[reportOperatorIssue]


# --- regime --------------------------------------------------------------------------------


def test_a_missing_vix_blocks_the_session(daily: pl.DataFrame, plan: FunnelPlan, run) -> None:
    sessions = run.sessions
    assert not sessions.get_column("regime_blocked").any()
    day = run.log.filter(pl.col("selected")).get_column("session")[0]
    vix: list[float | None] = [15.0] * N
    days = bars("SPY", [1.0] * N).get_column("session").to_list()
    vix[days.index(CAL.previous_session(day))] = None  # VIX of D-1 missing
    refs = references(vix)
    blocked = run_funnel(evaluated(daily, plan, refs), refs, CAL, plan, start=START, end=END)
    row = blocked.sessions.filter(pl.col("session") == day).row(0, named=True)
    assert row["regime_blocked"] and row["regime_unknown"] and row["actionable"] == 0
    rows = blocked.log.filter((pl.col("session") == day) & pl.col("selected"))
    assert rows.height > 0
    assert rows.get_column("stopped_at").to_list() == ["regime"] * rows.height
    assert not rows.get_column("actionable").any()


def test_the_sa_daily_part_counts_the_unfavourable_conditions(plan: FunnelPlan) -> None:
    refs = references([25.0] * N)  # VIX above 20 every day
    table = regime_sessions(plan.regime, refs, CAL, CAL.sessions_in_range(START, END))
    assert table.get_column("regime_unfavourable").min() >= 1  # pyright: ignore[reportOperatorIssue]
    assert table.get_column("sa_vix").all()
    assert table.get_column("size_multiplier").null_count() == table.height  # set in pass C
    assert table.get_column("allow_long").all()


def test_a_count_regime_refusing_long_empties_the_list(
    daily: pl.DataFrame, strategy: Strategy
) -> None:
    regime = {
        "enabled": True,
        "type": "rules",
        "mode": "count",
        "conditions": {"vix_high": "VIX.C > 20"},
        "outcomes": {
            "0": {"size_multiplier": 1.0, "allow_long": True, "allow_short": False},
            "1+": {"size_multiplier": 0.0, "allow_long": False, "allow_short": False},
        },
    }
    plan = compile_plan(_with(strategy, ["regime"], regime))
    days = bars("SPY", [1.0] * N).get_column("session").to_list()
    switch = days.index(date(2025, 2, 14))
    vix: list[float | None] = [15.0 if i < switch else 30.0 for i in range(N)]
    refs = references(vix)
    result = run_funnel(evaluated(daily, plan, refs), refs, CAL, plan, start=START, end=END)
    sessions = result.sessions
    calm = sessions.filter(pl.col("regime_outcome") == "0")
    stress = sessions.filter(pl.col("regime_outcome") == "1+")
    assert calm.height > 0 and stress.height > 0
    assert stress.get_column("actionable").sum() == 0
    assert calm.get_column("size_multiplier").to_list() == [1.0] * calm.height


# --- ranking ------------------------------------------------------------------------------


def test_truncation_stops_the_rows_beyond_max_size(daily: pl.DataFrame, strategy: Strategy) -> None:
    document = strategy.model_dump(mode="json", by_alias=True)
    document["funnel"]["stages"][-1]["max_size"] = 1
    plan = compile_plan(Strategy.model_validate(document))
    refs = references()
    results = evaluated(daily, plan, refs).with_columns(
        pl.when(pl.col("instrument_id").is_in(["S10", "S11"]))
        .then(True)
        .otherwise(pl.col(c))
        .alias(c)
        for c in plan.programs
        if c.startswith("crit:") or c.startswith("branch:scans:power")
    )
    result = run_funnel(results, refs, CAL, plan, start=START, end=END)
    log = result.log
    assert log.filter(pl.col("selected")).group_by("session").len().get_column("len").max() == 1
    cut = log.filter(pl.col("stopped_at") == "classement")
    assert cut.height > 0
    assert (cut.get_column("rank") > 1).all()


def test_a_rank_on_bonus_puts_the_bonus_rows_first(daily: pl.DataFrame, strategy: Strategy) -> None:
    document = strategy.model_dump(mode="json", by_alias=True)
    base = next(s for s in document["funnel"]["stages"] if s["id"] == "base")
    base["bonus"] = [{"when": "C > 0"}]  # one point for every row: the order stays total
    document["funnel"]["stages"][-1]["by"] = ["-BONUS", "-MOM_RATING", "instrument_id"]
    plan = compile_plan(Strategy.model_validate(document))
    assert "bonus" not in plan.row_columns  # computed by pass A, never read on D-1
    refs = references()
    log = run_funnel(evaluated(daily, plan, refs), refs, CAL, plan, start=START, end=END).log
    assert log.height > 0
    ranked = log.filter(pl.col("rank").is_not_null())
    assert (ranked.get_column("bonus") == 1.0).all()


# --- causality and replay -----------------------------------------------------------------


def test_truncating_after_t_changes_nothing_up_to_t(
    daily: pl.DataFrame, plan: FunnelPlan, run
) -> None:
    cut = date(2025, 2, 14)
    refs = {k: v.filter(pl.col("session") <= cut) for k, v in references().items()}
    short = frame(daily.filter(pl.col("session") <= cut).drop("next_open")).with_columns(
        pl.col("instrument_id").alias("ticker")
    )
    truncated = run_funnel(evaluated(short, plan, refs), refs, CAL, plan, start=START, end=cut)
    before = run.log.filter(pl.col("session") <= cut)
    assert truncated.log.equals(before)
    assert truncated.sessions.equals(run.sessions.filter(pl.col("session") <= cut))


def test_two_runs_give_the_same_output(daily: pl.DataFrame, plan: FunnelPlan, run) -> None:
    refs = references()
    again = run_funnel(evaluated(daily, plan, refs), refs, CAL, plan, start=START, end=END)
    assert again.log.equals(run.log)
    assert again.sessions.equals(run.sessions)
