"""FastAPI application of P1-14 (ARCHITECTURE §7; ADR 0019).

Served on 127.0.0.1 only, without authentication (P1: a single local user). Browser
requests are accepted from the local origins only (the Flutter web app).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast

import polars as pl
import yaml
from fastapi import (
    APIRouter,
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from noam import __version__
from noam.api import run_profiles as rp
from noam.api import schemas as s
from noam.api.breakout_checks import BreakoutCheckStore, CheckNotFound
from noam.api.data_status import DataNotFound, DataViews
from noam.api.drawn_lines import DrawnLine, DrawnLineStore, LineRefused, Point
from noam.api.instruments import InstrumentNotFound, InstrumentViews, Prices, Timeframe
from noam.api.jobs import Job, JobStore, initial_state
from noam.api.lab import LabViews
from noam.api.market import MarketNotFound, MarketViews
from noam.api.replays import ReplayConflict, ReplayNotFound, ReplayRefused, ReplayStore
from noam.api.setup_labels import LabelStore, OutsideTraining, SetupLabel
from noam.api.setup_notes import NoteStore, SetupNote, Timing
from noam.api.setup_reveals import RevealStore, is_blind
from noam.api.strategy_files import (
    StrategyConflict,
    StrategyNotFound,
    apply_document,
    create_strategy,
    json_document,
    read_strategy,
    save_document,
    strategy_ids,
)
from noam.core.calendar import xnys
from noam.core.clock import Clock, SystemClock
from noam.engine.funnel import compile_plan
from noam.engine.pass_a import stage_columns
from noam.engine.pass_c import CONSTANT, DEFENSIVE
from noam.lab.replay import dataset_store
from noam.lab.views import LabNotFound, Reading
from noam.research.registry import (
    MANIFEST,
    STRATEGY_COPY,
    Registry,
    RunRecord,
    RunRefused,
    RunRequest,
    open_engine,
)
from noam.settings import REPO_ROOT
from noam.strategy.schema import json_schema
from noam.strategy.validate import Issue, load_strategy

LOCAL_ORIGINS = r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$"

# the worker runs the whole backtest (P1-13): its runs produce numeric results
PRODUCES_RESULTS = True


@dataclass(frozen=True)
class ApiConfig:
    data_root: Path
    db_url: str
    strategies_root: Path = field(default_factory=lambda: REPO_ROOT / "strategies")
    clock: Clock = field(default_factory=SystemClock)
    ws_poll_s: float = 0.5
    produces_results: bool = PRODUCES_RESULTS
    cors_origins: tuple[str, ...] = ()  # NOAM_CORS_ORIGINS, besides the local origins


@dataclass
class Services:
    config: ApiConfig
    registry: Registry
    jobs: JobStore
    market: MarketViews
    instruments: InstrumentViews
    data: DataViews
    labels: LabelStore
    drawn: DrawnLineStore
    notes: NoteStore
    reveals: RevealStore
    lab: LabViews
    replays: ReplayStore
    breakout_checks: BreakoutCheckStore


def _services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def _issue(i: Issue) -> s.IssueOut:
    return s.IssueOut(level=i.level, where=i.where, message=i.message)


# --- runs ----------------------------------------------------------------------------------

runs = APIRouter(prefix="/runs", tags=["runs"])


def _summary(record: RunRecord, job: Job | None) -> dict[str, Any]:
    return {
        "id": str(record.id),
        "status": record.status,
        "strategy": {
            "id": record.strategy_id,
            "name": record.strategy_name,
            "version": record.strategy_version,
            "hash": record.content_hash,
            "family": record.family,
        },
        "git_commit": record.git_commit,
        "data_version": record.data_version,
        "created_at": record.created_at,
        "finished_at": record.finished_at,
        "period": {"start": record.start, "end": record.end, "touched": list(record.touched)},
        "counts_as_trial": record.counts_as_trial,
        "validation_unlocked": record.validation_unlocked,
        "family_trial_count": record.family_trial_count,
        "capital": record.capital,
        "cost_multiplier": record.cost_multiplier,
        "seed": record.seed,
        "progress": record.progress,
        "error": record.error,
        "headline": record.headline if record.status == "succeeded" else None,
        "engine": record.engine_mode,
        "job_id": str(job.id) if job is not None else None,
    }


def _record(services: Services, run_id: str) -> RunRecord:
    record = services.registry.get(int(run_id)) if run_id.isdigit() else None
    if record is None:
        raise HTTPException(404, f"run {run_id} introuvable")
    return record


def _manifest(record: RunRecord) -> dict[str, Any]:
    path = record.folder / MANIFEST
    if not path.is_file():
        return {}
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _results_file(record: RunRecord, name: str) -> Path | None:
    """A results file of pass C (`trades.json`, `equity.json`, `metrics.json`), if any."""
    path = record.folder / name
    return path if record.status == "succeeded" and path.is_file() else None


@runs.get("", response_model=s.RunList)
def list_runs(request: Request) -> dict[str, Any]:
    services = _services(request)
    return {"items": [_summary(r, services.jobs.for_run(r.id)) for r in services.registry.list()]}


@runs.get("/compare", response_model=s.RunComparison)
def compare_runs(
    request: Request,
    ids: str = Query(description="Identifiants des runs, séparés par des virgules."),
) -> dict[str, Any]:
    """The runs with figures among `ids`, in order, and the settings that differ. A run
    without pass C (`partial`) or unknown is listed in `skipped`."""
    services = _services(request)
    items: list[dict[str, Any]] = []
    records: list[RunRecord] = []
    skipped: list[dict[str, str]] = []
    for run_id in dict.fromkeys(i.strip() for i in ids.split(",") if i.strip()):
        record = services.registry.get(int(run_id)) if run_id.isdigit() else None
        if record is None:
            skipped.append({"id": run_id, "reason": "run introuvable"})
        elif _results_file(record, "metrics.json") is None:
            skipped.append({"id": run_id, "reason": f"pas de résultats chiffrés ({record.status})"})
        else:
            items.append(get_run(run_id, request))
            records.append(record)
    families = sorted({r.family for r in records})
    return {
        "items": items,
        "skipped": skipped,
        "differences": _differences(records),
        "families": [
            {"family": f, "trials_used": services.registry.trials_used(f)} for f in families
        ],
    }


_COMPARED = (
    "strategy_version",
    "content_hash",
    "start",
    "end",
    "capital",
    "cost_multiplier",
    "seed",
    "engine_mode",
    "git_commit",
    "data_version",
)
MAX_DIFFERENCES = 100


def _differences(records: list[RunRecord]) -> list[dict[str, Any]]:
    """Settings of the runs, then paths of their strategy copies, whose values differ."""
    if len(records) < 2:
        return []
    out: list[dict[str, Any]] = []
    for key in _COMPARED:
        values = [getattr(r, key) for r in records]
        if len({json.dumps(v, default=str) for v in values}) > 1:
            out.append({"key": key, "values": [_plain(v) for v in values]})
    flat = [_flatten(_strategy_copy(r)) for r in records]
    for path in sorted(set().union(*flat)):
        values = [f.get(path) for f in flat]
        if len({json.dumps(v, default=str) for v in values}) > 1:
            out.append({"key": path, "values": values})
            if len(out) >= MAX_DIFFERENCES:
                break
    return out


def _plain(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


def _strategy_copy(record: RunRecord) -> dict[str, Any]:
    path = record.folder / STRATEGY_COPY
    if not path.is_file():
        return {}
    data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    return cast(dict[str, Any], data) if isinstance(data, dict) else {}


def _flatten(node: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(node, dict):
        out: dict[str, Any] = {}
        for k, v in cast(dict[str, Any], node).items():
            out.update(_flatten(v, f"{prefix}.{k}" if prefix else str(k)))
        return out
    if isinstance(node, list) and any(isinstance(v, dict) for v in cast(list[Any], node)):
        out = {}
        for i, v in enumerate(cast(list[Any], node)):
            key = v.get("id") if isinstance(v, dict) else None
            out.update(_flatten(v, f"{prefix}[{key if key is not None else i}]"))
        return out
    return {prefix: _plain(node)}


@runs.get("/{run_id}", response_model=s.RunDetail, responses={404: {"model": s.ApiError}})
def get_run(run_id: str, request: Request) -> dict[str, Any]:
    services = _services(request)
    record = _record(services, run_id)
    detail = _summary(record, services.jobs.for_run(record.id))
    notes: list[str] = []
    if record.status == "partial":
        notes.append(
            "Passes A et B seulement (passe C absente) : aucune métrique de gain, "
            "le run ne compte pas comme essai (D62)."
        )
    metrics = _results_file(record, "metrics.json")
    if metrics is not None:
        detail.update(json.loads(metrics.read_text(encoding="utf-8")))
        detail["profile"] = rp.reference_profile(record.folder, _strategy_copy(record))
        detail["companion"] = rp.companion_of(record.folder)
    detail["notes"] = notes
    return detail


def _profile(record: RunRecord, asked: str | None) -> tuple[str, bool]:
    """Profile asked for (the reference one by default), and whether it is the companion."""
    reference = rp.reference_profile(record.folder, _strategy_copy(record))
    if asked is None or asked == reference:
        return reference, False
    if asked == DEFENSIVE and rp.companion_of(record.folder) is not None:
        return asked, True
    raise HTTPException(404, f"le run {record.id} n'a pas de profil {asked}")


_PROFILE_QUERY = Query(
    default=None,
    description="Profil du run (D77) ; par défaut, le profil de référence, celui du verdict.",
)


@runs.get("/{run_id}/trades", response_model=s.TradeList, responses={404: {"model": s.ApiError}})
def get_run_trades(
    run_id: str, request: Request, profile: s.ProfileName | None = _PROFILE_QUERY
) -> dict[str, Any]:
    """Trades of a profile, in the order of entry; those of the defensive profile include
    the shadow trades (D76), marked `shadow`."""
    services = _services(request)
    record = _record(services, run_id)
    if _results_file(record, "trades.json") is None:
        return {"items": []}
    name, companion = _profile(record, profile)
    if name == CONSTANT:
        return {"items": rp.reference_trades(record.folder, name, {}, "")}
    outputs = cast(dict[str, str], _manifest(record).get("outputs") or {})
    signals = services.config.data_root / outputs["signals"] if "signals" in outputs else None
    setups = rp.trigger_setups(signals)
    default = _default_setup(record)
    if companion:
        return {"items": rp.companion_trades(record.folder, setups, default)}
    return {"items": rp.reference_trades(record.folder, name, setups, default)}


def _default_setup(record: RunRecord) -> str:
    """The first trigger of the strategy, as `noam.research.backtest` names a setup."""
    triggers = (_strategy_copy(record).get("entry") or {}).get("triggers") or []
    return str(triggers[0].get("type", "")) if triggers else record.strategy_name


@runs.get("/{run_id}/equity", response_model=s.EquityCurve, responses={404: {"model": s.ApiError}})
def get_run_equity(
    run_id: str, request: Request, profile: s.ProfileName | None = _PROFILE_QUERY
) -> dict[str, Any]:
    """Equity of a profile, one point per session; the drawdown level is given for the
    defensive profile only (D77)."""
    record = _record(_services(request), run_id)
    if _results_file(record, "equity.json") is None:
        return {"points": []}
    name, companion = _profile(record, profile)
    if companion:
        return {"points": rp.companion_equity(record.folder, record.capital)}
    return {"points": rp.reference_equity(record.folder, name)}


@runs.get("/{run_id}/verdict", response_model=s.RunVerdict)
def get_run_verdict(run_id: str, request: Request) -> dict[str, Any]:
    """The ten criteria of D64 for a run of the training period (`noam verdict`, P1-17)."""
    record = _record(_services(request), run_id)
    path = _results_file(record, "verdict.json")
    if path is None:
        raise HTTPException(404, f"verdict non calculé pour le run {run_id} (`noam verdict`)")
    return json.loads(path.read_text(encoding="utf-8"))


_STEP_LABELS = {"universe": "Univers", "actionable": "ACTIONNABLE"}


@runs.get("/{run_id}/funnel", response_model=s.FunnelStats, responses={404: {"model": s.ApiError}})
def get_run_funnel(run_id: str, request: Request) -> dict[str, Any]:
    """Average count per session at each stage of pass A (once the run computed it)."""
    services = _services(request)
    record = _record(services, run_id)
    outputs = cast(dict[str, str], _manifest(record).get("outputs") or {})
    folder = services.config.data_root / outputs["funnel"] if "funnel" in outputs else None
    if folder is None or not (folder / "sessions.parquet").is_file():
        raise HTTPException(404, "entonnoir non calculé pour ce run")
    loaded = load_strategy((record.folder / STRATEGY_COPY).parent)
    if loaded.strategy is None:
        raise HTTPException(409, "copie de la stratégie du run illisible")
    plan = compile_plan(loaded.strategy)
    per = pl.read_parquet(folder / "sessions.parquet")
    columns = [c for c in ["universe", *stage_columns(plan), "actionable"] if c in per.columns]
    steps = [
        {
            "key": c,
            "label": _STEP_LABELS.get(c, c),
            "avg_per_session": round(float(per.get_column(c).mean() or 0.0), 2),  # pyright: ignore[reportArgumentType]
        }
        for c in dict.fromkeys(columns)
    ]
    most: list[str] = []
    log_path = folder / "funnel_log.parquet"
    if log_path.is_file():
        log = pl.read_parquet(log_path, columns=["stopped_at"]).drop_nulls()
        counts = log.group_by("stopped_at").len().sort("len", descending=True).head(3)
        most = [str(v) for v in counts.get_column("stopped_at").to_list()]
    return {"sessions": per.height, "steps": steps, "most_eliminating": most}


def _bounds(body: s.RunCreate) -> tuple[date, date]:
    touched = set(body.touched)
    p = body.periods
    if body.unlock_validation or "validation" in touched:
        end = p.validation.to
    elif "test" in touched:
        end = p.test.to
    else:
        end = p.train.to
    return p.train.from_, end


@runs.post(
    "",
    response_model=s.LaunchedRun,
    status_code=201,
    responses={
        403: {"model": s.ApiError, "description": "Période de validation verrouillée (D62)."},
        404: {"model": s.ApiError},
        409: {"model": s.ApiError, "description": "Plafond d'essais atteint ou version changée."},
        422: {"model": s.ApiError, "description": "Stratégie ou paramètres invalides."},
    },
)
def create_run(body: s.RunCreate, request: Request) -> dict[str, Any]:
    """Create a run and its job. The hard rules, the D62 lock and the trial budget are
    checked here (registry), whatever the application showed."""
    services = _services(request)
    config = services.config
    if body.strategy_id not in strategy_ids(config.strategies_root):
        raise HTTPException(404, f"stratégie {body.strategy_id} introuvable")
    start, end = _bounds(body)
    req = RunRequest(
        strategy_folder=config.strategies_root / body.strategy_id,
        start=start,
        end=end,
        capital=body.capital,
        cost_multiplier=body.cost_multiplier,
        engine_mode=body.engine,
        unlock_validation=body.unlock_validation,
        seed=body.seed,
    )
    try:
        prepared = services.registry.prepare(req, produces_results=config.produces_results)
    except RunRefused as exc:
        raise HTTPException(_STATUS[exc.kind], str(exc)) from exc
    version = prepared.strategy.meta.version
    if body.strategy_version is not None and body.strategy_version != version:
        raise HTTPException(
            409,
            f"la stratégie est en v{version}, pas en v{body.strategy_version} : "
            "rechargez-la avant de lancer",
        )
    warnings: list[str] = list(prepared.warnings)
    record = services.registry.register(prepared, command="api", warn=warnings.append)
    first = (
        f"run #{record.id} créé : {' + '.join(record.touched) or 'hors périodes'}, "
        f"{record.start} → {record.end}, coûts ×{record.cost_multiplier:g}"  # noqa: RUF001
    )
    state = initial_state(record.id, first)
    state["log"].extend(warnings)
    job = services.jobs.create(record.id, state)
    return {
        "run_id": str(record.id),
        "job_id": str(job.id),
        "counts_as_trial": prepared.would_count_as_trial,
        "warnings": warnings,
    }


_STATUS = {"invalid": 422, "locked": 403, "trials": 409, "changed": 409}


# --- jobs ----------------------------------------------------------------------------------

jobs = APIRouter(prefix="/jobs", tags=["jobs"])


def _job(services: Services, job_id: str) -> Job:
    job = services.jobs.get(int(job_id)) if job_id.isdigit() else None
    if job is None:
        raise HTTPException(404, f"job {job_id} introuvable")
    return job


@jobs.get("/{job_id}", response_model=s.JobProgress, responses={404: {"model": s.ApiError}})
def get_job(job_id: str, request: Request) -> dict[str, Any]:
    return _job(_services(request), job_id).message()


@jobs.delete("/{job_id}", response_model=s.JobProgress, responses={404: {"model": s.ApiError}})
def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    """Cancel a job: at once if queued, at the next step of the engine if running."""
    services = _services(request)
    job = _job(services, job_id)
    updated = services.jobs.request_cancel(job.id)
    assert updated is not None
    if updated.status == "cancelled":
        record = services.registry.get(updated.run_id)
        if record is not None and not record.finished:
            services.registry.finish(record.id, "cancelled")
    return updated.message()


# --- strategies ----------------------------------------------------------------------------

strategies = APIRouter(prefix="/strategies", tags=["strategies"])


def _strategy_summary(root: Path, strategy_id: str) -> dict[str, Any]:
    f = read_strategy(root, strategy_id)
    meta = f.meta
    try:
        path = f.path.relative_to(root.parent).as_posix()
    except ValueError:
        path = f.path.as_posix()
    return {
        "id": strategy_id,
        "name": str(meta.get("name", strategy_id)),
        "version": str(meta.get("version", "")),
        "status": str(meta.get("status", "")),
        "direction": str(meta.get("direction", "")),
        "scope": str(meta.get("scope", "")),
        "path": path,
        "family": f.family,
        "content_hash": f.content_hash,
    }


def _strategy_detail(root: Path, strategy_id: str) -> dict[str, Any]:
    f = read_strategy(root, strategy_id)
    return {
        **_strategy_summary(root, strategy_id),
        "yaml": f.text,
        "document": json_document(f.document),
    }


def _root(request: Request) -> Path:
    return _services(request).config.strategies_root


@strategies.get("", response_model=s.StrategyList)
def list_strategies(request: Request) -> dict[str, Any]:
    root = _root(request)
    return {"items": [_strategy_summary(root, i) for i in strategy_ids(root)]}


@strategies.get("/schema", response_model=dict[str, Any])
def get_strategy_schema() -> dict[str, Any]:
    """JSON Schema of the strategy format (`noam strategy schema`)."""
    return json_schema()


@strategies.get(
    "/{strategy_id}", response_model=s.StrategyDetail, responses={404: {"model": s.ApiError}}
)
def get_strategy(strategy_id: str, request: Request) -> dict[str, Any]:
    try:
        return _strategy_detail(_root(request), strategy_id)
    except StrategyNotFound as exc:
        raise HTTPException(404, f"stratégie {strategy_id} introuvable") from exc


@strategies.get(
    "/{strategy_id}/file",
    response_class=PlainTextResponse,
    responses={200: {"content": {"application/yaml": {}}}, 404: {"model": s.ApiError}},
)
def download_strategy(strategy_id: str, request: Request) -> PlainTextResponse:
    """The YAML file as saved, comments included."""
    try:
        f = read_strategy(_root(request), strategy_id)
    except StrategyNotFound as exc:
        raise HTTPException(404, f"stratégie {strategy_id} introuvable") from exc
    name = f"{strategy_id}-v{f.meta.get('version', '')}.strategy.yaml"
    return PlainTextResponse(
        f.text,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@strategies.post(
    "/{strategy_id}/validate",
    response_model=s.StrategyCheck,
    responses={404: {"model": s.ApiError}, 409: {"model": s.ApiError}},
)
def validate_strategy(strategy_id: str, body: s.StrategyEdit, request: Request) -> dict[str, Any]:
    """The file that `PUT` would write (comments kept, version bumped) and its issues
    (schema and hard rules). Writes nothing."""
    try:
        current = read_strategy(_root(request), strategy_id)
    except StrategyNotFound as exc:
        raise HTTPException(404, f"stratégie {strategy_id} introuvable") from exc
    if current.content_hash != body.base_hash:
        raise HTTPException(409, "le fichier a changé depuis le début de la modification")
    edited = apply_document(current, body.document)
    return {
        "ok": edited.ok,
        "changed": edited.changed,
        "version": edited.version,
        "yaml": edited.text,
        "issues": [_issue(i) for i in edited.issues],
    }


@strategies.put(
    "/{strategy_id}",
    response_model=s.StrategySaved,
    responses={
        404: {"model": s.ApiError},
        409: {"model": s.ApiError, "description": "Le fichier a changé entre-temps."},
        422: {"model": s.StrategyCheck, "description": "Stratégie invalide : rien n'est écrit."},
    },
)
def save_strategy(strategy_id: str, body: s.StrategyEdit, request: Request) -> Any:
    """Save an edited strategy as a new version of its file, comments kept. Refused if
    the result breaks the schema or loosens a hard rule."""
    root = _root(request)
    try:
        saved, edited = save_document(root, strategy_id, body.document, body.base_hash)
    except StrategyNotFound as exc:
        raise HTTPException(404, f"stratégie {strategy_id} introuvable") from exc
    except StrategyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    issues = [_issue(i) for i in edited.issues]
    if not edited.ok:
        check = s.StrategyCheck(
            ok=False,
            changed=edited.changed,
            version=edited.version,
            yaml=edited.text,
            issues=issues,
        )
        return JSONResponse(status_code=422, content=check.model_dump(mode="json"))
    if not edited.changed:
        raise HTTPException(409, "aucune modification à enregistrer")
    return {"strategy": _strategy_detail(root, saved.id), "issues": issues}


@strategies.post(
    "",
    response_model=s.StrategySaved,
    status_code=201,
    responses={
        404: {"model": s.ApiError},
        409: {"model": s.ApiError, "description": "Le fichier source a changé entre-temps."},
        422: {"model": s.StrategyCheck, "description": "Stratégie invalide : rien n'est écrit."},
    },
)
def create_new_strategy(body: s.StrategyCreate, request: Request) -> Any:
    """Save an edited copy of a strategy as a new strategy (new id, README with the
    hypothesis). The only way to change family (D72): the trial counter of a new family
    starts from zero."""
    root = _root(request)
    try:
        created, edited = create_strategy(
            root, body.source_id, body.document, body.base_hash, body.readme
        )
    except StrategyNotFound as exc:
        raise HTTPException(404, f"stratégie {body.source_id} introuvable") from exc
    except StrategyConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    issues = [_issue(i) for i in edited.issues]
    if created is None:
        check = s.StrategyCheck(
            ok=False,
            changed=edited.changed,
            version=edited.version,
            yaml=edited.text,
            issues=issues,
        )
        return JSONResponse(status_code=422, content=check.model_dump(mode="json"))
    return {"strategy": _strategy_detail(root, created.id), "issues": issues}


@strategies.get(
    "/{strategy_id}/sensitivity",
    response_model=s.FunnelSensitivity,
    responses={404: {"model": s.ApiError}},
)
def get_strategy_sensitivity(strategy_id: str, request: Request) -> dict[str, Any]:
    """How strict each criterion is, in counts of stocks, over the last pass A output of the
    strategy (near misses of the funnel log; no gain figure)."""
    try:
        return _services(request).market.sensitivity(strategy_id)
    except MarketNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


# --- market --------------------------------------------------------------------------------

market = APIRouter(prefix="/market", tags=["market"])


@market.get("/sessions", response_model=s.MarketSessions, responses={404: {"model": s.ApiError}})
def list_market_sessions(request: Request, strategy_id: str | None = None) -> dict[str, Any]:
    """Sessions of the last pass A output of the strategy (the first of `strategies/` with
    one by default)."""
    try:
        return _services(request).market.sessions(strategy_id)
    except MarketNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@market.get(
    "/sessions/{day}", response_model=s.MarketSession, responses={404: {"model": s.ApiError}}
)
def get_market_session(day: date, request: Request, strategy_id: str | None = None) -> Any:
    """Funnel of a session: regime (row of D-1), stages with a sample of the stocks each one
    removed and why, scans, ACTIONNABLE list with the values of its criteria (EXE-007)."""
    try:
        return _services(request).market.session(day, strategy_id)
    except MarketNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


# --- instruments ---------------------------------------------------------------------------

instruments = APIRouter(prefix="/instruments", tags=["instruments"])


@instruments.get("", response_model=s.InstrumentList, responses={404: {"model": s.ApiError}})
def search_instruments(
    request: Request, q: str = "", limit: int = Query(default=30, ge=1, le=200)
) -> dict[str, Any]:
    """Instruments whose symbol (any of their history) starts with `q`, or whose name holds
    it; delisted ones included (point-in-time universe)."""
    try:
        return {"items": _services(request).instruments.search(q, limit)}
    except InstrumentNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@instruments.get(
    "/{instrument_id}", response_model=s.InstrumentDetail, responses={404: {"model": s.ApiError}}
)
def get_instrument(
    instrument_id: str, request: Request, strategy_id: str | None = None
) -> dict[str, Any]:
    try:
        return _services(request).instruments.detail(instrument_id, strategy_id)
    except InstrumentNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@instruments.get(
    "/{instrument_id}/bars", response_model=s.BarSeries, responses={404: {"model": s.ApiError}}
)
def get_bars(
    instrument_id: str,
    request: Request,
    tf: Timeframe = "1d",
    prices: Prices = "session",
    from_: date | None = Query(
        default=None,
        alias="from",
        description="Intraday : première séance de la fenêtre (les dernières par défaut).",
    ),
    sessions: int | None = Query(
        default=None,
        ge=1,
        le=20,
        description="Intraday : séances de la fenêtre (5 m : 5, 1 m : 1).",
    ),
) -> dict[str, Any]:
    """Bars as traded by default, each at the scale of its session (`session`, D63
    corrections applied and marked), or split-adjusted to today (`adjusted`, ADR 0009)."""
    try:
        return _services(request).instruments.bars(instrument_id, tf, prices, from_, sessions)
    except InstrumentNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


# --- data ----------------------------------------------------------------------------------

data = APIRouter(prefix="/data", tags=["data"])


@data.get("/status", response_model=s.DataStatus, responses={404: {"model": s.ApiError}})
def get_data_status(request: Request) -> dict[str, Any]:
    """State of DATA_ROOT and quality by year (footers and listings, cached)."""
    try:
        return _services(request).data.status()
    except DataNotFound as exc:
        raise HTTPException(404, str(exc)) from exc


@data.post(
    "/verify",
    response_model=s.IntegrityReport,
    responses={409: {"model": s.ApiError, "description": "Une vérification est en cours."}},
)
def verify_data(request: Request) -> dict[str, Any]:
    """`noam data verify` (without --full): the raw archive against its listing, read-only;
    the report goes to DATA_ROOT/logs."""
    try:
        return _services(request).data.verify()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


# --- laboratory ----------------------------------------------------------------------------

lab = APIRouter(prefix="/lab", tags=["lab"])


def _reading(
    pivot: str = Query("pivot5", description="Un des pivots de `/lab/dataset`."),
    signal: s.LabSignal = Query(
        "ent", description="`ent` : premier signal accepté ; `sig` : premier signal, sans filtre."
    ),
    exclude_flagged: bool = Query(False, description="Écarter les trades marqués D63."),
) -> Reading:
    """The simulated trade that is read: a pivot and a signal."""
    return Reading(pivot, signal, exclude_flagged)


_READING = Depends(_reading)
_LAB_404: dict[int | str, dict[str, Any]] = {404: {"model": s.ApiError}}


@lab.get("/dataset", response_model=s.LabDataset, responses=_LAB_404)
def get_lab_dataset(request: Request) -> dict[str, Any]:
    """Period, pivots and dictionary of the dataset (ADR 0032), and the sessions to label."""
    return _services(request).lab.dataset()


@lab.get("/measures/{key}", response_model=s.LabMeasure, responses=_LAB_404)
def get_lab_measure(
    key: str,
    request: Request,
    reading: Reading = _READING,
    year: int | None = None,
    sa: float | None = None,
) -> dict[str, Any]:
    """Results of the simulated trades by decile of a measure; the bounds are those of the
    whole training, whatever the filter."""
    return _services(request).lab.measure(key, reading, year, sa)


@lab.get("/correlations", response_model=s.LabCorrelations, responses=_LAB_404)
def get_lab_correlations(request: Request) -> dict[str, Any]:
    return _services(request).lab.correlations()


@lab.get("/regime", response_model=s.LabMonthList, responses=_LAB_404)
def get_lab_regime(request: Request, reading: Reading = _READING) -> dict[str, Any]:
    """Sessions by size allowed at D-1 and results of the trades, by month. A session without
    any candidate is not in the dataset, hence not counted."""
    return _services(request).lab.months(reading)


@lab.get("/candidates", response_model=s.LabCandidateList, responses=_LAB_404)
def list_lab_candidates(
    request: Request,
    reading: Reading = _READING,
    session: date | None = None,
    month: str | None = Query(None, pattern=r"^\d{4}-\d{2}$", description="`AAAA-MM`."),
    status: s.LabStatus | None = None,
) -> dict[str, Any]:
    """Candidates by session then ticker, with the result of their simulated trade."""
    return _services(request).lab.candidates(reading, session, month, status)


@lab.get("/days/{instrument_id}/{session}", response_model=s.LabDay, responses=_LAB_404)
def get_lab_day(
    instrument_id: str, session: date, request: Request, reading: Reading = _READING
) -> dict[str, Any]:
    """A candidate on its day, its signals with their filters and its simulated trade."""
    services = _services(request)
    day = services.lab.day(instrument_id, session, reading)
    replay = cast(dict[str, Any] | None, day.get("replay"))
    bars = [] if replay is None else [*replay["daily"], *replay["intraday"]]
    last = max([session, *(date.fromisoformat(str(b["time"])[:10]) for b in bars)])
    services.reveals.bars_shown([(instrument_id, last)])
    return day


@lab.get("/review/{session}", response_model=s.ReviewCharts, responses=_LAB_404)
def get_lab_review(session: date, request: Request) -> dict[str, Any]:
    """Charts of a session to label, up to D-1: neither a later bar nor a result."""
    services = _services(request)
    review = services.lab.review(session)
    services.reveals.bars_shown(_last_bars(item) for item in review["items"])
    return review


@lab.get("/charts/{instrument_id}/{session}", response_model=s.ReviewChart, responses=_LAB_404)
def get_setup_chart(instrument_id: str, session: date, request: Request) -> dict[str, Any]:
    """The same stock on another session of the training, up to the session before (ADR 0105).
    Without measures on a day the funnel did not keep it."""
    services = _services(request)
    chart = services.lab.chart(instrument_id, session)
    services.reveals.bars_shown([_last_bars(chart)])
    return chart


def _last_bars(chart: dict[str, Any]) -> tuple[str, date]:
    """A chart to label shows its stock up to its last daily bar (D-1)."""
    daily = cast(list[dict[str, Any]], chart["daily"])
    last = date.fromisoformat(str(daily[-1]["time"])[:10]) if daily else date.min
    return str(chart["instrument_id"]), last


def _label_saved(label: SetupLabel) -> tuple[datetime, bool]:
    return label.labelled_at, label.rules_shown


def _note_saved(note: SetupNote) -> tuple[datetime, bool]:
    return note.noted_at, False


def _line_saved(line: DrawnLine) -> tuple[datetime, bool]:
    return line.drawn_at, False


def _marked[T: (SetupLabel, SetupNote, DrawnLine)](
    services: Services, items: Sequence[T], saved: Callable[[T], tuple[datetime, bool]]
) -> list[dict[str, Any]]:
    """What the owner made on the charts, with when the server ended their blind review
    (ADR 0105): blind only if saved before."""
    shown = services.reveals.first_shown((i.session, i.instrument_id) for i in items)
    out: list[dict[str, Any]] = []
    for item in items:
        at = shown.get((item.session, item.instrument_id))
        saved_at, told = saved(item)
        out.append({**asdict(item), "shown_at": at, "blind": not told and is_blind(saved_at, at)})
    return out


@lab.get("/labels", response_model=s.SetupLabelList)
def list_setup_labels(
    request: Request, session: date | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Labels of the setup review (ADR 0104), of one session or all of them."""
    services = _services(request)
    return {"items": _marked(services, services.labels.list(session), _label_saved)}


