"""`noam lab dataset` on a synthetic DATA_ROOT: content, causality, period lock (D83)."""

from __future__ import annotations

import json
import math
import shutil
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
import yaml
from polars.testing import assert_frame_equal

from fixtures.cli_runner import Cli
from fixtures.features_factory import bars, write_market
from noam.core.calendar import xnys
from noam.data.base.minute import minute_partition
from noam.data.base.schemas import EARNINGS_SCHEMA
from noam.data.events.earnings import earnings_path
from noam.data.events.macro import macro_calendar_path, repo_macro_calendar
from noam.engine.funnel import compile_plan
from noam.engine.signals import compile_entry
from noam.lab.dataset import Dataset, build_dataset, dataset_columns
from noam.lab.trades import LabError
from noam.research.periods import check_run_period
from noam.settings import REPO_ROOT, Settings, get_settings
from noam.strategy.validate import Loaded, load_strategy

COUNT = 300  # sessions from 2024-01-02 to early 2025
START, END = date(2024, 11, 1), date(2024, 11, 29)
CUT = date(2024, 11, 14)
PIVOTS = ["pivot3", "pivot5", "pivot_base"]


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
    rows = [
        {
            "instrument_id": iid,
            "cik": "0000000001",
            "session": date(2024, 11, 20),
            "reaction_session": date(2024, 11, 21),
            "timing": "after_close",
            "accepted_at": datetime(2024, 11, 20, 21, 30, tzinfo=UTC),
            "filing_date": date(2024, 11, 20),
            "form": "8-K",
            "accession": f"0000000001-24-{i:06d}",
            "source": "8k_202",
            "proxy": False,
        }
        for i, iid in enumerate(instruments)
    ]
    path = earnings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pl.DataFrame(rows).to_arrow().cast(EARNINGS_SCHEMA)
    pl.from_arrow(table).write_parquet(path)  # pyright: ignore[reportAttributeAccessIssue]
    shutil.copyfile(repo_macro_calendar(), macro_calendar_path(root))


def write_minutes(root: Path, daily: pl.DataFrame) -> None:
    """Each session rises by 8 % of its close, one bar a minute, from 98 % of it, or from 100 %
    on even days: the low of the day is then close enough to the pivots for ENT-003."""
    calendar = xnys()
    rows = daily.filter(pl.col("session").is_between(START, END))
    for part in rows.partition_by("session"):
        day = part.item(0, "session")
        opening, n = calendar.session_open(day), calendar.session_minutes(day)
        start = 0.98 if day.day % 2 else 1.0
        frames: list[pl.DataFrame] = []
        for ticker, close in part.select("instrument_id", "close").iter_rows():
            path = [close * (start + 0.08 * m / n) for m in range(n)]
            frames.append(
                pl.DataFrame(
                    {
                        "ticker": [ticker] * n,
                        "ts": [opening + timedelta(minutes=m) for m in range(n)],
                        "open": path,
                        "high": [p * 1.001 for p in path],
                        "low": [p * 0.999 for p in path],
                        "close": path,
                        "volume": [60_000.0] * n,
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


@pytest.fixture(scope="module")
def data_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("noam_data")
    rows = daily_market(root)
    write_minutes(root, rows)
    write_events(root, rows.get_column("instrument_id").unique().sort().to_list())
    return root


@pytest.fixture(scope="module")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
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
    out = tmp_path_factory.mktemp("strategies") / "breakout_lab"
    out.mkdir()
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    (out / "strategy.yaml").write_text(text, encoding="utf-8")
    return out


def build(root: Path, loaded: Loaded, end: date = END, name: str = "lab") -> Dataset:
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


@pytest.fixture(scope="module")
def built(data_root: Path, folder: Path) -> Dataset:
    return build(data_root, load_strategy(folder))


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
    names = {p.name for p in built.out.glob("lab*")}
    assert names == {
        "lab.parquet",
        "lab_colonnes.md",
        "lab_colonnes.json",
        "lab_rapport.md",
        "lab_manifest.json",
    }
    columns = json.loads((built.out / "lab_colonnes.json").read_text(encoding="utf-8"))
    assert [c["name"] for c in columns] == built.rows.columns
    known = {c["name"]: c["known_at"] for c in columns}
    assert known["chan5_slope_adr"] == known["pivot3"] == known["sa_d1"] == "D-1"
    assert known["pivot3_sig_minute"] == "entry"
    assert known["pivot3_sig_r_net"] == known["pivot3_signals"] == "after"
    text = (built.out / "lab_rapport.md").read_text(encoding="utf-8")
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
    a, b = built.out / "lab.parquet", again.out / "again.parquet"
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


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, data_root: Path) -> Iterator[Path]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATA_ROOT", str(data_root))
    get_settings.cache_clear()
    yield data_root
    get_settings.cache_clear()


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
