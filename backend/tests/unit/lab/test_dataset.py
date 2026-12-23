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
from fixtures.lab_factory import END, LEVELS, NAME, PIVOTS, START, build, slot_bar_volume
from noam.core.calendar import xnys
from noam.data.events.earnings import earnings_path
from noam.engine.funnel import compile_plan
from noam.engine.signals import compile_entry
from noam.features import library as lib
from noam.lab.columns import BEFORE_ENTRY, fields_of
from noam.lab.criteria import context_columns
from noam.lab.dataset import Dataset, dataset_columns
from noam.lab.lines import lines_at_d1
from noam.lab.opening_market import OPENING_MARKET_COLUMNS
from noam.lab.trades import LabError
from noam.settings import REPO_ROOT
from noam.strategy.validate import load_strategy

CUT = date(2024, 11, 14)


def all_columns() -> list[str]:
    """Every column of the dataset of the lab strategy (its context columns included)."""
    loaded = load_strategy(REPO_ROOT / "strategies" / "breakout_lab")
    assert loaded.strategy is not None
    return [c.name for c in dataset_columns(PIVOTS, context_columns(loaded.strategy))]


def known_columns(*moments: str) -> list[str]:
    loaded = load_strategy(REPO_ROOT / "strategies" / "breakout_lab")
    assert loaded.strategy is not None
    columns = dataset_columns(PIVOTS, context_columns(loaded.strategy))
    return [c.name for c in columns if c.known_at in moments]


def test_one_row_per_candidate_and_session(built: Dataset) -> None:
    rows = built.rows
    assert rows.height > 50
    assert rows.select("session", "instrument_id").is_unique().all()
    assert rows.get_column("session").min() == START
    calendar = xnys()
    for d, d1 in rows.select("session", "d1").unique().iter_rows():
        assert calendar.previous_session(d) == d1
    # no scan is required: the stocks of the branch `tous` alone have no scan
    assert rows.columns == all_columns()


def test_every_pivot_has_signals_and_trades(built: Dataset) -> None:
    rows = built.rows
    for p in ("pivot3", "pivot5", "pivot_body3", "pivot_body5", "pivot_line5"):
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
        _check_market(seen, p)
    last = rows.get_column("pivot3_sig_exit_session").max()
    assert last is not None and last <= END  # pyright: ignore[reportOperatorIssue]


def _check_market(seen: pl.DataFrame, p: str) -> None:
    """The signal of `sig` at the market: the same trade when the limit order is filled."""
    limit = seen.filter(pl.col(f"{p}_sig_outcome") == "filled")
    for field in fields_of("mkt"):
        assert limit[f"{p}_mkt_{field.name}"].equals(
            limit[f"{p}_sig_{field.name}"], check_names=False
        ), field.name
    bought = pl.col(f"{p}_mkt_outcome") == "filled"
    for field in ("r_net", "fill", "exit_type", "days", "sa", "note"):
        known = pl.col(f"{p}_mkt_{field}").is_not_null()
        assert seen.select((known == bought).all()).item(), field
    left = seen.filter(bought & (pl.col(f"{p}_sig_outcome") != "filled"))
    assert left.height > 0  # the orders the limit leaves out are all above the threshold
    assert (left[f"{p}_mkt_fill"] > left[f"{p}_sig_threshold"]).all()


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
    assert known["or_range_atr"] == known["or_vol_to_avg20"] == "09:35"
    assert known["earn_last_sessions"] == known["mkt_cap"] == "D-1"
    assert known["earn_next_sessions"] == known["earn_next_type"] == "after"
    assert known["pivot3_mkt_r_net"] == "after"
    assert "pivot3_mkt_threshold" not in known
    assert known["pivot3_sig_r_net"] == known["pivot3_signals"] == "after"
    text = (built.out / f"{NAME}_rapport.md").read_text(encoding="utf-8")
    assert "r_net" not in text and "mfe_r" not in text and "Par niveau de SA" in text


def test_the_opening_range_and_the_announcements(built: Dataset, data_root: Path) -> None:
    """Values of the new columns against the files of the synthetic market."""
    rows, calendar = built.rows, xnys()
    daily = pl.read_parquet(data_root / "base" / "daily_adj" / "year=2024" / "part.parquet")
    for r in rows.gather_every(7).iter_rows(named=True):
        before = calendar.sessions_in_range(calendar.session_offset(r["session"], -20), r["d1"])
        assert len(before) == 20
        mean = sum(slot_bar_volume(d) for d in before) / 20
        assert r["or_vol_to_avg20"] == pytest.approx(slot_bar_volume(r["session"]) / mean)
        mine = daily.filter(pl.col("instrument_id") == r["instrument_id"]).sort("session")
        atr = mine.filter(pl.col("session") <= r["d1"]).select(lib.atr(14)).item(-1, 0)
        close = mine.filter(pl.col("session") == r["session"]).item(0, "close")
        start = 0.98 if r["session"].day % 2 else 1.0
        n = calendar.session_minutes(r["session"])
        width = close * ((start + 0.32 / n) * 1.001 - start * 0.999)
        assert r["or_range_atr"] == pytest.approx(width / atr)
        assert r["close_d1"] == pytest.approx(
            mine.filter(pl.col("session") == r["d1"]).item(0, "close")
        )
        # reactions: 2024-08-22 and 2024-11-21
        last = date(2024, 8, 22) if r["d1"] < date(2024, 11, 21) else date(2024, 11, 21)
        assert r["earn_last_sessions"] == len(calendar.sessions_in_range(last, r["d1"])) - 1
        coming = r["session"] <= date(2024, 11, 21)
        assert r["earn_next_sessions"] == (
            len(calendar.sessions_in_range(r["session"], date(2024, 11, 21))) if coming else None
        )
        assert (r["earn_last_type"], r["earn_next_type"]) == (
            "8k_202",
            "8k_202" if coming else None,
        )