@lab.put(
    "/labels/{session}/{instrument_id}",
    response_model=s.SetupLabel,
    responses={422: {"model": s.ApiError, "description": "Séance hors entraînement (D62)."}},
)
def save_setup_label(
    session: date, instrument_id: str, body: s.SetupLabelIn, request: Request
) -> dict[str, Any]:
    """One answer per chart, kept in DATA_ROOT; a new one replaces the previous one."""
    try:
        services = _services(request)
        label = services.labels.save(
            session,
            instrument_id,
            symbol=body.symbol,
            answer=body.answer,
            rules_shown=body.rules_shown,
        )
        return _marked(services, [label], _label_saved)[0]
    except OutsideTraining as exc:
        raise HTTPException(422, str(exc)) from exc


@lab.delete(
    "/labels/{session}/{instrument_id}", status_code=204, responses={404: {"model": s.ApiError}}
)
def delete_setup_label(session: date, instrument_id: str, request: Request) -> None:
    if not _services(request).labels.delete(session, instrument_id):
        raise HTTPException(404, f"pas d'étiquette pour {instrument_id} le {session}")


@lab.get("/notes", response_model=s.SetupNoteList)
def list_setup_notes(
    request: Request, session: date | None = None
) -> dict[str, list[dict[str, Any]]]:
    """Quick labels and comments of the review (ADR 0105), of one session or all of them."""
    services = _services(request)
    return {"items": _marked(services, services.notes.list(session), _note_saved)}


