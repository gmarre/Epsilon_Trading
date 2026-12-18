"""`noam signals` on a synthetic DATA_ROOT: outputs, manifest and the validation lock (D62)."""

from __future__ import annotations

import json
import math
import shutil
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest
import yaml

from fixtures.cli_runner import Cli
from fixtures.features_factory import bars, write_market
from noam.core.calendar import xnys
from noam.core.paths import data_path
from noam.data.base.minute import minute_partition
from noam.data.base.schemas import EARNINGS_SCHEMA
from noam.data.events.earnings import earnings_path
from noam.data.events.macro import macro_calendar_path, repo_macro_calendar
from noam.engine.paths import SELL_KINDS
from noam.settings import REPO_ROOT, Settings, get_settings

COUNT = 300  # sessions from 2024-01-02 to early 2025
START, END = "2024-11-01", "2024-11-29"
ANNOUNCED = date(2024, 11, 20)  # every instrument, after the close: HR-05 review that day


def _write_earnings(root: Path, instruments: list[str]) -> None:
    accepted = datetime(2024, 11, 20, 21, 30, tzinfo=UTC)
    rows = [
        {
            "instrument_id": iid,
            "cik": "0000000001",
            "session": ANNOUNCED,
            "reaction_session": date(2024, 11, 21),
            "timing": "after_close",
            "accepted_at": accepted,
            "filing_date": ANNOUNCED,
            "form": "8-K",
            "accession": f"0000000001-24-{i:06d}",
            "source": "8k_202",
            "proxy": False,
        }
        for i, iid in enumerate(instruments)
    ]
    table = pl.DataFrame(rows).to_arrow().cast(EARNINGS_SCHEMA)
    path = earnings_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    pl.from_arrow(table).write_parquet(path)  # pyright: ignore[reportAttributeAccessIssue]


def _write_minutes(root: Path, daily: pl.DataFrame) -> None:
    """Each session rises from 98 % to 103 % of its close, one bar a minute."""
    calendar = xnys()
    rows = daily.filter(pl.col("session").is_between(pl.date(2024, 11, 1), pl.date(2024, 11, 29)))
    for (day,), part in rows.partition_by("session", as_dict=True).items():
        opening = calendar.session_open(day)  # pyright: ignore[reportArgumentType]
        n = calendar.session_minutes(day)  # pyright: ignore[reportArgumentType]
        frames = []
        for ticker, close in part.select("ticker", "close").iter_rows():
            path = [close * (0.98 + 0.05 * m / n) for m in range(n)]
            frames.append(
                pl.DataFrame(
                    {
                        "ticker": [ticker] * n,
                        "ts": [opening + timedelta(minutes=m) for m in range(n)],
                        "open": path,
                        "high": [p * 1.001 for p in path],
                        "low": [p * 0.999 for p in path],
                        "close": path,
                        "volume": [5_000.0] * n,
                        "transactions": [10] * n,
                        "is_close_bar": [False] * n,
                    }
                )
            )
        out = minute_partition(root, day)  # pyright: ignore[reportArgumentType]
        out.parent.mkdir(parents=True, exist_ok=True)
        pl.concat(frames).with_columns(
            pl.col("ticker").cast(pl.Categorical), pl.col("ts").dt.cast_time_unit("ns")
        ).sort("ticker", "ts").write_parquet(out)


@pytest.fixture(scope="module")
def data_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("noam_data")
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
    _write_minutes(root, rows.with_columns(pl.col("instrument_id").alias("ticker")))
    _write_earnings(root, rows.get_column("instrument_id").unique().sort().to_list())
    shutil.copyfile(repo_macro_calendar(), macro_calendar_path(root))  # HR-03 (pass C)
    return root


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, data_root: Path) -> Iterator[Path]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATA_ROOT", str(data_root))
    get_settings.cache_clear()
    yield data_root
    get_settings.cache_clear()


def test_the_validation_period_is_locked(cli: Cli, settings: Path) -> None:
    args = ["signals", "--strategy", "noam_breakout_long", "--from", "2024-12-02"]
    refused = cli([*args, "--to", "2025-01-31"])
    assert refused.exit_code == 1
    assert "verrouillée" in refused.output
    assert not (settings / "runs" / "signals").exists()


