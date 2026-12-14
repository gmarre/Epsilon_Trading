"""Run registry (ADR 0019): D62 lock and journal, trial counter, partial runs."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from noam.core.clock import FixedClock
from noam.research.registry import (
    Registry,
    RunRefused,
    RunRequest,
    default_db_url,
    family_hash,
    open_engine,
)
from noam.settings import REPO_ROOT

NOAM = REPO_ROOT / "strategies" / "noam_breakout_long"


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    target = tmp_path / "strategies" / "noam_breakout_long"
    shutil.copytree(NOAM, target)
    return target


@pytest.fixture
def registry(tmp_path: Path) -> Registry:
    root = tmp_path / "data"
    (root / "logs").mkdir(parents=True)
    clock = FixedClock(datetime(2026, 12, 14, 10, 0, tzinfo=UTC))
    return Registry(open_engine(default_db_url(root)), root, clock)


def _request(folder: Path, start: str, end: str, **kw: object) -> RunRequest:
    return RunRequest(folder, date.fromisoformat(start), date.fromisoformat(end), **kw)  # type: ignore[arg-type]


def test_a_run_gets_a_folder_with_its_manifest_and_strategy(
    registry: Registry, folder: Path
) -> None:
    p = registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=False)
    run = registry.register(p, command="api", warn=lambda _: None)
    assert run.id == 1 and run.status == "queued"
    assert run.touched == ("train",)
    manifest = json.loads((run.folder / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["strategy"]["content_hash"] == p.loaded.content_hash
    assert manifest["parameters"]["capital"] == 10_000.0
    copy = run.folder / "_strategy" / "strategy.yaml"
    assert copy.read_bytes() == (folder / "strategy.yaml").read_bytes()
    again = registry.reload(run)  # the worker reloads the copy
    assert again.loaded.content_hash == run.content_hash and again.use.touched == ("train",)


def test_validation_is_refused_without_the_flag_and_journaled_with_it(
    registry: Registry, folder: Path
) -> None:
    with pytest.raises(RunRefused, match="verrouillée"):
        registry.prepare(_request(folder, "2018-01-02", "2025-06-30"), produces_results=True)
    assert registry.list() == []
    warnings: list[str] = []
    p = registry.prepare(
        _request(folder, "2018-01-02", "2025-06-30", unlock_validation=True), produces_results=True
    )
    run = registry.register(p, command="api", warn=warnings.append)
    assert run.validation_unlocked
    assert warnings and "DÉVERROUILLAGE" in warnings[0]
    journal = registry.data_root / "logs" / "validation_unlocks.jsonl"
    entry = json.loads(journal.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["command"] == "api" and entry["strategy"] == "noam_breakout_long"


def test_only_runs_with_results_on_the_test_period_count_as_trials(
    registry: Registry, folder: Path
) -> None:
    # passes A and B only: touches the test period, but never counts and shows no metric
    p = registry.prepare(_request(folder, "2018-01-02", "2024-12-31"), produces_results=False)
    assert not p.would_count_as_trial and p.warnings
    partial = registry.register(p, command="api", warn=lambda _: None)
    done = registry.finish(partial.id, "partial", headline={"trades": 3})
    assert not done.counts_as_trial and done.headline is None
    assert registry.trials_used(p.family) == 0

    # with results: counted
    q = registry.prepare(_request(folder, "2018-01-02", "2024-12-31"), produces_results=True)
    assert q.would_count_as_trial
    run = registry.register(q, command="api", warn=lambda _: None)
    done = registry.finish(run.id, "succeeded", headline={"trades": 3})
    assert done.counts_as_trial and done.family_trial_count == 1
    assert registry.trials_used(q.family) == 1

    # train only: never counted
    r = registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=True)
    run = registry.register(r, command="api", warn=lambda _: None)
    assert not registry.finish(run.id, "succeeded", headline={"trades": 1}).counts_as_trial


def test_the_trial_budget_refuses_runs_that_would_count(registry: Registry, folder: Path) -> None:
    text = (folder / "strategy.yaml").read_text(encoding="utf-8")
    (folder / "strategy.yaml").write_text(
        text.replace("max_trials: 20", "max_trials: 1"), encoding="utf-8"
    )
    p = registry.prepare(_request(folder, "2018-01-02", "2024-12-31"), produces_results=True)
    run = registry.register(p, command="api", warn=lambda _: None)
    registry.finish(run.id, "succeeded", headline={"trades": 1})
    with pytest.raises(RunRefused, match="plafond d'essais"):
        registry.prepare(_request(folder, "2018-01-02", "2024-12-31"), produces_results=True)
    # a run that cannot count is still allowed
    registry.prepare(_request(folder, "2018-01-02", "2024-12-31"), produces_results=False)
    registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=True)


def test_an_invalid_strategy_or_a_hard_rule_breach_is_refused(
    registry: Registry, folder: Path
) -> None:
    (folder / "strategy.yaml").write_text("meta: {}\n", encoding="utf-8")
    with pytest.raises(RunRefused, match="stratégie invalide"):
        registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=False)


def test_the_family_ignores_meta_and_parameter_values() -> None:
    base = {
        "meta": {"id": "a", "version": "1.0.0"},
        "funnel": {"stages": [{"when": "ADR20 > 4", "max_size": 300, "on": True}]},
    }
    variant = {
        "meta": {"id": "b", "version": "1.1.0"},
        "funnel": {"stages": [{"when": "ADR20 > 4.5", "max_size": 200, "on": False}]},
    }
    other = {
        "meta": {"id": "a", "version": "1.0.0"},
        "funnel": {"stages": [{"when": "ADR20 > 4 AND RS25 > 0", "max_size": 300, "on": True}]},
    }
    assert family_hash(base) == family_hash(variant)
    assert family_hash(base) != family_hash(other)
    # indicator names keep their digits: ADR20 and ADR10 are different structures
    assert family_hash({"x": "ADR20 > 4"}) != family_hash({"x": "ADR10 > 4"})


def test_moving_the_periods_keeps_the_family() -> None:
    a = {"research": {"periods": {"test": {"from": date(2023, 1, 1)}}}}
    b = {"research": {"periods": {"test": {"from": date(2024, 1, 1)}}}}
    assert family_hash(a) == family_hash(b)