@lab.put(
    "/notes/{session}/{instrument_id}",
    response_model=s.SetupNote,
    responses={422: {"model": s.ApiError, "description": "Séance hors entraînement (D62)."}},
)
def save_setup_note(
    session: date, instrument_id: str, body: s.SetupNoteIn, request: Request
) -> dict[str, Any]:
    """One note per chart, kept in DATA_ROOT; a new one replaces the previous one."""
    timing = None if body.timing is None else Timing(body.timing.seen, body.timing.sessions)
    try:
        services = _services(request)
        note = services.notes.save(
            session,
            instrument_id,
            symbol=body.symbol,
            comment=body.comment,
            tags=body.tags,
            timing=timing,
        )
        return _marked(services, [note], _note_saved)[0]
    except OutsideTraining as exc:
        raise HTTPException(422, str(exc)) from exc


@lab.delete(
    "/notes/{session}/{instrument_id}", status_code=204, responses={404: {"model": s.ApiError}}
)
def delete_setup_note(session: date, instrument_id: str, request: Request) -> None:
    if not _services(request).notes.delete(session, instrument_id):
        raise HTTPException(404, f"pas de note pour {instrument_id} le {session}")


@lab.get("/lines/{instrument_id}/{session}", response_model=s.PivotLines, responses=_LAB_404)
def get_pivot_lines(instrument_id: str, session: date, request: Request) -> dict[str, Any]:
    """Resistance lines on the bodies for a stock and a session D: start, end at D-1 and value
    at D. No bar of D is read. Serving them ends the blind review of the chart (ADR 0105)."""
    services = _services(request)
    lines = services.lab.lines(instrument_id, session)
    services.reveals.lines_shown(instrument_id, session)
    return lines


