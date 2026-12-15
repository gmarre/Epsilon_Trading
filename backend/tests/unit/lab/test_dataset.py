"""`noam lab dataset` on a synthetic DATA_ROOT: content, causality, period lock (D83)."""

from __future__ import annotations

import json
import shutil
from dataclasses import replace
from datetime import date
from pathlib import Path

import polars as pl
import pytest
from polars.testing import assert_frame_equal

from fixtures.cli_runner import Cli
from fixtures.lab_factory import END, NAME, PIVOTS, START, build
from noam.core.calendar import xnys
from noam.engine.funnel import compile_plan
from noam.engine.signals import compile_entry
from noam.lab.dataset import Dataset, dataset_columns
from noam.lab.trades import LabError
from noam.settings import REPO_ROOT
from noam.strategy.validate import load_strategy

CUT = date(2024, 11, 14)


def test_one_row_per_candidate_and_session(built: Dataset) -> None:
    rows = built.rows
    assert rows.height > 50
    assert rows.select("session", "instrument_id").is_unique().all()
    assert rows.get_column("session").min() == START
    calendar = xnys()
    for d, d1 in rows.select("session", "d1").unique().iter_rows():
        assert calendar.previous_session(d) == d1
    # no scan is required: the stocks of the branch `tous` alone have no scan
    assert rows.columns == [c.name for c in dataset_columns(PIVOTS)]


def test_every_pivot_has_signals_and_trades(built: Dataset) -> None:
    rows = built.rows
    for p in ("pivot3", "pivot5"):
        seen = rows.filter(pl.col(f"{p}_signals") > 0)
        assert seen.height > 0
        assert seen.get_column(f"{p}_sig_minute").min() >= 5  # pyright: ignore[reportOperatorIssue]
        assert (seen.get_column(f"{p}_sig_threshold") >= seen.get_column(p) + 0.01 - 1e-9).all()
        # a filled first signal has a trade, whatever its filters; the others have none
        filled = pl.col(f"{p}_sig_outcome") == "filled"
        for field in ("r_net", "mfe_r", "mae_r", "exit_type", "days", "sa", "note"):
            known = pl.col(f"{p}_sig_{field}").is_not_null()
            assert seen.select((known == filled).all()).item(), field
        entered = rows.filter(pl.col(f"{p}_ent_exit_type").is_not_null())
        assert entered.height > 0
        assert (entered.get_column(f"{p}_ent_ent002") == "TRUE").all()
        assert (entered.get_column(f"{p}_ent_ent003") == "TRUE").all()
    last = rows.get_column("pivot3_sig_exit_session").max()
    assert last is not None and last <= END  # pyright: ignore[reportOperatorIssue]


def test_the_outputs_are_written_without_any_result_in_the_report(built: Dataset) -> None:
    names = {p.name for p in built.out.glob(f"{NAME}*")}
    assert names == {
        f"{NAME}.parquet",
        f"{NAME}_colonnes.md",
        f"{NAME}_colonnes.json",
        f"{NAME}_rapport.md",
        f"{NAME}_manifest.json",
    }
    assert (built.out / f"_{NAME}_strategie" / "strategy.yaml").is_file()
    columns = json.loads((built.out / f"{NAME}_colonnes.json").read_text(encoding="utf-8"))
    assert [c["name"] for c in columns] == built.rows.columns
    known = {c["name"]: c["known_at"] for c in columns}
    assert known["chan5_slope_adr"] == known["pivot3"] == known["sa_d1"] == "D-1"
    assert known["pivot3_sig_minute"] == "entry"
    assert known["pivot3_sig_r_net"] == known["pivot3_signals"] == "after"
    text = (built.out / f"{NAME}_rapport.md").read_text(encoding="utf-8")
    assert "r_net" not in text and "mfe_r" not in text and "Par niveau de SA" in text


def d1_columns() -> list[str]:
    return [c.name for c in dataset_columns(PIVOTS) if c.known_at == "D-1"]