def test_pass_b_writes_its_outputs(cli: Cli, settings: Path) -> None:
    args = ["signals", "--strategy", "noam_breakout_long", "--from", START, "--to", END]
    result = cli([*args, "--ghosts"])
    assert result.exit_code == 0, result.output
    assert "Passe B terminée" in result.output
    runs = list((settings / "runs" / "signals" / "noam_breakout_long").glob(f"{START}_*"))
    assert len(runs) == 1
    out = runs[0]
    signals = pl.read_parquet(out / "signals.parquet")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "signals" and manifest["ghosts"] is True
    assert manifest["periods_touched"] == ["test"]
    assert manifest["rows"]["signals"] == signals.height
    assert set(manifest["timing_s"]) == {"pass_a", "context", "minute_read", "signals", "paths"}
    assert manifest["earnings_reviews"] > 0
    assert (out / "paths.parquet").is_file() and (out / "trade_paths.parquet").is_file()
    assert manifest["funnel_run"].startswith("runs/funnel/")  # relative to DATA_ROOT (DEP-01)
    assert (data_path(settings, manifest["funnel_run"]) / "funnel_log.parquet").is_file()
    assert "# Passe B (1)" in (out / "stats.md").read_text(encoding="utf-8")
    if signals.height:
        assert {"kind", "outcome", "f:ENT-004", "f:ENT-002", "f:ENT-003"} <= set(signals.columns)
        assert signals.get_column("minute").min() >= 5  # pyright: ignore[reportOperatorIssue]


