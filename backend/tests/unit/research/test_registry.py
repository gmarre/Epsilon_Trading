"""Run registry (ADR 0019): D62 lock and journal, trial counter, partial runs."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa

from noam.core.clock import FixedClock
from noam.research.registry import (
    Registry,
    RunRefused,
    RunRequest,
    default_db_url,
    open_engine,
    runs_table,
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


def test_a_run_folder_is_kept_relative_and_old_absolute_ones_still_resolve(
    registry: Registry, folder: Path
) -> None:
    """DATA_ROOT moves from N: (Windows) to /srv (Linux) with its database (DEP-01)."""
    p = registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=False)
    run = registry.register(p, command="api", warn=lambda _: None)
    with registry.engine.begin() as conn:
        stored = conn.execute(sa.select(runs_table.c.folder)).scalar_one()
        assert stored == "runs/1"
        conn.execute(runs_table.update().values(folder="N:\\Epsilon_Trading\\NOAM_DATA\\runs\\1"))
    again = registry.get(run.id)
    assert again is not None and again.folder == registry.runs_root / "1"
    assert (again.folder / "manifest.json").is_file()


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


def test_the_family_is_the_declared_one(registry: Registry, folder: Path, tmp_path: Path) -> None:
    """D72: any change inside the family counts, even a change of structure; a variant
    with another id but the same `meta.family` shares the trial budget."""
    p = registry.prepare(_request(folder, "2018-01-02", "2024-12-31"), produces_results=True)
    assert p.family == "noam_breakout_long"
    run = registry.register(p, command="api", warn=lambda _: None)
    registry.finish(run.id, "succeeded", headline={"trades": 1})

    variant = tmp_path / "strategies" / "noam_breakout_long_vx"
    shutil.copytree(folder, variant)
    text = (variant / "strategy.yaml").read_text(encoding="utf-8")
    text = text.replace("id: noam_breakout_long\n", "id: noam_breakout_long_vx\n", 1)
    text = text.replace("price_min: 5 ", "price_min: 9 ", 1)  # a value
    text = text.replace('label: "Force relative"', 'label: "RS"', 1)  # a string
    (variant / "strategy.yaml").write_text(text, encoding="utf-8")
    q = registry.prepare(_request(variant, "2018-01-02", "2024-12-31"), produces_results=True)
    assert q.family == "noam_breakout_long" and q.trials_used == 1


def test_a_strategy_without_a_family_is_refused(registry: Registry, folder: Path) -> None:
    text = (folder / "strategy.yaml").read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines(keepends=True) if not ln.startswith("  family:")]
    (folder / "strategy.yaml").write_text("".join(lines), encoding="utf-8")
    with pytest.raises(RunRefused, match=r"meta\.family"):
        registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=False)


def test_a_version_is_one_content(registry: Registry, folder: Path) -> None:
    """STRATEGY_TEMPLATE §5.7: a content change under the same `meta.version` is refused."""
    p = registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=True)
    run = registry.register(p, command="api", warn=lambda _: None)
    registry.finish(run.id, "succeeded", headline={"trades": 1})
    # the same content runs again
    registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=True)

    text = (folder / "strategy.yaml").read_text(encoding="utf-8")
    (folder / "strategy.yaml").write_text(
        text.replace("price_min: 5 ", "price_min: 9 ", 1), "utf-8"
    )
    with pytest.raises(RunRefused, match=r"meta\.version") as refused:
        registry.prepare(_request(folder, "2018-01-02", "2022-12-30"), produces_results=True)
    assert refused.value.kind == "changed"
    assert registry.version_conflict("noam_breakout_long", p.strategy.meta.version, "x") == run.id
