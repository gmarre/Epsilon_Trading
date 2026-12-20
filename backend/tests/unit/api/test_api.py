"""API of P1-14 on fixture data (no DATA_ROOT): runs, jobs, WebSocket, strategies.

The worker runs in the test process with a fake runner (the engine is tested elsewhere);
the rules (D62 lock, trial counter, hard rules) are those of the registry and the
strategy loader, applied by the server.
"""

from __future__ import annotations

import dataclasses
import json
import shutil
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient

from noam.api.app import ApiConfig, create_app
from noam.api.strategy_files import next_minor, read_strategy
from noam.api.worker import Cancelled, Outcome, Progress, Worker
from noam.core.clock import FixedClock
from noam.research.registry import PreparedRun, RunRecord, default_db_url
from noam.settings import REPO_ROOT

NOAM = "noam_breakout_long"
VERSION = str(read_strategy(REPO_ROOT / "strategies", NOAM).meta["version"])  # reference file
NEXT = next_minor(VERSION)
CLOCK = FixedClock(datetime(2026, 12, 14, 10, 0, tzinfo=UTC))
ORIGIN = "http://localhost:53000"


@pytest.fixture
def config(tmp_path: Path) -> ApiConfig:
    strategies = tmp_path / "repo" / "strategies"
    shutil.copytree(REPO_ROOT / "strategies" / NOAM, strategies / NOAM)
    shutil.copytree(REPO_ROOT / "strategies" / "_template", strategies / "_template")
    data = tmp_path / "data"
    (data / "logs").mkdir(parents=True)
    return ApiConfig(
        data_root=data,
        db_url=default_db_url(data),
        strategies_root=strategies,
        clock=CLOCK,
        ws_poll_s=0.01,
    )


@pytest.fixture
def client(config: ApiConfig) -> Iterator[TestClient]:
    with TestClient(create_app(config)) as c:
        yield c


def _worker(client: TestClient, runner: Any) -> Worker:
    services = cast(Any, client.app).state.services
    return Worker(services.registry, services.jobs, runner, CLOCK, pid=1, progress_interval=0)