def test_truncating_the_data_changes_no_measure(
    built: Dataset, data_root: Path, folder: Path, tmp_path: Path
) -> None:
    """Causality on the whole chain: the data after CUT is replaced by noise (daily rows,
    proxies, VIX); every column known at D-1 is unchanged for D - 1 <= CUT."""
    shutil.copytree(data_root / "base", tmp_path / "base")
    shutil.copytree(data_root / "events", tmp_path / "events")
    prices = ["open", "high", "low", "close"]
    later = pl.col("session") > CUT
    files = [*(tmp_path / "base" / "daily_adj").glob("*/part.parquet")]
    files += [tmp_path / "base" / "market" / f for f in ("proxies.parquet", "vix.parquet")]
    for file in files:
        frame = pl.read_parquet(file)
        touched = [c for c in (*prices, "volume", "volume_rth") if c in frame.columns]
        noise = 1.0 + 0.4 * (pl.col("session").dt.day() % 3 - 1)
        frame.with_columns(
            [pl.when(later).then(pl.col(c) * noise).otherwise(pl.col(c)).alias(c) for c in touched]
        ).write_parquet(file)
    other = build(tmp_path, load_strategy(folder))
    columns = d1_columns()
    before, after = (x.rows.filter(pl.col("d1") <= CUT).select(columns) for x in (built, other))
    assert before.height > 0
    assert_frame_equal(before, after)
    # the noise is seen afterwards: the test would catch a leak
    assert not built.rows.select(columns).equals(other.rows.select(columns))


def test_the_end_of_the_period_changes_no_measure(
    built: Dataset, data_root: Path, folder: Path
) -> None:
    short = build(data_root, load_strategy(folder), end=CUT, name="short")
    columns = d1_columns()
    assert_frame_equal(
        short.rows.select(columns),
        built.rows.filter(pl.col("session") <= CUT).select(columns),
    )


def test_two_builds_give_the_same_file(built: Dataset, data_root: Path, folder: Path) -> None:
    again = build(data_root, load_strategy(folder), name="again")
    a, b = built.out / f"{NAME}.parquet", again.out / "again.parquet"
    assert a.read_bytes() == b.read_bytes()


def test_the_dataset_stays_in_the_train_period(data_root: Path, folder: Path) -> None:
    loaded = load_strategy(folder)
    with pytest.raises(LabError, match="entraînement seulement"):
        build(data_root, loaded, end=date(2025, 1, 31))


def test_another_entry_is_refused(data_root: Path, folder: Path) -> None:
    loaded = load_strategy(folder)
    assert loaded.strategy is not None
    entry = loaded.strategy.entry.model_copy(update={"filters": []})
    changed = loaded.strategy.model_copy(update={"entry": entry})
    with pytest.raises(LabError, match="ENT-002"):
        build(data_root, replace(loaded, strategy=changed))


def test_the_command_refuses_the_test_period(cli: Cli, settings: Path, folder: Path) -> None:
    args = ["lab", "dataset", "--strategy", str(folder), "--from", "2024-12-02"]
    refused = cli([*args, "--to", "2025-01-31"])
    assert refused.exit_code == 1
    assert "entraînement seulement" in refused.output


def test_the_command_writes_the_dataset(cli: Cli, settings: Path, folder: Path) -> None:
    args = ["lab", "dataset", "--strategy", str(folder), "--name", "cli"]
    done = cli([*args, "--from", START.isoformat(), "--to", END.isoformat()])
    assert done.exit_code == 0, done.output
    assert (settings / "dataset" / "cli.parquet").is_file()


def test_the_real_file_is_valid_and_feeds_the_dataset() -> None:
    loaded = load_strategy(REPO_ROOT / "strategies" / "breakout_lab")
    assert loaded.ok and loaded.strategy is not None, loaded.issues
    meta = loaded.strategy.meta
    assert (meta.family, loaded.strategy.research.max_trials) == ("breakout_lab", 10)
    plan = compile_plan(loaded.strategy)
    assert list(compile_entry(loaded.strategy, plan).levels) == PIVOTS