@lab.get("/drawn-lines", response_model=s.DrawnLineList)
def list_drawn_lines(
    request: Request, session: date | None = None, history: bool = False
) -> dict[str, list[dict[str, Any]]]:
    """Lines drawn by the owner on the charts to label, of one session or all of them: those in
    view, up to one per slot (resistance, low of the consolidation, wider support); with
    `history`, also those drawn again or erased, in their order."""
    services = _services(request)
    lines = services.drawn.list(session, history=history)
    return {"items": _marked(services, lines, _line_saved)}


@lab.put(
    "/drawn-lines/{session}/{instrument_id}",
    response_model=s.DrawnLine,
    responses={422: {"model": s.ApiError, "description": "Hors entraînement, ou points refusés."}},
)
def save_drawn_line(
    session: date, instrument_id: str, body: s.DrawnLineIn, request: Request
) -> dict[str, Any]:
    """One line per chart and slot (`kind`, `role`), kept in DATA_ROOT; a new one replaces the
    one of the same slot, which stays in the history."""
    first, second = (Point(p.date, p.price, p.snapped) for p in body.points)
    try:
        services = _services(request)
        line = services.drawn.save(
            session,
            instrument_id,
            symbol=body.symbol,
            points=(first, second),
            kind=body.kind,
            role=body.role,
        )
        return _marked(services, [line], _line_saved)[0]
    except LineRefused as exc:
        raise HTTPException(422, str(exc)) from exc


