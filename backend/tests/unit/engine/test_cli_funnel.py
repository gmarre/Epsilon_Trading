"""`noam funnel` on a synthetic DATA_ROOT: outputs, manifest and the validation lock (D62)."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest

from fixtures.cli_runner import Cli
from fixtures.features_factory import bars, write_market
from noam.settings import Settings, get_settings

COUNT = 300  # sessions from 2024-01-02 to early 2025


@pytest.fixture(scope="module")
def data_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("noam_data")
    write_market(root, COUNT)
    market = root / "base" / "market"
    proxies = [
        bars(name, [level * math.exp(drift * i) for i in range(COUNT)])
        .with_columns(pl.lit(name).alias("ticker"))
        .drop("in_universe")
        for name, level, drift in (("SPY", 400.0, 0.0005), ("QQQ", 300, 0.0006), ("IWM", 200, 0))
    ]
    pl.concat(proxies).write_parquet(market / "proxies.parquet")
    spy = proxies[0]
    spy.select(
        "session",
        pl.lit(15.0).alias("open"),
        pl.lit(16.0).alias("high"),
        pl.lit(14.0).alias("low"),
        pl.lit(15.0).alias("close"),
    ).write_parquet(market / "vix.parquet")
    return root


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, data_root: Path) -> Iterator[Path]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATA_ROOT", str(data_root))
    get_settings.cache_clear()
    yield data_root
    get_settings.cache_clear()


def test_the_validation_period_is_locked(cli: Cli, settings: Path) -> None:
    args = ["funnel", "--strategy", "noam_breakout_long", "--from", "2024-12-02"]
    refused = cli([*args, "--to", "2025-01-31"])
    assert refused.exit_code == 1
    assert "verrouillée" in refused.output
    assert not (settings / "runs").exists()


def test_pass_a_writes_its_outputs(cli: Cli, settings: Path) -> None:
    result = cli(
        ["funnel", "--strategy", "noam_breakout_long", "--from", "2024-09-03", "--to", "2024-12-31"]
    )
    assert result.exit_code == 0, result.output
    assert "Passe A terminée" in result.output
    runs = list((settings / "runs" / "funnel" / "noam_breakout_long").glob("2024-09-03_*"))
    assert len(runs) == 1
    out = runs[0]
    log = pl.read_parquet(out / "funnel_log.parquet")
    sessions = pl.read_parquet(out / "sessions.parquet")
    assert sessions.get_column("session").min().isoformat() == "2024-09-03"  # pyright: ignore[reportOptionalMemberAccess, reportAttributeAccessIssue]
    assert {"failed", "unknown", "n_failed", "level_pivot", "actionable"} <= set(log.columns)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["periods_touched"] == ["test"]
    assert manifest["validation_unlocked"] is False
    assert manifest["strategy"]["id"] == "noam_breakout_long"
    assert "# Critères ratés (D65)" in (out / "stats.md").read_text(encoding="utf-8")


def test_an_unlocked_run_is_journaled(cli: Cli, settings: Path) -> None:
    result = cli(
        [
            "funnel",
            "--strategy",
            "noam_breakout_long",
            "--from",
            "2024-12-02",
            "--to",
            "2025-01-31",
            "--unlock-validation",
        ]
    )
    assert result.exit_code == 0, result.output
    assert "DÉVERROUILLAGE" in result.output
    lines = (settings / "logs" / "validation_unlocks.jsonl").read_text(encoding="utf-8")
    entry = json.loads(lines.splitlines()[-1])
    assert entry["strategy"] == "noam_breakout_long"
    assert entry["to"] == "2025-01-31"