@pytest.fixture(scope="module")
def loose(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Noam's file with a funnel that lets every stock through, a 5-session pivot and no
    entry filter, so that the synthetic market gives filled signals (same triggers, stop and
    management)."""
    source = REPO_ROOT / "strategies" / "noam_breakout_long" / "strategy.yaml"
    doc = yaml.safe_load(source.read_text(encoding="utf-8"))
    doc["universe"]["dollar_volume_min"] = 0
    for stage in doc["funnel"]["stages"]:
        if stage["kind"] == "union":
            for branch in stage["branches"]:
                branch["when"] = "C > 0"
            stage["retention"]["keep_while"] = "C > 0"
        elif stage["kind"] == "filter":
            # one stage refuses some stocks: the watchlist of the scans is wider than the
            # ACTIONNABLE list (D81)
            when = "RSI14 >= 45" if stage["id"] == "momentum" else "C > 0"
            stage["all"] = [{"id": f"{stage['id']}.ok", "when": when}]
    doc["funnel"]["levels"]["pivot"] = "MAXH5"
    doc["entry"]["filters"] = []  # every signal accepted: fills for the paths (P1-10)
    folder = tmp_path_factory.mktemp("strategies") / "noam_breakout_long"
    folder.mkdir()
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    (folder / "strategy.yaml").write_text(text, encoding="utf-8")
    return folder


def test_pass_b_end_to_end_on_minute_bars(cli: Cli, settings: Path, loose: Path) -> None:
    args = ["signals", "--strategy", str(loose), "--from", START, "--to", END]
    result = cli(args)
    assert result.exit_code == 0, result.output
    runs = (settings / "runs" / "signals" / "noam_breakout_long").glob(f"{START}_*")
    manifests = {r: json.loads((r / "manifest.json").read_text(encoding="utf-8")) for r in runs}
    out, manifest = next(
        (r, m) for r, m in manifests.items() if Path(m["strategy"]["path"]).parent == loose
    )
    signals = pl.read_parquet(out / "signals.parquet")
    assert manifest["rows"]["candidates"] > 0
    assert signals.height > 0
    assert signals.get_column("kind").unique().to_list() == ["actionable"]
    assert signals.get_column("minute").min() >= 5  # pyright: ignore[reportOperatorIssue]
    assert (
        signals.get_column("ts").dt.hour() * 60 + signals.get_column("ts").dt.minute()
    ).max() < 21 * 60  # pyright: ignore[reportOperatorIssue]
    # the threshold is the pivot (MAXH5 of D-1) + 1 tick, or the opening-range high + 1 tick
    assert (signals.get_column("threshold") >= signals.get_column("pivot") + 0.01 - 1e-9).all()
    filled = signals.filter(pl.col("outcome") == "filled")
    assert (filled.get_column("fill_price") <= filled.get_column("limit") + 1e-9).all()
    # P1-10: two paths per filled signal (three stops, single stop), each closed by a sale
    paths = pl.read_parquet(out / "paths.parquet")
    events = pl.read_parquet(out / "trade_paths.parquet")
    assert filled.height > 0 and paths.height == 2 * filled.height
    assert set(paths.get_column("layout").unique()) == {"tranches", "single"}
    assert manifest["rows"]["paths"] == paths.height
    assert paths.get_column("exit_session").max() <= date.fromisoformat(END)  # pyright: ignore[reportOperatorIssue]
    last = events.group_by("path_id").agg(pl.col("kind").last(), pl.col("seq").max())
    assert set(last.get_column("kind").unique()) <= SELL_KINDS
    first = events.filter(pl.col("seq") == 0).get_column("kind").unique().to_list()
    assert first == ["entry"]
    # every path held at 15:45 on the day of the announcement was reviewed (HR-05)
    held = paths.filter(
        (pl.col("session") <= ANNOUNCED)
        & (pl.col("exit_session") >= ANNOUNCED)
        & ((pl.col("session") < ANNOUNCED) | (pl.col("exit_session") > ANNOUNCED))
    )
    assert (held.get_column("earnings_reviews") >= 1).all()
    text = (out / "stats.md").read_text(encoding="utf-8")
    assert "# Passe B (2) : chemins des trades" in text
    # P1-11: SA inputs at each decision minute, marks of the instruments held
    note = pl.read_parquet(out / "session_note.parquet")
    marks = pl.read_parquet(out / "marks.parquet")
    # decisions at the fill minute (signal minute + 1, ADR 0024)
    decisions = filled.select("session", pl.col("minute") + 1).unique()
    assert (
        note.select("session", "minute")
        .sort("session", "minute")
        .equals(decisions.sort("session", "minute").cast({"minute": pl.Int32}))
    )
    assert (note.get_column("wl_size") >= note.get_column("wl_priced")).all()
    # D81: the members are the candidates of the scans, not only the ACTIONNABLE ones
    log = pl.read_parquet(data_path(settings, manifest["funnel_run"]) / "funnel_log.parquet")
    scans = log.filter(
        pl.col("labels").list.eval(~pl.element().is_in(["gap", "live_rvol"])).list.any()
    )
    sizes = scans.group_by("session").agg(
        pl.len().alias("scans"), pl.col("actionable").sum().alias("act")
    )
    per = note.join(sizes, on="session", how="left")
    assert (per.get_column("wl_size") == per.get_column("scans")).all()
    assert (per.get_column("scans") > per.get_column("act")).any()
    assert marks.filter(pl.col("minute").is_null()).height > 0  # closes (daily equity)
    assert manifest["rows"]["marks"] == marks.height
    # replay: the same run gives the same signals
    again = cli(args)
    assert again.exit_code == 0, again.output
    assert pl.read_parquet(out / "signals.parquet").equals(signals)


def test_pass_c_on_the_paths_of_pass_b(cli: Cli, settings: Path, loose: Path) -> None:
    signals = cli(["signals", "--strategy", str(loose), "--from", START, "--to", END])
    assert signals.exit_code == 0, signals.output
    args = ["portfolio", "--strategy", str(loose), "--from", START, "--to", END]
    result = cli([*args, "--capital", "10000", "--capital", "50000"])
    assert result.exit_code == 0, result.output
    root = settings / "runs" / "portfolio" / "noam_breakout_long"
    outs = {
        float(
            json.loads((r / "manifest.json").read_text(encoding="utf-8"))["initial_capital_usd"]
        ): r
        for r in root.glob(f"{START}_*")
    }
    assert set(outs) == {10_000.0, 50_000.0}
    out = outs[10_000.0]
    trades = pl.read_parquet(out / "trades.parquet")
    decisions = pl.read_parquet(out / "decisions.parquet")
    equity = pl.read_parquet(out / "equity.parquet")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["kind"] == "portfolio" and manifest["macro_calendar"] is True
    assert decisions.height == manifest["rows"]["candidates"] > 0
    assert trades.height == decisions.filter(pl.col("motive").is_null()).height > 0
    sessions = xnys().sessions_in_range(date.fromisoformat(START), date.fromisoformat(END))
    assert equity.get_column("session").to_list() == sessions
    assert equity.get_column("open_trades").to_list()[-1] == 0
    # every trade sold what it bought, in whole shares, within the hard rules
    fills = pl.read_parquet(out / "fills.parquet")
    per = fills.filter(pl.col("kind") != "entry").group_by("trade_id").agg(pl.col("qty").sum())
    bought = trades.select("trade_id", "qty").join(per, on="trade_id", suffix="_sold")
    assert (bought.get_column("qty") == bought.get_column("qty_sold")).all()
    assert (equity.get_column("risky_trades") <= 2).all()
    per_day = trades.group_by("session").agg(pl.len())
    assert (per_day.get_column("len") <= 3).all()
    text = (out / "stats.md").read_text(encoding="utf-8")
    assert "## Trades par mois" in text and "## Refus par motif" in text
    assert "net" not in text and "R_mon" not in text
    # D77: constant risk is the reference, the defensive profile is reported next to it
    assert manifest["profiles"] == {"reference": "constant_risk", "companion": "defensive"}
    assert (equity.get_column("level") == "START").all()
    defensive = pl.read_parquet(out / "defensive" / "trades.parquet")
    assert manifest["companion_rows"]["trades"] == defensive.height
    assert (out / "defensive" / "equity.parquet").is_file()
    assert (out / "defensive" / "shadows.parquet").is_file()
    assert "# Comparaison des profils (D77, EXE-008)" in text
    assert "risque constant : profil de référence" in text
    assert "## Paliers défensifs (MM-004)" in text
    # replay: the same pass C gives the same files
    again = cli([*args, "--capital", "10000"])
    assert again.exit_code == 0, again.output
    assert pl.read_parquet(out / "trades.parquet").equals(trades)
    assert pl.read_parquet(out / "decisions.parquet").equals(decisions)


def test_pass_c_needs_the_run_of_pass_b(cli: Cli, settings: Path) -> None:
    args = ["portfolio", "--strategy", "noam_breakout_long", "--from", "2024-11-04"]
    result = cli([*args, "--to", "2024-11-08"])
    assert result.exit_code == 1
    assert "noam signals" in result.output


def test_the_reference_mode_matches_passes_b_and_c(cli: Cli, settings: Path, loose: Path) -> None:
    """P1-12: minute by minute, the same trades and the same equity as passes B + C."""
    args = ["reference", "--strategy", str(loose), "--from", START, "--to", "2024-11-08"]
    result = cli([*args, "--tickers", "3", "--capital", "50000"])
    assert result.exit_code == 0, result.output
    root = settings / "runs" / "reference" / "noam_breakout_long"
    (out,) = root.glob(f"{START}_2024-11-08_*_3t_50000usd")
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["equivalent"] is True and len(manifest["instruments"]) == 3
    by_profile = {r["profile"]: r for r in manifest["profiles"]}
    assert set(by_profile) == {"constant_risk", "defensive"}
    assert by_profile["constant_risk"]["trades_ref"] > 0
    for name in by_profile:
        bc = pl.read_parquet(out / "bc" / name / "trades.parquet")
        ref = pl.read_parquet(out / "reference" / name / "trades.parquet")
        assert bc.equals(ref)
        assert pl.read_parquet(out / "bc" / name / "equity.parquet").equals(
            pl.read_parquet(out / "reference" / name / "equity.parquet")
        )
    text = (out / "equivalence.md").read_text(encoding="utf-8")
    assert "ÉQUIVALENTS" in text and "net" not in text


def test_backtest_registers_a_complete_run(cli: Cli, settings: Path, loose: Path) -> None:
    """P1-13: one command, a registered run, its files in the API contract, a replay with
    the same files, a trial counted on the test period, the version and validation checks."""
    from noam.api.schemas import EquityPoint, RegimeStats, RunMetrics, Trade, YearStats

    args = ["backtest", "--strategy", str(loose), "--from", START, "--to", END]
    first = cli([*args, "--capital", "50000"])
    assert first.exit_code == 0, first.output
    assert "Essai : oui" in first.output  # November 2024 is in the test period (D62)
    runs = sorted((settings / "runs").glob("[0-9]*"), key=lambda p: int(p.name))
    out = runs[-1]
    metrics = json.loads((out / "metrics.json").read_text(encoding="utf-8"))
    m = RunMetrics.model_validate(metrics["metrics"])
    assert m.trades > 0
    for y in metrics["by_year"]:
        YearStats.model_validate(y)
    for r in metrics["by_regime"]:
        RegimeStats.model_validate(r)
    items = json.loads((out / "trades.json").read_text(encoding="utf-8"))["items"]
    assert len(items) == m.trades and all(Trade.model_validate(t) for t in items)
    points = json.loads((out / "equity.json").read_text(encoding="utf-8"))["points"]
    assert [EquityPoint.model_validate(p).date.isoformat() for p in points][-1] == "2024-11-29"
    assert (out / "report.html").is_file() and (out / "metrics_defensive.json").is_file()
    assert pl.read_parquet(out / "defensive" / "trades.parquet").height >= 0
    assert (settings / "runs" / str(out.name) / "_strategy" / "strategy.yaml").is_file()
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "succeeded" and manifest["data_quality_version"]
    assert set(manifest["outputs"]) >= {"funnel", "signals", "portfolio", "metrics", "report"}
    # the console shows counts, never a result
    assert "expectancy" not in first.output and "CAGR" not in first.output

    # replay: same files, one more trial for the family
    second = cli([*args, "--capital", "50000"])
    assert second.exit_code == 0, second.output
    again = sorted((settings / "runs").glob("[0-9]*"), key=lambda p: int(p.name))[-1]
    assert again != out
    for name in ("metrics.json", "trades.json", "equity.json", "report.html", "trades.parquet"):
        assert (again / name).read_bytes() == (out / name).read_bytes(), name
    listing = cli(["runs", "list"])
    assert listing.exit_code == 0 and f"{again.name}  succeeded" in listing.output.replace(
        " " * 2, "  "
    )
    assert "famille noam_breakout_long : 2" in listing.output

    # a new content under the same meta.version is refused (STRATEGY_TEMPLATE §5.7)
    doc = yaml.safe_load((loose / "strategy.yaml").read_text(encoding="utf-8"))
    doc["research"]["max_trials"] = 19
    changed = loose.parent.parent / "changed" / "noam_breakout_long"
    changed.mkdir(parents=True, exist_ok=True)
    (changed / "strategy.yaml").write_text(
        yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    refused = cli(["backtest", "--strategy", str(changed), "--from", START, "--to", END])
    assert refused.exit_code == 1 and "meta.version" in refused.output
    # the validation period stays locked
    locked = cli(
        ["backtest", "--strategy", str(loose), "--from", "2025-01-02", "--to", "2025-01-31"]
    )
    assert locked.exit_code == 1 and "verrouillée" in locked.output


@pytest.fixture(scope="module")
def trained(loose: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The loose strategy with November 2024 in its training period, in a family of its own."""
    doc = yaml.safe_load((loose / "strategy.yaml").read_text(encoding="utf-8"))
    doc["meta"]["id"] = doc["meta"]["family"] = "noam_verdict"
    doc["research"]["periods"]["train"] = {"from": "2024-06-03", "to": "2024-11-29"}
    doc["research"]["periods"]["test"] = {"from": "2024-12-02", "to": "2024-12-31"}
    folder = tmp_path_factory.mktemp("trained") / "noam_verdict"
    folder.mkdir()
    text = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)
    (folder / "strategy.yaml").write_text(text, encoding="utf-8")
    return folder