def test_the_pivots_on_the_bodies(built: Dataset, data_root: Path) -> None:
    """D84: highest body, max(Open, Close), and the resistance line extended to D."""
    daily = pl.read_parquet(data_root / "base" / "daily_adj" / "year=2024" / "part.parquet")
    rows = built.rows
    for r in rows.gather_every(7).iter_rows(named=True):
        mine = daily.filter(
            (pl.col("instrument_id") == r["instrument_id"]) & (pl.col("session") <= r["d1"])
        ).sort("session")
        bodies = mine.select(pl.max_horizontal("open", "close")).to_series()
        assert r["pivot_body3"] == pytest.approx(bodies.tail(3).max())
        assert r["pivot_body5"] == pytest.approx(bodies.tail(5).max())
        assert r["pivot_body5"] <= r["pivot5"] + 1e-9
        lines = {x["key"]: x for x in lines_at_d1(mine, 1.0)}
        for n in (5, 10):
            line = lines.get(f"pivot_line{n}")
            assert r[f"pivot_line{n}"] == (None if line is None else pytest.approx(line["value"]))
            assert r[f"line{n}_touches"] == (None if line is None else line["touches"])
            if line is not None:
                assert line["end"]["date"] == r["d1"]
                assert r[f"line{n}_slope_adr"] == pytest.approx(line["slope_adr"])
    assert rows.get_column("pivot_line5").count() > 0


def d1_columns() -> list[str]:
    return known_columns("D-1")


def test_what_is_known_at_0935_ignores_the_rest_of_the_session(
    built: Dataset, data_root: Path, folder: Path, tmp_path: Path
) -> None:
    """Causality inside the session: every minute bar from 09:35 on is changed; the columns
    known at 09:35 or before stay the same."""
    shutil.copytree(data_root / "base", tmp_path / "base")
    shutil.copytree(data_root / "events", tmp_path / "events")
    for file in (tmp_path / "base" / "minute").glob("*/*.parquet"):
        frame = pl.read_parquet(file)
        rank = pl.col("ts").rank("ordinal").over("ticker")
        frame.with_columns(
            [
                pl.when(rank > 5).then(pl.col(c) * k).otherwise(pl.col(c)).alias(c)
                for c, k in (("high", 1.02), ("close", 1.01), ("volume", 3.0))
            ]
        ).write_parquet(file)
    other = build(tmp_path, load_strategy(folder))
    columns = known_columns(*BEFORE_ENTRY)
    assert {"or_range_atr", "or_vol_to_avg20", "sa_0930", "sa_0935"} <= set(columns)
    assert_frame_equal(built.rows.select(columns), other.rows.select(columns))
    assert not built.rows.equals(other.rows)


def test_truncating_the_data_changes_no_measure(
    built: Dataset, data_root: Path, folder: Path, tmp_path: Path
) -> None:
    """Causality on the whole chain: the data after CUT is replaced by noise (daily rows,
    proxies, VIX, minute bars) and the announcements filed after it are removed; every column
    known at D-1 is unchanged for D - 1 <= CUT, and those of 09:35 for D <= CUT."""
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
    for file in (tmp_path / "base" / "minute").glob("*/*.parquet"):
        if file.parent.name > f"date={CUT}":
            pl.read_parquet(file).with_columns(pl.col("volume") * 2).write_parquet(file)
    events = earnings_path(tmp_path)
    pl.read_parquet(events).filter(pl.col("filing_date") <= CUT).write_parquet(events)
    other = build(tmp_path, load_strategy(folder))
    opening = ["or_range_atr", "or_vol_to_avg20", *(c.name for c in OPENING_MARKET_COLUMNS)]
    early = [x.rows.filter(pl.col("session") <= CUT).select(opening) for x in (built, other)]
    assert_frame_equal(*early)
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


def test_a_dataset_of_another_version_is_kept(
    data_root: Path, folder: Path, built: Dataset
) -> None:
    old = built.out / "old_manifest.json"
    old.write_text('{"version": "1"}', encoding="utf-8")
    with pytest.raises(LabError, match="version 1"):
        build(data_root, load_strategy(folder), name="old")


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
    assert list(compile_entry(loaded.strategy, plan).levels) == LEVELS