@lab.delete(
    "/drawn-lines/{session}/{instrument_id}",
    status_code=204,
    responses={404: {"model": s.ApiError}, 422: {"model": s.ApiError}},
)
def delete_drawn_line(
    session: date,
    instrument_id: str,
    request: Request,
    kind: s.DrawnLineKind = "resistance",
    role: s.DrawnSupportRole | None = None,
) -> None:
    """The line of this slot (the resistance by default) is no longer in view; it is kept."""
    try:
        found = _services(request).drawn.delete(session, instrument_id, kind, role)
    except LineRefused as exc:
        raise HTTPException(422, str(exc)) from exc
    if not found:
        raise HTTPException(
            404, f"pas de trait {kind} {role or ''} pour {instrument_id} le {session}"
        )


# --- replay review (D88, ADR 0107) -----------------------------------------------------------

_REPLAY_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": s.ApiError},
    409: {"model": s.ApiError, "description": "L'état a changé, ou ce pas n'est pas possible."},
    422: {"model": s.ApiError, "description": "Refusé par les règles du rejeu (ADR 0107)."},
}


@lab.get("/breakouts", response_model=s.BreakoutCheckList)
def list_breakout_checks(request: Request) -> dict[str, Any]:
    """The sample of the inventory of the breakouts to confirm, mixed and blind (ADR 0108)."""
    return {"items": _services(request).breakout_checks.list()}