def _last_run(root: Path) -> Path:
    return max((root / "runs").glob("[0-9]*"), key=lambda p: int(p.name))


def test_the_verdict_of_a_training_run(cli: Cli, settings: Path, trained: Path) -> None:
    """P1-17: ten criteria, cost stress, 200 random draws; replayed byte for byte."""
    from fastapi.testclient import TestClient

    from noam.api.app import ApiConfig, create_app
    from noam.api.schemas import RunVerdict

    args = ["backtest", "--strategy", str(trained), "--from", START, "--to", END]
    args += ["--capital", "50000", "--seed", "67"]
    first = cli(args)
    assert first.exit_code == 0, first.output
    assert "Essai : non" in first.output
    run = _last_run(settings)
    before = {p.name: p.read_bytes() for p in run.glob("*.parquet")}
    result = cli(["verdict", run.name])
    assert result.exit_code == 0, result.output
    assert "9 critères évalués sur 10" in result.output
    assert "Espérance" not in result.output  # the console gives no result
    verdict = RunVerdict.model_validate_json((run / "verdict.json").read_text(encoding="utf-8"))
    assert [c.id for c in verdict.criteria] == list(range(1, 11))
    assert verdict.criteria[9].status == "not_evaluated"
    assert verdict.profile == "constant_risk" and verdict.seed == 67
    assert verdict.companion is not None and verdict.companion.profile == "defensive"
    base = verdict.stress[0]
    assert [s.multiplier for s in verdict.stress] == [1.0, 2.0, 3.0]
    assert base.expectancy_r == pytest.approx(verdict.metrics.expectancy_r)
    assert base.same_trades.expectancy_r == pytest.approx(base.expectancy_r)
    same = [s.same_trades.expectancy_r or 0.0 for s in verdict.stress]
    assert same[0] > same[1] > same[2]  # the same trades, only dearer
    drawn = verdict.random_entry.random_open
    assert drawn.draws == 200 and len(drawn.expectancies_r) == 200
    assert verdict.random_entry.possible_entries > 0 and drawn.median_trades > 0
    cache = next((settings / "runs" / "random_entry" / "noam_verdict").iterdir())
    signals = pl.read_parquet(cache / "signals.parquet")
    assert set(signals.get_column("minute").to_list()) == {4}  # filled at 09:35
    page = (run / "verdict.html").read_text(encoding="utf-8")
    assert "Les dix critères de D64" in page and "nan" not in page.lower().replace("finance", "")
    # the files of the run are not touched
    assert before == {p.name: p.read_bytes() for p in run.glob("*.parquet")}

    # same run, same seed: same files, whatever the run id
    assert cli(args).exit_code == 0
    again = _last_run(settings)
    assert again != run and cli(["verdict", again.name]).exit_code == 0
    a = json.loads((run / "verdict.json").read_text(encoding="utf-8"))
    b = json.loads((again / "verdict.json").read_text(encoding="utf-8"))
    assert a.pop("run_id") != b.pop("run_id") and a == b
    for name in ("trades_x2.parquet", "random_entry.parquet", "random_trigger.parquet"):
        assert (run / "verdict" / name).read_bytes() == (again / "verdict" / name).read_bytes()

    # the page alone
    (run / "verdict.html").unlink()
    assert cli(["verdict", run.name, "--html-only"]).exit_code == 0
    assert (run / "verdict.html").read_text(encoding="utf-8") == page

    # the API
    config = ApiConfig(data_root=settings, db_url=f"sqlite:///{settings / 'db' / 'noam.sqlite'}")
    with TestClient(create_app(config)) as client:
        served = client.get(f"/runs/{run.name}/verdict")
        assert served.status_code == 200
        assert len(served.json()["criteria"]) == 10
        assert client.get("/runs/9999/verdict").status_code == 404


def test_the_verdict_refuses_any_run_outside_the_training_period(
    cli: Cli, settings: Path, trained: Path, loose: Path
) -> None:
    args = ["--from", START, "--to", END, "--capital", "50000"]
    done = cli(["backtest", "--strategy", str(loose), *args])  # November 2024: test period
    assert done.exit_code == 0, done.output
    refused = cli(["verdict", _last_run(settings).name])
    assert refused.exit_code == 1 and "entraînement seulement" in refused.output
    # nor a run at stressed costs
    dear = cli(["backtest", "--strategy", str(trained), *args, "--costs", "2"])
    assert dear.exit_code == 0, dear.output
    refused = cli(["verdict", _last_run(settings).name])
    assert refused.exit_code == 1 and "coûts normaux" in refused.output
    missing = cli(["verdict", "9999"])
    assert missing.exit_code == 1 and "introuvable" in missing.output
