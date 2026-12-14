"""Request and response models of the API (OpenAPI → `app/openapi.json`).

They follow the contract the application was built on (`app/assets/fixtures/README.md`):
snake_case keys, UTC instants, session dates `YYYY-MM-DD`, ratios as fractions, results in
R, lists wrapped in `{"items": [...]}` or `{"points": [...]}`. The fixtures are checked
against these models (tests/unit/api/test_contract.py).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

RunStatus = Literal["queued", "running", "succeeded", "partial", "failed", "cancelled"]
PeriodName = Literal["train", "test", "validation"]
EngineMode = Literal["fast", "reference"]
PhaseState = Literal["waiting", "running", "done"]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- runs ----------------------------------------------------------------------------------


class StrategyRef(Model):
    id: str
    name: str
    version: str
    hash: str = Field(description="Hash du contenu de la stratégie (commentaires exclus).")
    family: str = Field(description="Famille du compteur d'essais (meta.family, D62, D72).")


class RunPeriod(Model):
    start: date
    end: date
    touched: list[PeriodName]


class RunHeadline(Model):
    trades: int
    expectancy_r: float
    profit_factor: float
    cagr: float
    max_drawdown: float


class RunSummary(Model):
    id: str
    status: RunStatus
    strategy: StrategyRef
    git_commit: str | None
    data_version: str | None
    created_at: datetime
    finished_at: datetime | None
    period: RunPeriod
    counts_as_trial: bool
    validation_unlocked: bool
    family_trial_count: int
    capital: float
    cost_multiplier: float
    seed: int
    progress: float | None
    error: str | None
    headline: RunHeadline | None = Field(
        description="Seulement pour un run avec résultats chiffrés (passe C) ; null sinon."
    )
    engine: EngineMode = "fast"
    job_id: str | None = None


class RunList(Model):
    items: list[RunSummary]


class Benchmark(Model):
    symbol: str
    cagr: float


class RunMetrics(Model):
    trades: int
    trades_per_month: float
    expectancy_r: float
    win_rate: float
    avg_win_r: float
    avg_loss_r: float
    profit_factor: float
    cagr: float
    max_drawdown: float
    max_drawdown_date: date | None
    max_underwater_sessions: int
    sharpe: float
    sortino: float
    exposure: float
    avg_holding_sessions: float
    cost_per_trade: float
    non_executions: int
    benchmark: Benchmark | None


class YearStats(Model):
    year: int
    trades: int
    win_rate: float | None
    expectancy_r: float | None
    # `return` is a Python keyword
    return_: float = Field(alias="return")
    max_drawdown: float

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class RegimeStats(Model):
    size_multiplier: float
    trades: int
    win_rate: float | None
    expectancy_r: float | None


class RunDetail(RunSummary):
    metrics: RunMetrics | None = None
    by_year: list[YearStats] = Field(default_factory=lambda: list[YearStats]())
    by_regime: list[RegimeStats] = Field(default_factory=lambda: list[RegimeStats]())
    notes: list[str] = Field(default_factory=lambda: list[str]())


class Trade(Model):
    trade_id: str
    instrument_id: str
    symbol: str
    setup: str
    entry_time: datetime
    entry_price: float
    initial_stop: float
    exit_time: datetime
    exit_price: float
    exit_reason: str
    holding_sessions: int
    shares: int
    size_multiplier: float
    result_r: float
    pnl: float


class TradeList(Model):
    items: list[Trade]


class EquityPoint(Model):
    date: date
    equity: float
    drawdown: float
    benchmark: float


class EquityCurve(Model):
    points: list[EquityPoint]


class FunnelStep(Model):
    key: str
    label: str
    avg_per_session: float


class FunnelStats(Model):
    sessions: int
    steps: list[FunnelStep]
    most_eliminating: list[str]


class DateRange(Model):
    from_: date = Field(alias="from")
    to: date

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class RunPeriods(Model):
    warmup_sessions: int = 0
    train: DateRange
    test: DateRange
    validation: DateRange


class RunCreate(Model):
    """Body of `POST /runs`. The run covers `train.from` to the end of the last period
    asked for (`touched`). The periods sent only bound the run: the D62 lock is checked
    against the periods of the strategy file, on the server."""

    strategy_id: str
    strategy_version: str | None = None
    capital: float = 10_000.0
    cost_multiplier: float = 1.0
    engine: EngineMode = "fast"
    periods: RunPeriods
    touched: list[PeriodName] = Field(default_factory=lambda: list[PeriodName](["train"]))
    unlock_validation: bool = False
    seed: int | None = None


class LaunchedRun(Model):
    run_id: str
    job_id: str
    counts_as_trial: bool = Field(
        description="Le run comptera comme essai s'il produit des résultats chiffrés (D62)."
    )
    warnings: list[str]


class PhaseProgress(Model):
    key: str
    label: str
    state: PhaseState
    progress: float
    detail: str


class JobProgress(Model):
    """A message of `WS /ws/jobs/{id}` (also `GET /jobs/{id}`)."""

    job_id: str
    run_id: str
    status: RunStatus
    progress: float
    remaining_s: float | None
    phases: list[PhaseProgress]
    counters: dict[str, int]
    equity: list[float]
    log: list[str]
    error: str | None = None


# --- strategies ----------------------------------------------------------------------------


class StrategySummary(Model):
    id: str
    name: str
    version: str
    status: str
    direction: str
    scope: str
    path: str
    family: str | None = Field(description="meta.family (D72).")
    content_hash: str | None = Field(
        default=None, description="À renvoyer en `base_hash` pour enregistrer une modification."
    )


class StrategyList(Model):
    items: list[StrategySummary]


class StrategyDetail(StrategySummary):
    yaml: str = Field(description="Le fichier tel qu'écrit, commentaires compris.")
    document: dict[str, Any] = Field(
        description='Le même en JSON, formes abrégées développées ({"when": ...}).'
    )


class StrategyEdit(Model):
    """Body of `POST /strategies/{id}/validate` and `PUT /strategies/{id}`."""

    base_hash: str = Field(description="`content_hash` de la version modifiée.")
    document: dict[str, Any]


class StrategyCreate(Model):
    """Body of `POST /strategies`: an edited copy of `source_id` saved under the new
    `document.meta.id`, with its README (the hypothesis). Needed to change family (D72)."""

    source_id: str
    base_hash: str = Field(description="`content_hash` de la version source.")
    document: dict[str, Any]
    readme: str = Field(description="README.md de la nouvelle stratégie : son hypothèse.")


class IssueOut(Model):
    level: Literal["error", "warning"]
    where: str
    message: str


class StrategyCheck(Model):
    ok: bool
    changed: bool
    version: str
    yaml: str = Field(description="Le fichier qui serait enregistré, commentaires conservés.")
    issues: list[IssueOut]


class StrategySaved(Model):
    strategy: StrategyDetail
    issues: list[IssueOut]


class ApiError(Model):
    detail: str


class Health(Model):
    status: Literal["ok"]
    version: str
    data_root: str
    data_root_present: bool
    worker_jobs_running: int