@lab.get(
    "/breakouts/{check_id}", response_model=s.BreakoutCheck, responses={404: {"model": s.ApiError}}
)
def get_breakout_check(check_id: str, request: Request) -> dict[str, Any]:
    """The daily bars up to the session D included, never after."""
    return _services(request).breakout_checks.state(check_id)


@lab.put(
    "/breakouts/{check_id}/verdict",
    response_model=s.BreakoutCheck,
    responses={404: {"model": s.ApiError}},
)
def set_breakout_verdict(
    check_id: str, body: s.BreakoutVerdictIn, request: Request
) -> dict[str, Any]:
    """The owner's answer; a changed answer ends the previous one, kept."""
    return _services(request).breakout_checks.set_verdict(check_id, body.verdict, body.note)


@lab.get("/replays", response_model=s.ReplayList)
def list_replays(request: Request) -> dict[str, Any]:
    """The replays drawn on the widened funnel, training only, with their progress."""
    return {"items": _services(request).replays.list()}


@lab.get("/replays/{replay_id}", response_model=s.ReplayState, responses=_REPLAY_ERRORS)
def get_replay(replay_id: str, request: Request) -> dict[str, Any]:
    """What was revealed, never beyond; reveals nothing."""
    return _services(request).replays.state(replay_id)


