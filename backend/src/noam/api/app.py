"""FastAPI application of P1-14 (ARCHITECTURE §7; ADR 0019).

Served on 127.0.0.1 only, without authentication (P1: a single local user). Browser
requests are accepted from the local origins only (the Flutter web app).
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl
from fastapi import APIRouter, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from noam import __version__
from noam.api import schemas as s
from noam.api.jobs import Job, JobStore, initial_state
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
from noam.core.clock import Clock, SystemClock
from noam.engine.funnel import compile_plan
from noam.engine.pass_a import stage_columns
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

# the engine only computes passes A and B for now (P1-10, P1-11 and P1-13 to come)
PRODUCES_RESULTS = False


@dataclass(frozen=True)
class ApiConfig:
    data_root: Path
    db_url: str
    strategies_root: Path = field(default_factory=lambda: REPO_ROOT / "strategies")
    clock: Clock = field(default_factory=SystemClock)
    ws_poll_s: float = 0.5
    produces_results: bool = PRODUCES_RESULTS


@dataclass
class Services:
    config: ApiConfig
    registry: Registry
    jobs: JobStore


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
    detail["notes"] = notes
    return detail


@runs.get("/{run_id}/trades", response_model=s.TradeList, responses={404: {"model": s.ApiError}})
def get_run_trades(run_id: str, request: Request) -> dict[str, Any]:
    record = _record(_services(request), run_id)
    path = _results_file(record, "trades.json")
    return json.loads(path.read_text(encoding="utf-8")) if path else {"items": []}


@runs.get("/{run_id}/equity", response_model=s.EquityCurve, responses={404: {"model": s.ApiError}})
def get_run_equity(run_id: str, request: Request) -> dict[str, Any]:
    record = _record(_services(request), run_id)
    path = _results_file(record, "equity.json")
    return json.loads(path.read_text(encoding="utf-8")) if path else {"points": []}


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


# --- application ---------------------------------------------------------------------------


def create_app(config: ApiConfig) -> FastAPI:
    engine = open_engine(config.db_url)
    services = Services(
        config,
        Registry(engine, config.data_root, config.clock),
        JobStore(engine, config.clock),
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
        allow_origin_regex=LOCAL_ORIGINS,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Content-Type"],
    )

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