def _partial(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
    progress.phase("a", "done")
    progress.phase("b", "running", progress=0.5, detail="séance 1 / 2")
    progress.log("séances : 1 / 2")
    progress.phase("b", "done")
    progress.counters(signals=3, accepted=2, filled=1)
    return Outcome(status="partial", outputs={}, note="passe C absente")


def _body(**kw: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "strategy_id": NOAM,
        "capital": 10000.0,
        "cost_multiplier": 1.0,
        "engine": "fast",
        "periods": {
            "warmup_sessions": 252,
            "train": {"from": "2018-01-01", "to": "2022-12-31"},
            "test": {"from": "2023-01-01", "to": "2024-12-31"},
            "validation": {"from": "2025-01-01", "to": "2026-12-31"},
        },
        "touched": ["train"],
        "unlock_validation": False,
    }
    body.update(kw)
    return body


# --- runs ----------------------------------------------------------------------------------


def test_the_list_of_runs_starts_empty_and_shows_a_created_run(client: TestClient) -> None:
    assert client.get("/runs").json() == {"items": []}
    r = client.post("/runs", json=_body())
    assert r.status_code == 201, r.text
    launched = r.json()
    assert launched["run_id"] == "1" and launched["job_id"] == "1"
    assert launched["counts_as_trial"] is False
    items = client.get("/runs").json()["items"]
    assert [i["id"] for i in items] == ["1"]
    run = items[0]
    assert run["status"] == "queued"
    assert run["period"] == {"start": "2018-01-01", "end": "2022-12-31", "touched": ["train"]}
    assert run["strategy"]["id"] == NOAM and run["strategy"]["family"] == NOAM
    assert run["headline"] is None and run["job_id"] == "1"


def test_a_partial_run_shows_no_gain_metric_and_never_counts(config: ApiConfig) -> None:
    # an engine that stops after passes A and B (the runner of P1-14)
    with TestClient(create_app(dataclasses.replace(config, produces_results=False))) as client:
        _check_partial_run(client)


def _check_partial_run(client: TestClient) -> None:
    r = client.post("/runs", json=_body(touched=["train", "test"]))
    launched = r.json()
    # passes A and B only: touching the test period does not make it a trial (D62)
    assert launched["counts_as_trial"] is False
    assert any("passe C absente" in w for w in launched["warnings"])
    job = _worker(client, _partial).run_once()
    assert job is not None and job.status == "partial"
    run = client.get(f"/runs/{launched['run_id']}").json()
    assert run["status"] == "partial"
    assert run["period"]["touched"] == ["train", "test"]
    assert run["counts_as_trial"] is False and run["family_trial_count"] == 0
    assert run["headline"] is None and run["metrics"] is None
    assert run["by_year"] == [] and any("passe C absente" in n for n in run["notes"])
    assert client.get(f"/runs/{launched['run_id']}/trades").json() == {"items": []}
    assert client.get(f"/runs/{launched['run_id']}/equity").json() == {"points": []}


def test_the_validation_period_is_locked_on_the_server(
    client: TestClient, config: ApiConfig
) -> None:
    # whatever the app sends as `touched`, the end of the run decides
    r = client.post("/runs", json=_body(touched=["train", "test", "validation"]))
    assert r.status_code == 403
    assert "verrouillée" in r.json()["detail"]
    assert client.get("/runs").json() == {"items": []}
    journal = config.data_root / "logs" / "validation_unlocks.jsonl"
    assert not journal.exists()

    r = client.post("/runs", json=_body(unlock_validation=True))
    assert r.status_code == 201, r.text
    run = client.get(f"/runs/{r.json()['run_id']}").json()
    assert run["validation_unlocked"] is True
    assert run["period"]["touched"] == ["train", "test", "validation"]
    entry = json.loads(journal.read_text(encoding="utf-8").splitlines()[-1])
    assert entry["command"] == "api"


def test_the_periods_sent_by_the_app_do_not_move_the_lock(client: TestClient) -> None:
    # an app that would shift the validation dates cannot reach 2025 without the flag
    body = _body(touched=["train", "test"])
    body["periods"]["test"] = {"from": "2023-01-01", "to": "2025-06-30"}
    r = client.post("/runs", json=body)
    assert r.status_code == 403


def test_a_stale_version_and_an_unknown_strategy_are_refused(client: TestClient) -> None:
    assert client.post("/runs", json=_body(strategy_version="9.9.9")).status_code == 409
    assert client.post("/runs", json=_body(strategy_id="nope")).status_code == 404
    assert client.post("/runs", json=_body(capital=0)).status_code == 422
    assert client.get("/runs").json() == {"items": []}  # nothing registered


def test_unknown_runs_are_404(client: TestClient) -> None:
    for path in ["/runs/42", "/runs/abc", "/runs/42/trades", "/runs/42/funnel", "/jobs/7"]:
        assert client.get(path).status_code == 404, path


def test_the_funnel_of_a_run_comes_from_its_pass_a(client: TestClient, config: ApiConfig) -> None:
    import polars as pl

    launched = client.post("/runs", json=_body()).json()
    assert client.get(f"/runs/{launched['run_id']}/funnel").status_code == 404

    def with_funnel(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        out = config.data_root / "runs" / "funnel" / "x"
        out.mkdir(parents=True)
        pl.DataFrame(
            {"universe": [5000, 5100], "scans": [120, 140], "actionable": [4, 6]}
        ).write_parquet(out / "sessions.parquet")
        pl.DataFrame({"stopped_at": ["base", "base", "scans", None]}).write_parquet(
            out / "funnel_log.parquet"
        )
        return Outcome(status="partial", outputs={"funnel": "runs/funnel/x"})

    _worker(client, with_funnel).run_once()
    funnel = client.get(f"/runs/{launched['run_id']}/funnel").json()
    assert funnel["sessions"] == 2
    steps = {s["key"]: s for s in funnel["steps"]}
    assert steps["universe"]["avg_per_session"] == 5050.0
    assert steps["universe"]["label"] == "Univers"
    assert steps["actionable"]["avg_per_session"] == 5.0
    assert funnel["most_eliminating"][0] == "base"


# --- jobs ----------------------------------------------------------------------------------


def test_the_websocket_streams_progress_until_the_job_ends(client: TestClient) -> None:
    launched = client.post("/runs", json=_body()).json()
    _worker(client, _partial).run_once()
    with client.websocket_connect(f"/ws/jobs/{launched['job_id']}") as ws:
        message = ws.receive_json()
    assert message["job_id"] == launched["job_id"] and message["run_id"] == launched["run_id"]
    assert message["status"] == "partial"
    assert message["counters"] == {"signals": 3, "accepted": 2, "filled": 1}
    assert [p["state"] for p in message["phases"]] == ["done", "done", "waiting"]
    assert any("créé" in line for line in message["log"])
    assert client.get(f"/jobs/{launched['job_id']}").json() == message


def test_a_queued_job_is_cancelled_at_once(client: TestClient) -> None:
    launched = client.post("/runs", json=_body()).json()
    r = client.delete(f"/jobs/{launched['job_id']}")
    assert r.json()["status"] == "cancelled"
    assert client.get(f"/runs/{launched['run_id']}").json()["status"] == "cancelled"
    assert _worker(client, _partial).run_once() is None  # nothing left to run


def test_a_running_job_stops_at_the_next_step(client: TestClient) -> None:
    launched = client.post("/runs", json=_body()).json()

    def cancelled_midway(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        client.delete(f"/jobs/{launched['job_id']}")
        progress.log("séances : 1 / 2")  # the next step sees the flag
        raise AssertionError("not reached")

    job = _worker(client, cancelled_midway).run_once()
    assert job is not None and job.status == "cancelled"
    assert client.get(f"/runs/{launched['run_id']}").json()["status"] == "cancelled"


def test_an_engine_error_fails_the_run_not_the_worker(client: TestClient) -> None:
    launched = client.post("/runs", json=_body()).json()

    def broken(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        raise FileNotFoundError("base/daily absent")

    job = _worker(client, broken).run_once()
    assert job is not None and job.status == "failed"
    run = client.get(f"/runs/{launched['run_id']}").json()
    assert run["status"] == "failed" and "base/daily absent" in run["error"]


def test_a_worker_that_stopped_leaves_failed_runs(client: TestClient) -> None:
    launched = client.post("/runs", json=_body()).json()
    services = cast(Any, client.app).state.services
    services.jobs.claim_next(99)  # claimed, then the worker died
    assert _worker(client, _partial).recover() == 1
    assert client.get(f"/runs/{launched['run_id']}").json()["status"] == "failed"


def test_cancelled_is_an_exception_of_the_worker() -> None:
    assert issubclass(Cancelled, Exception)


# --- strategies ----------------------------------------------------------------------------


def test_strategies_are_listed_without_template_or_drafts(client: TestClient) -> None:
    items = client.get("/strategies").json()["items"]
    assert [i["id"] for i in items] == [NOAM]
    s = items[0]
    assert s["path"] == f"strategies/{NOAM}/strategy.yaml"
    assert s["content_hash"] and s["family"] == NOAM


def test_a_strategy_comes_with_its_file_and_its_document(client: TestClient) -> None:
    d = client.get(f"/strategies/{NOAM}").json()
    assert d["yaml"].startswith("# NOAM")
    assert d["document"]["research"]["periods"]["train"]["from"] == "2018-01-01"
    stage = next(s for s in d["document"]["funnel"]["stages"] if s["kind"] == "filter")
    assert all(isinstance(c, dict) for c in stage["all"])  # shorthands written out
    assert client.get("/strategies/nope").status_code == 404
    schema = client.get("/strategies/schema").json()
    assert "properties" in schema or "$defs" in schema


def _edit(client: TestClient, change: Any) -> dict[str, Any]:
    d = client.get(f"/strategies/{NOAM}").json()
    document = d["document"]
    change(document)
    return {"base_hash": d["content_hash"], "document": document}


def test_saving_keeps_the_comments_and_bumps_the_version(
    client: TestClient, config: ApiConfig
) -> None:
    path = config.strategies_root / NOAM / "strategy.yaml"
    before = path.read_text(encoding="utf-8")
    body = _edit(client, lambda d: d["universe"].update(price_min=7))

    check = client.post(f"/strategies/{NOAM}/validate", json=body).json()
    assert check["ok"] and check["changed"] and check["version"] == NEXT
    assert path.read_text(encoding="utf-8") == before  # validate writes nothing

    r = client.put(f"/strategies/{NOAM}", json=body)
    assert r.status_code == 200, r.text
    after = path.read_text(encoding="utf-8")
    assert after == check["yaml"]
    changed = [
        (a, b) for a, b in zip(before.splitlines(), after.splitlines(), strict=True) if a != b
    ]
    # only the edited value and the version change; comments and layout stay
    assert len(changed) == 2
    assert changed[0] == (f"  version: {VERSION}", f"  version: {NEXT}")
    assert changed[1][1].startswith("  price_min: 7 ") and "# MAR-002" in changed[1][1]
    saved = r.json()["strategy"]
    assert saved["version"] == NEXT and saved["yaml"] == after
    download = client.get(f"/strategies/{NOAM}/file")
    assert download.text == after
    assert NEXT in download.headers["content-disposition"]


def test_a_save_on_a_stale_file_is_refused(client: TestClient) -> None:
    body = _edit(client, lambda d: d["universe"].update(price_min=7))
    assert client.put(f"/strategies/{NOAM}", json=body).status_code == 200
    again = client.put(f"/strategies/{NOAM}", json=body)  # same base hash: stale
    assert again.status_code == 409


def test_a_save_that_loosens_a_hard_rule_writes_nothing(
    client: TestClient, config: ApiConfig
) -> None:
    path = config.strategies_root / NOAM / "strategy.yaml"
    before = path.read_bytes()
    body = _edit(
        client,
        lambda d: d.update(account_rules={"enabled": True, "max_new_positions_per_session": 5}),
    )
    r = client.put(f"/strategies/{NOAM}", json=body)
    assert r.status_code == 422
    issues = r.json()["issues"]
    assert any("HR-02" in i["message"] for i in issues if i["level"] == "error")
    assert path.read_bytes() == before


def test_saving_an_unchanged_document_is_refused(client: TestClient) -> None:
    body = _edit(client, lambda d: None)
    assert client.put(f"/strategies/{NOAM}", json=body).status_code == 409


# --- system --------------------------------------------------------------------------------


def test_local_browser_origins_only(client: TestClient) -> None:
    ok = client.get("/runs", headers={"Origin": ORIGIN})
    assert ok.headers.get("access-control-allow-origin") == ORIGIN
    other = client.get("/runs", headers={"Origin": "https://example.com"})
    assert "access-control-allow-origin" not in other.headers


def test_more_origins_only_when_named(config: ApiConfig) -> None:
    """NOAM_CORS_ORIGINS: the Flutter dev server on the VPS (DEP-08), nothing else."""
    dev = "http://noam-vps:8081"
    with TestClient(create_app(dataclasses.replace(config, cors_origins=(dev,)))) as c:
        assert (
            c.get("/runs", headers={"Origin": dev}).headers.get("access-control-allow-origin")
            == dev
        )
        other = c.get("/runs", headers={"Origin": "http://noam-vps:9999"})
        assert "access-control-allow-origin" not in other.headers


def test_health(client: TestClient, config: ApiConfig) -> None:
    h = client.get("/health").json()
    assert h["status"] == "ok" and h["data_root_present"] is True


# --- families (D72) ------------------------------------------------------------------------


def test_the_family_cannot_change_in_place(client: TestClient, config: ApiConfig) -> None:
    path = config.strategies_root / NOAM / "strategy.yaml"
    before = path.read_bytes()
    body = _edit(client, lambda d: d["meta"].update(family="autre_famille"))
    check = client.post(f"/strategies/{NOAM}/validate", json=body).json()
    assert not check["ok"]
    assert any(i["where"] == "meta.family" and "D72" in i["message"] for i in check["issues"])
    r = client.put(f"/strategies/{NOAM}", json=body)
    assert r.status_code == 422 and path.read_bytes() == before


def test_a_new_family_is_a_new_strategy_with_its_readme(
    client: TestClient, config: ApiConfig
) -> None:
    def new_family(d: dict[str, Any]) -> None:
        d["meta"].update(id="noam_breakout_tight", family="noam_breakout_tight")
        d["universe"].update(price_min=10)

    body = _edit(client, new_family)
    create = {"source_id": NOAM, "base_hash": body["base_hash"], "document": body["document"]}

    short = client.post("/strategies", json={**create, "readme": "court"})
    assert short.status_code == 422
    assert any(i["where"] == "README.md" for i in short.json()["issues"])
    assert not (config.strategies_root / "noam_breakout_tight").exists()

    readme = (
        "# Breakout serré\n\nHypothèse : un prix minimal de 10 $ écarte les titres trop volatils.\n"
    )
    r = client.post("/strategies", json={**create, "readme": readme})
    assert r.status_code == 201, r.text
    saved = r.json()["strategy"]
    assert saved["id"] == "noam_breakout_tight" and saved["family"] == "noam_breakout_tight"
    folder = config.strategies_root / "noam_breakout_tight"
    assert (folder / "README.md").read_text(encoding="utf-8") == readme
    text = (folder / "strategy.yaml").read_text(encoding="utf-8")
    assert text.startswith("# NOAM") and "price_min: 10 " in text  # comments of the source kept
    ids = [i["id"] for i in client.get("/strategies").json()["items"]]
    assert ids == [NOAM, "noam_breakout_tight"]

    again = client.post("/strategies", json={**create, "readme": readme})
    assert again.status_code in (409, 422)  # the source changed nothing, but the id is taken


def test_compare_lists_the_runs_without_figures_apart(client: TestClient) -> None:
    first = client.post("/runs", json=_body()).json()["run_id"]
    _worker(client, _partial).run_once()
    second = client.post("/runs", json=_body(cost_multiplier=2.0)).json()["run_id"]
    _worker(client, _partial).run_once()
    body = client.get("/runs/compare", params={"ids": f"{first},{second},99,{first}"}).json()
    assert body["items"] == []
    assert body["skipped"] == [
        {"id": first, "reason": "pas de résultats chiffrés (partial)"},
        {"id": second, "reason": "pas de résultats chiffrés (partial)"},
        {"id": "99", "reason": "run introuvable"},
    ]
    assert body["differences"] == []


D1, D2 = date(2018, 1, 2), date(2018, 1, 3)


def _trade_row(minute: int, level: str, **kw: Any) -> dict[str, Any]:
    """A row of `trades.parquet` of pass C (the columns the API reads)."""
    row: dict[str, Any] = {
        "signal_id": f"{D1}:tkr:AAA:{minute}",
        "session": D1,
        "instrument_id": "tkr:AAA",
        "ticker": "AAA",
        "entry_ts": datetime(2018, 1, 2, 14, 30 + minute, tzinfo=UTC),
        "qty": 10,
        "fill_price": 99.95,
        "entry_price": 100.0,
        "slippage_bps": 5.0,
        "initial_stop": 97.0,
        "level": level,
        "sa": 1.5,
        "exit_ts": datetime(2018, 1, 3, 15, 0, tzinfo=UTC),
        "exit_session": D2,
        "exit_type": "stop",
        "commissions": 2.0,
        "slippage": 0.1,
        "proceeds": 1060.0,
        "net": 58.0,
        "r": 1.8,
    }
    return row | kw


def _write_run(folder: Path, capital: float, *, companion: bool) -> Outcome:
    """The files of a complete run (`noam.research.backtest`), reference and companion."""
    import polars as pl

    from noam.research import metrics as mx
    from noam.research.backtest import trade_items, write_json

    def equity(levels: tuple[str, str], values: tuple[float, float]) -> pl.DataFrame:
        return pl.DataFrame(
            {"session": [D1, D2], "equity": values, "gross": [0.0, 0.0], "level": levels}
        )

    keys = ("metrics", "by_year", "by_regime")
    reference = pl.DataFrame([_trade_row(5, "START"), _trade_row(9, "START", r=-1.0, net=-32.0)])
    curve = equity(("START", "START") if companion else ("START", "DD1"), (28_058.0, 28_026.0))
    main = mx.compute(reference, curve, capital, D1, D2, non_executions=1)
    reference.write_parquet(folder / "trades.parquet")
    curve.write_parquet(folder / "equity.parquet")
    write_json(folder / "metrics.json", {k: main[k] for k in keys})
    write_json(folder / "equity.json", {"points": main["points"]})
    write_json(folder / "trades.json", {"items": trade_items(reference, {}, "orb")})
    if companion:
        other = folder / "defensive"
        other.mkdir()
        trades = reference.head(1)
        curve = equity(("DD1", "DD4"), (28_058.0, 27_000.0))
        trades.write_parquet(other / "trades.parquet")
        curve.write_parquet(other / "equity.parquet")
        shadow = _trade_row(2, "DD4", shadow_id=1, r=-0.05)
        # not in shadows.parquet
        for unknown in ("qty", "proceeds", "net", "fill_price", "slippage_bps"):
            del shadow[unknown]
        pl.DataFrame([shadow]).write_parquet(other / "shadows.parquet")
        figures = mx.compute(trades, curve, capital, D1, D2, non_executions=1)
        write_json(folder / "metrics_defensive.json", {k: figures[k] for k in keys})
    return Outcome(status="succeeded", outputs={}, headline=main["headline"])


def _complete(companion: bool) -> Any:
    def run(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        return _write_run(record.folder, record.capital, companion=companion)

    return run


def test_a_complete_run_gives_its_two_profiles(client: TestClient) -> None:
    """D77: the reference profile (constant risk) by default, the defensive one on demand."""
    run_id = client.post("/runs", json=_body(capital=28000.0)).json()["run_id"]
    _worker(client, _complete(companion=True)).run_once()
    run = client.get(f"/runs/{run_id}").json()
    assert (run["status"], run["profile"]) == ("succeeded", "constant_risk")
    assert run["metrics"]["trades"] == run["headline"]["trades"] == 2
    assert run["companion"]["profile"] == "defensive"
    assert run["companion"]["metrics"]["trades"] == 1

    trades = client.get(f"/runs/{run_id}/trades").json()["items"]
    assert [t["result_r"] for t in trades] == [1.8, -1.0]
    assert [(t["fill_price"], t["slippage_bps"]) for t in trades] == [(99.95, 5.0)] * 2
    assert not any(t["shadow"] for t in trades)
    points = client.get(f"/runs/{run_id}/equity").json()["points"]
    assert [p["level"] for p in points] == [None, None]  # constant risk: no ladder
    assert client.get(f"/runs/{run_id}/equity?profile=constant_risk").json()["points"] == points

    shadow, real = client.get(f"/runs/{run_id}/trades?profile=defensive").json()["items"]
    assert (shadow["shadow"], shadow["shares"], shadow["pnl"]) == (True, 0, 0.0)
    assert (shadow["exit_price"], shadow["fill_price"], shadow["slippage_bps"]) == (None,) * 3
    assert shadow["result_r"] == -0.05
    assert shadow["setup"] == real["setup"] == "opening_range_breakout"
    assert (real["shadow"], real["exit_price"], real["slippage_bps"]) == (False, 106.0, 5.0)
    points = client.get(f"/runs/{run_id}/equity?profile=defensive").json()["points"]
    assert [p["level"] for p in points] == ["DD1", "DD4"]
    assert points[1]["drawdown"] == pytest.approx(27_000 / 28_058 - 1)
    assert min(p["drawdown"] for p in points) == run["companion"]["metrics"]["max_drawdown"]

    compared = client.get("/runs/compare", params={"ids": run_id}).json()["items"]
    assert compared[0]["companion"] == run["companion"]


def test_a_run_whose_ladder_sizes_the_portfolio_has_one_profile(
    client: TestClient, config: ApiConfig
) -> None:
    """`role: reference`: the defensive profile is the reference one, with its levels."""
    file = config.strategies_root / NOAM / "strategy.yaml"
    text = file.read_text(encoding="utf-8")
    file.write_text(text.replace("role: companion", "role: reference"), encoding="utf-8")
    run_id = client.post("/runs", json=_body()).json()["run_id"]
    _worker(client, _complete(companion=False)).run_once()
    run = client.get(f"/runs/{run_id}").json()
    assert (run["profile"], run["companion"]) == ("defensive", None)
    points = client.get(f"/runs/{run_id}/equity").json()["points"]
    assert [p["level"] for p in points] == ["START", "DD1"]
    for resource in ("equity", "trades"):
        missing = client.get(f"/runs/{run_id}/{resource}?profile=constant_risk")
        assert missing.status_code == 404
        assert "constant_risk" in missing.json()["detail"]


def test_compare_names_the_settings_that_differ(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from noam.api.app import _differences  # pyright: ignore[reportPrivateUsage]
    from noam.research.registry import STRATEGY_COPY

    records: list[Any] = []
    for i, (cost, base) in enumerate(((1.0, 1.0), (2.0, 0.5))):
        folder = tmp_path / str(i)
        (folder / STRATEGY_COPY).parent.mkdir(parents=True)
        (folder / STRATEGY_COPY).write_text(
            f"meta: {{id: x, version: 0.1.{i}}}\n"
            f"risk: {{sizing: {{base_pct: {base}}}}}\n"
            "funnel: {stages: [{id: base, all: [{id: CON-001, when: 'C > 1'}]}]}\n",
            encoding="utf-8",
        )
        records.append(
            SimpleNamespace(
                folder=folder,
                strategy_version=f"0.1.{i}",
                content_hash="h",
                start=date(2018, 1, 1),
                end=date(2022, 12, 31),
                capital=10000.0,
                cost_multiplier=cost,
                seed=1,
                engine_mode="fast",
                git_commit="abc",
                data_version="q1",
            )
        )
    diff = {d["key"]: d["values"] for d in _differences(records)}
    assert diff == {
        "strategy_version": ["0.1.0", "0.1.1"],
        "cost_multiplier": [1.0, 2.0],
        "meta.version": ["0.1.0", "0.1.1"],
        "risk.sizing.base_pct": [1.0, 0.5],
    }


def test_the_feature_store_build_moves_the_progress_of_pass_a() -> None:
    from noam.api.worker import store_progress

    years = [2017, 2018, 2019, 2020]
    assert store_progress("  répartition 2018 : 1 162 286 lignes", years) == (
        pytest.approx(0.175),
        "magasin de features : répartition 2018",
    )
    assert store_progress("  percentiles 2020", years) == (
        pytest.approx(0.6),
        "magasin de features : percentiles 2020",
    )
    assert store_progress("  règles : 16 / 32 paquets", years) == (
        pytest.approx(0.775),
        "magasin de features : règles 16 / 32",
    )
    assert store_progress("Features calculées.", years) is None


# --- one heavy command at a time (DEP-07) ---------------------------------------------------


def test_a_job_runs_under_the_lock_of_the_heavy_commands(
    client: TestClient, config: ApiConfig
) -> None:
    from noam.core.heavy_lock import holder

    seen: list[object] = []

    def runner(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        h = holder(config.data_root)
        seen.append(None if h is None else h.get("what"))
        return Outcome(status="partial")

    client.post("/runs", json=_body())
    job = _worker(client, runner).run_once()
    assert job is not None and job.status == "partial"
    assert seen == ["worker de l'API, run #1"]
    assert holder(config.data_root) is None


def test_a_job_waits_while_another_heavy_command_runs(
    client: TestClient, config: ApiConfig
) -> None:
    import threading

    from fixtures.heavy_holder import held_elsewhere

    calls: list[str] = []

    def runner(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        calls.append("run")
        return Outcome(status="partial")

    client.post("/runs", json=_body())
    services = cast(Any, client.app).state.services
    worker = Worker(
        services.registry, services.jobs, runner, CLOCK, pid=1, progress_interval=0,
        lock_poll=0.02,
    )  # fmt: skip
    with held_elsewhere(config.data_root, "noam backtest") as release:
        threading.Timer(0.3, release.touch).start()
        job = worker.run_once()
    assert job is not None and job.status == "partial" and calls == ["run"]
    assert any("noam backtest" in line and "attente" in line for line in job.state["log"])


def test_a_job_waiting_for_the_lock_can_be_cancelled(client: TestClient, config: ApiConfig) -> None:
    import threading
    import time

    from fixtures.heavy_holder import held_elsewhere

    def runner(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        pytest.fail("the job must not run while another heavy command holds the lock")

    launched = client.post("/runs", json=_body()).json()
    services = cast(Any, client.app).state.services
    worker = Worker(
        services.registry, services.jobs, runner, CLOCK, pid=1, progress_interval=0,
        lock_poll=0.02,
    )  # fmt: skip
    done: list[Any] = []
    with held_elsewhere(config.data_root, "noam backtest"):
        waiting = threading.Thread(target=lambda: done.append(worker.run_once()))
        waiting.start()
        deadline = time.monotonic() + 10
        job_url = f"/jobs/{launched['job_id']}"
        while not any("attente" in line for line in client.get(job_url).json()["log"]):
            assert time.monotonic() < deadline, "the job never reported its wait"
            time.sleep(0.02)
        client.delete(job_url)
        waiting.join(timeout=10)
    assert done and done[0] is not None and done[0].status == "cancelled"
    assert client.get(f"/runs/{launched['run_id']}").json()["status"] == "cancelled"