@lab.post("/replays/{replay_id}/next", response_model=s.ReplayState, responses=_REPLAY_ERRORS)
def next_replay_step(
    replay_id: str, request: Request, body: s.ReplayNextIn | None = None
) -> dict[str, Any]:
    """One step: a 5-minute bar, the close of a 5-minute session (decided, or over), the
    opening in 5 minutes of a session watched by an armed alert, or the next daily bar. Each
    reveal is timestamped here."""
    expected = body or s.ReplayNextIn()
    return _services(request).replays.next(replay_id, expected.revealed, expected.intraday_revealed)


@lab.post("/replays/{replay_id}/advance", response_model=s.ReplayState, responses=_REPLAY_ERRORS)
def advance_replay(
    replay_id: str, request: Request, body: s.ReplayNextIn | None = None
) -> dict[str, Any]:
    """« Avancer jusqu'à l'alerte » in the open 5-minute session: the bars revealed one by
    one up to the first that crosses an armed alert (a resistance passed by one tick, never
    before 09:35; the low of the consolidation broken), else to the end of the session, which
    closes and shows its daily bar. The answer does not say beforehand which happens."""
    expected = body or s.ReplayNextIn()
    return _services(request).replays.advance(
        replay_id, expected.revealed, expected.intraday_revealed
    )


@lab.post(
    "/replays/{replay_id}/alerts/{alert_id}/disarm",
    response_model=s.ReplayState,
    responses=_REPLAY_ERRORS,
)
def disarm_replay_alert(replay_id: str, alert_id: int, request: Request) -> dict[str, Any]:
    """The owner disarms an armed alert (kept, with its end); its line stays in sight."""
    return _services(request).replays.disarm(replay_id, alert_id)


@lab.post("/replays/{replay_id}/marks", response_model=s.ReplayState, responses=_REPLAY_ERRORS)
def add_replay_mark(replay_id: str, body: s.ReplayMarkIn, request: Request) -> dict[str, Any]:
    """A mark on the last session shown (`consolidation_start`: any session shown)."""
    return _services(request).replays.add_mark(replay_id, body.model_dump())


@lab.delete(
    "/replays/{replay_id}/marks/{mark_id}",
    response_model=s.ReplayState,
    responses=_REPLAY_ERRORS,
)
def delete_replay_mark(replay_id: str, mark_id: int, request: Request) -> dict[str, Any]:
    """The mark no longer counts (kept, with its end); 409 if a 5-minute session depends on
    it."""
    return _services(request).replays.delete_mark(replay_id, mark_id)


@lab.put("/replays/{replay_id}/decision", response_model=s.ReplayState, responses=_REPLAY_ERRORS)
def decide_replay(replay_id: str, body: s.ReplayDecisionIn, request: Request) -> dict[str, Any]:
    """Entry or no entry on the open 5-minute session; a new decision replaces the last one
    (all are kept)."""
    return _services(request).replays.decide(replay_id, body.model_dump())


# --- application ---------------------------------------------------------------------------


def create_app(config: ApiConfig) -> FastAPI:
    engine = open_engine(config.db_url)
    market_views = MarketViews(config.data_root, config.strategies_root)
    services = Services(
        config,
        Registry(engine, config.data_root, config.clock),
        JobStore(engine, config.clock),
        market_views,
        InstrumentViews(config.data_root, market_views),
        DataViews(config.data_root, config.clock),
        LabelStore(engine, config.clock),
        DrawnLineStore(engine, config.clock),
        NoteStore(engine, config.clock),
        RevealStore(engine, config.clock),
        LabViews(config.data_root, config.strategies_root),
        ReplayStore(
            engine,
            config.clock,
            xnys(),
            config.data_root,
            lambda n: dataset_store(config.data_root, n),
        ),
        BreakoutCheckStore(
            engine, config.clock, xnys(), lambda n: dataset_store(config.data_root, n)
        ),
    )
    app = FastAPI(
        # operationId = name of the route function: names of the generated Dart client
        generate_unique_id_function=lambda route: route.name,
        title="NOAM",
        version=__version__,
        description=(
            "API locale de NOAM (P1-14). Les hard rules, le verrou de la période de "
            "validation et le compteur d'essais (D62) sont appliqués ici, jamais seulement "
            "dans l'application. Progression d'un job : WebSocket `/ws/jobs/{job_id}` "
            "(messages JobProgress)."
        ),
    )
    app.state.services = services
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.cors_origins),
        allow_origin_regex=LOCAL_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )

    def lab_not_found(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    app.add_exception_handler(LabNotFound, lab_not_found)
    app.add_exception_handler(ReplayNotFound, lab_not_found)
    app.add_exception_handler(CheckNotFound, lab_not_found)

    def replay_refused(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    def replay_conflict(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    app.add_exception_handler(ReplayRefused, replay_refused)
    app.add_exception_handler(ReplayConflict, replay_conflict)

    @app.get("/health", response_model=s.Health, tags=["system"])
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "version": __version__,
            "data_root": str(config.data_root),
            "data_root_present": config.data_root.is_dir(),
            "worker_jobs_running": len(services.jobs.running()),
        }

    app.include_router(runs)
    app.include_router(jobs)
    app.include_router(strategies)
    app.include_router(market)
    app.include_router(instruments)
    app.include_router(data)
    app.include_router(lab)

    @app.websocket("/ws/jobs/{job_id}")
    async def watch_job(websocket: WebSocket, job_id: str) -> None:
        """JobProgress messages until the job ends (one per change)."""
        await websocket.accept()
        last: dict[str, Any] | None = None
        try:
            while True:
                job = (
                    await run_in_threadpool(services.jobs.get, int(job_id))
                    if job_id.isdigit()
                    else None
                )
                if job is None:
                    await websocket.close(code=4404, reason=f"job {job_id} introuvable")
                    return
                message = job.message()
                if message != last:
                    await websocket.send_json(message)
                    last = message
                if job.finished:
                    await websocket.close()
                    return
                await asyncio.sleep(config.ws_poll_s)
        except WebSocketDisconnect:
            return

    return app


def openapi_document(app: FastAPI) -> dict[str, Any]:
    return app.openapi()
