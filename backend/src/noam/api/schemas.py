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
DrawdownLevel = Literal["START", "DD1", "DD2", "DD3", "DD4"]
ProfileName = Literal["constant_risk", "defensive"]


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


class CompanionProfile(Model):
    """Defensive profile computed alongside the reference one (D77): comparison only."""

    profile: ProfileName
    metrics: RunMetrics
    by_year: list[YearStats]
    by_regime: list[RegimeStats]


class RunDetail(RunSummary):
    # D77: `metrics`, `by_year`, `by_regime` and the headline are those of this profile, the
    # only one the verdict reads; None without figures.
    profile: ProfileName | None = None
    metrics: RunMetrics | None = None
    by_year: list[YearStats] = Field(default_factory=lambda: list[YearStats]())
    by_regime: list[RegimeStats] = Field(default_factory=lambda: list[RegimeStats]())
    companion: CompanionProfile | None = None
    notes: list[str] = Field(default_factory=lambda: list[str]())


# --- verdict (P1-17, D64, ADR 0029) --------------------------------------------------------

CriterionStatus = Literal["met", "not_met", "not_evaluated"]


class VerdictStrategy(Model):
    id: str
    name: str
    version: str
    hash: str


class VerdictPeriod(Model):
    start: date
    end: date


class VerdictCriterion(Model):
    """One criterion of D64. `value` in `unit`; `companion_value`: defensive profile."""

    id: int
    key: str
    label: str
    unit: Literal["trades", "r", "ratio", "fraction", "months"]
    operator: Literal[">=", ">", "<="]
    threshold: float
    value: float | None
    status: CriterionStatus
    companion_value: float | None


class Interval(Model):
    low: float
    high: float


class VerdictInterval(Model):
    """Intervals of the expectancy (R): by trade (criterion 3), by entry month (information)."""

    level: float
    samples: int
    by_trade: Interval | None
    by_month: Interval | None


class WithoutBest(Model):
    removed: int
    removed_r: list[float]
    expectancy_r: float | None


class UnderwaterSpan(Model):
    start: date
    end: date
    recovered: bool
    days: int


class StressStats(Model):
    trades: int
    expectancy_r: float | None
    profit_factor: float | None


class StressRow(StressStats):
    """Pass C replayed at `multiplier` x costs; `same_trades`: the trades of the run repriced."""

    multiplier: float
    same_trades: StressStats
    companion: StressStats | None


class DrawStats(Model):
    """Pass C on each random draw; `beaten`: share of the draws under the strategy."""

    draws: int
    beaten: float | None
    mean_expectancy_r: float
    quantiles_r: dict[str, float]  # p5, p25, p50, p75, p90, p95
    median_trades: float
    median_entries: float
    expectancies_r: list[float]


class RandomEntry(Model):
    k_atr: float
    valid_sessions: int
    windows: int
    possible_entries: int
    random_open: DrawStats  # criterion 9
    first_trigger: DrawStats  # information


class VerdictCompanion(Model):
    profile: str
    metrics: RunMetrics | None
    interval: Interval | None
    underwater: UnderwaterSpan | None
    shadow_trades: int
    sessions_by_level: dict[str, int]


class RunVerdict(Model):
    schema_version: int
    run_id: str
    outcome: CriterionStatus
    strategy: VerdictStrategy
    period: VerdictPeriod
    capital: float
    profile: str
    seed: int
    git_commit: str | None
    data_version: str | None
    criteria: list[VerdictCriterion]
    metrics: RunMetrics
    by_year: list[YearStats]
    by_regime: list[RegimeStats]
    interval: VerdictInterval
    without_best: WithoutBest
    underwater: UnderwaterSpan | None
    stress: list[StressRow]
    random_entry: RandomEntry
    companion: VerdictCompanion | None


class Trade(Model):
    trade_id: str
    instrument_id: str
    symbol: str
    setup: str
    entry_time: datetime
    entry_price: float
    initial_stop: float
    exit_time: datetime
    exit_price: float | None = Field(description="null pour un trade à blanc (aucune vente).")
    exit_reason: str
    holding_sessions: int
    shares: int
    size_multiplier: float
    result_r: float
    pnl: float
    # D76: a signal refused only for the budget of the drawdown level (or the cost check)
    # is followed without capital (shares 0, pnl 0); its r counts for the levels (MM-004).
    shadow: bool = False
    # Raw Open of the fill minute (ADR 0027): `entry_price` - `fill_price` is the slippage of
    # the entry. None when the run does not have it.
    fill_price: float | None = None
    # Slippage rate of the liquidity tier of the title (D24), in basis points, at costs x1
    # (ADR 0029). None when the run does not have it.
    slippage_bps: float | None = None


class TradeList(Model):
    items: list[Trade]


class EquityPoint(Model):
    date: date
    equity: float
    drawdown: float
    benchmark: float
    # Drawdown level (MM-004) at the session close, defensive profile only (D77).
    level: DrawdownLevel | None = None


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


class RunDifference(Model):
    key: str = Field(description="Réglage ou chemin du YAML (`risk.sizing.base_pct`).")
    values: list[Any] = Field(description="Une valeur par run, dans l'ordre de `items`.")


class SkippedRun(Model):
    id: str
    reason: str


class FamilyTrials(Model):
    family: str
    trials_used: int


class RunComparison(Model):
    """`GET /runs/compare?ids=`: the runs with figures, in the order asked for. The
    comparison itself (equity, common trades) is drawn by the application."""

    items: list[RunDetail]
    skipped: list[SkippedRun]
    differences: list[RunDifference]
    families: list[FamilyTrials]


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


# --- market (pass A outputs, ADR 0020) ------------------------------------------------------

Verdict = Literal["TRUE", "FALSE", "UNKNOWN", "NOT_APPLICABLE"]


class StrategyName(Model):
    id: str
    name: str
    version: str


class MarketSessions(Model):
    strategy: StrategyName
    strategy_current: bool = Field(
        default=True,
        description="Faux si la sortie de la passe A vient d'une autre version de la stratégie.",
    )
    from_: date | None = Field(default=None, alias="from")
    to: date | None = None
    items: list[date]

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class PieceCheck(Model):
    text: str
    verdict: Verdict
    values: dict[str, float | None]


class RuleCheck(Model):
    """A rule evaluated for a stock at a session, with its operands (EXE-007)."""

    id: str
    label: str
    verdict: Verdict
    value: float | str | None = None
    unit: str | None = None
    when: str | None = None
    pieces: list[PieceCheck] | None = None


class MacroEvent(Model):
    event: str
    date: date
    blocked_session: date | None = None
    rule: str | None = None


class RegimeSnapshot(Model):
    """Regime of the session, read on the row of D-1. The SA multiplier is set minute by
    minute in passes B and C: null in pass A."""

    kind: str | None = None
    outcome: str | None = None
    size_multiplier: float | None
    unfavorable: int | None
    conditions: int
    unknown: bool = False
    blocked: bool = False
    vix: float | None
    vix_max: float | None
    indices_above: int | None
    indices: list[str]
    extension_atr: float | None
    extension_max: float | None
    next_macro: MacroEvent | None = None


class Elimination(Model):
    symbol: str
    failed: list[RuleCheck]


class FunnelStage(Model):
    key: str
    label: str
    count: int
    note: str
    eliminated: list[Elimination] = Field(
        default_factory=lambda: list[Elimination](),
        description="Un échantillon des titres éliminés à cet étage, pas tous.",
    )


class ScanContribution(Model):
    label: str
    count: int


class EarningsRef(Model):
    date: date
    form: str


class ActionableStock(Model):
    rank: int
    symbol: str
    instrument_id: str
    scans: list[str]
    ext50: float | None
    adr20: float | None
    rs25: float | None
    pivot: float | None
    base_sessions: int | None
    base_depth_adr: float | None
    bonus: float | None = None
    earnings: EarningsRef | None = None
    checks: list[RuleCheck]


class OutputPeriod(Model):
    from_: date = Field(alias="from")
    to: date

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class MarketSession(Model):
    date: date
    strategy: StrategyName
    strategy_current: bool = True
    period: OutputPeriod | None = None
    regime: RegimeSnapshot
    steps: list[FunnelStage]
    scan_contributions: list[ScanContribution]
    actionable: list[ActionableStock]


class CriterionSensitivity(Model):
    id: str
    label: str
    threshold: str
    stage: str | None = None
    sole_failure: float = Field(
        description="Part des quasi-retenus (un seul critère en échec) dont c'est le critère."
    )
    near_misses: int | None = None
    actionable_median_relaxed: int = Field(
        description="Médiane d'ACTIONNABLE par séance sans ce critère (bornée par le classement)."
    )
    note: str | None = None


class FunnelSensitivity(Model):
    strategy_id: str
    strategy_current: bool = True
    from_: date = Field(alias="from")
    to: date
    sessions: int | None = None
    near_misses: int | None = None
    actionable_median: int
    items: list[CriterionSensitivity]

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


# --- instruments and data (ADR 0020) --------------------------------------------------------


class InstrumentRef(Model):
    id: str
    symbol: str
    name: str
    exchange: str
    type: str | None = None
    delisted_at: date | None = None


class InstrumentList(Model):
    items: list[InstrumentRef]


class TickerSpan(Model):
    symbol: str
    from_: date = Field(alias="from")
    to: date

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class SplitEvent(Model):
    date: date
    ratio: str = Field(description="Nouvelles actions : anciennes (`10:1`).")
    factor: float | None = None


class EarningsEvent(Model):
    date: date
    form: str
    timing: str | None = None


class DataCorrection(Model):
    date: date
    time: datetime | None = Field(default=None, description="Barre minute corrigée (UTC).")
    field: str
    raw: float
    corrected: float
    reason: str


class FunnelPresence(Model):
    from_: date = Field(alias="from")
    to: date
    level: Literal["universe", "watchlist", "actionable"]

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class InstrumentDetail(Model):
    id: str
    symbol: str
    name: str
    exchange: str
    type: str
    cik: str | None = None
    tickers: list[TickerSpan] | None = None
    listed_since: date
    listed_before_data: bool
    delisted_at: date | None
    sic: str | None
    dvol20: float | None
    splits: list[SplitEvent]
    earnings: list[EarningsEvent]
    corrections: list[DataCorrection]
    coverage: dict[Literal["1d", "5m", "1m"], DateRange]
    funnel: list[FunnelPresence]


class Bar(Model):
    time: str = Field(description="Séance `YYYY-MM-DD` (1d) ou ouverture de la barre en UTC.")
    open: float
    high: float
    low: float
    close: float
    volume: int
    corrected: bool = Field(default=False, description="Barre touchée par une correction D63.")


class BarSeries(Model):
    instrument_id: str
    symbol: str
    tf: Literal["1d", "5m", "1m"]
    prices: Literal["session", "adjusted", "raw"] = "session"
    bars: list[Bar]


class IntegrityReport(Model):
    ok: bool
    checked_at: datetime | None
    problems: list[str]
    report: str | None = Field(default=None, description="Fichier du rapport dans logs/.")


class DataCoverage(Model):
    sessions: int
    from_: date = Field(alias="from")
    to: date

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class MinuteBase(Model):
    size_gb: float
    bars: int


class InstrumentCount(Model):
    count: int
    delisted_included: bool


class EarningsCount(Model):
    count: int
    forms: list[str]


class MacroCount(Model):
    count: int
    types: list[str]


class YearQuality(Model):
    year: int
    sessions: int
    universe_per_session: int
    minute_bars: int
    bad_ticks_fixed: int
    earnings_known: float
    jumps_excluded: int


class DataStatus(Model):
    data_root: str
    updated_at: datetime
    coverage: DataCoverage
    minute: MinuteBase
    instruments: InstrumentCount
    earnings: EarningsCount
    macro: MacroCount
    integrity: IntegrityReport
    quality: list[YearQuality]


# --- laboratory (ADR 0104) -----------------------------------------------------------------

SetupAnswer = Literal["yes", "no", "maybe"]


class SetupLabel(Model):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    session: date = Field(description="Séance D ; le graphique jugé finit à D-1.")
    instrument_id: str
    symbol: str
    answer: SetupAnswer
    rules_shown: bool = Field(
        description="Dit par l'application : détail du moteur ou bougie de D déjà vus."
    )
    labelled_at: datetime
    shown_at: datetime | None = Field(
        description="Première fois que le serveur a montré, pour ce titre, les droites du "
        "moteur pour D ou la bougie de D ; `null` tant qu'il ne l'a pas fait (ADR 0105)."
    )
    blind: bool = Field(
        description="Enregistrée avant `shown_at`, sans `rules_shown` : seul ce qui est à "
        "l'aveugle sert au réglage du détecteur (D85)."
    )


class SetupLabelList(Model):
    items: list[SetupLabel]


class SetupLabelIn(Model):
    symbol: str = Field(min_length=1, max_length=16)
    answer: SetupAnswer
    rules_shown: bool


SetupTag = Literal["ascending_flag", "descending_flag", "flat_base", "triangle", "other"]


class SetupTiming(Model):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    seen: Literal["too_early", "too_late"] = Field(
        description="Le bon jour vient après D (`too_early`) ou est déjà passé (`too_late`)."
    )
    sessions: int = Field(ge=1, le=30, description="Séances entre D et le bon jour.")


class SetupNoteIn(Model):
    symbol: str = Field(min_length=1, max_length=16)
    comment: str = Field("", max_length=2000)
    tags: list[SetupTag] = Field(default_factory=list[SetupTag])
    timing: SetupTiming | None = None


class SetupNote(Model):
    """Quick labels and comment of a chart of the review (D84, ADR 0105)."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    session: date = Field(description="Séance D ; le graphique finit à D-1.")
    instrument_id: str
    symbol: str
    comment: str
    tags: list[SetupTag]
    timing: SetupTiming | None
    noted_at: datetime
    shown_at: datetime | None = Field(
        description="Première fois que le serveur a montré, pour ce titre, les droites du "
        "moteur pour D ou la bougie de D ; `null` tant qu'il ne l'a pas fait (ADR 0105)."
    )
    blind: bool = Field(
        description="Enregistré avant `shown_at` : seul ce qui est à l'aveugle sert au réglage "
        "du détecteur (D85)."
    )


class SetupNoteList(Model):
    items: list[SetupNote]


class LinePoint(Model):
    model_config = ConfigDict(extra="forbid", from_attributes=True)

    date: date
    price: float = Field(gt=0, allow_inf_nan=False)


class DrawnPoint(LinePoint):
    """Point of a line drawn by the owner."""

    snapped: bool | None = Field(
        default=None,
        description="Point aimanté sur une bougie (`true`) ou posé libre au prix du curseur "
        "(`false`) ; `null` pour les traits enregistrés avant ce drapeau (ADR 0105).",
    )


DrawnLineKind = Literal["resistance", "support"]
DrawnSupportRole = Literal["consolidation_low", "wider"]


class DrawnLine(Model):
    """Line drawn by the owner on a chart to label (D84): the resistance, or one of the two
    supports (ADR 0106, 23/12/2026)."""

    model_config = ConfigDict(extra="forbid", from_attributes=True)

    session: date = Field(description="Séance D ; le graphique finit à D-1.")
    instrument_id: str
    symbol: str
    start: DrawnPoint
    end: DrawnPoint
    drawn_at: datetime
    shown_at: datetime | None = Field(
        description="Première fois que le serveur a montré, pour ce titre, les droites du "
        "moteur pour D ou la bougie de D ; `null` tant qu'il ne l'a pas fait (ADR 0105)."
    )
    blind: bool = Field(
        description="Tracé avant `shown_at` : seul ce qui est à l'aveugle sert au réglage "
        "du détecteur (D85)."
    )
    kind: DrawnLineKind = Field(
        description="Résistance ou support ; les traits d'avant le 23/12 sont des résistances."
    )
    role: DrawnSupportRole | None = Field(
        description="Pour un support : bas de la consolidation ou support large ; `null` pour "
        "une résistance."
    )
    id: int | None = None
    ended_at: datetime | None = Field(
        default=None, description="Avec `history` : quand le trait a cessé d'être en vue."
    )
    ended: Literal["replaced", "deleted"] | None = Field(
        default=None, description="Avec `history` : retracé ou effacé ; `null` s'il est en vue."
    )


class DrawnLineList(Model):
    items: list[DrawnLine]


class DrawnLineIn(Model):
    symbol: str = Field(min_length=1, max_length=16)
    kind: DrawnLineKind = "resistance"
    role: DrawnSupportRole | None = Field(
        default=None, description="Obligatoire pour un support, absent pour une résistance."
    )
    points: list[DrawnPoint] = Field(
        min_length=2,
        max_length=2,
        description="Deux points du graphique, dans n'importe quel ordre, prix à l'échelle de D.",
    )


class PivotLine(Model):
    """Resistance line on the bodies (ADR 0033): v0 from the top of the impulse, v1 the last
    segment of the envelope of the bodies (D86)."""

    key: str = Field(
        description="Pivot du jeu de données : `pivot_line5`, `pivot_line10` (v0) ou "
        "`pivot_line_v1` (v1)."
    )
    scale: int = Field(
        description="v0 : échelle de l'impulsion ; v1 : fenêtre de l'enveloppe ; en séances."
    )
    start: LinePoint = Field(
        description="v0 : au sommet de l'impulsion ; v1 : au premier sommet du dernier segment."
    )
    end: LinePoint = Field(description="À D-1.")
    value: float = Field(description="Valeur de la droite prolongée jusqu'à D : le pivot.")
    slope_adr: float = Field(description="Pente, en ADR par séance.")
    touches: int = Field(description="Corps à 0,1 ADR ou moins de la droite.")


class PivotLines(Model):
    instrument_id: str
    session: date = Field(description="Séance D ; les prix sont à son échelle.")
    lines: list[PivotLine] = Field(
        description="Une échelle sans impulsion connue est absente ; v1 manque si une valeur "
        "manque."
    )


# views of the dataset: the training only (D62), read by `noam.lab`

LabStatus = Literal["trade", "rejected", "no_breakout"]
LabSignal = Literal["ent", "sig"]
LabMark = Literal["hr03", "hr04", "at_stop", "flagged"]


class LabColumn(Model):
    name: str
    group: str
    unit: str
    text: str
    known_at: Literal["D-1", "open", "09:35", "entry", "after"]


class LabDataset(Model):
    version: str
    period: DateRange
    rows: int
    pivots: list[str]
    reviewed_sessions: list[date] = Field(
        description="Séances à étiqueter, tirées par le moteur (`noam lab sessions`)."
    )
    dictionary: list[LabColumn]


class LabSetAside(Model):
    """Trades left out of the results, each counted once, in this order."""

    hard_rules: int
    at_stop: int
    flagged: int


class LabBin(Model):
    rank: int
    from_: float = Field(alias="from")
    to: float
    candidates: int
    trades: int
    win_rate: float | None
    expectancy_r: float | None
    expectancy_se: float | None

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class LabMeasure(Model):
    key: str
    year: int | None
    sa: float | None
    missing: int
    set_aside: LabSetAside
    flagged: int
    bins: list[LabBin]


class LabCorrelations(Model):
    method: Literal["spearman"]
    candidates: int = Field(description="Lignes où toutes les mesures sont connues.")
    keys: list[str]
    matrix: list[list[float | None]]


class LabMonth(Model):
    month: str = Field(description="`AAAA-MM`.")
    sessions_by_size: dict[str, int]
    blocked: int
    trades: int
    set_aside: int
    expectancy_r: float | None


class LabMonthList(Model):
    months: list[LabMonth]


class LabCandidate(Model):
    instrument_id: str
    ticker: str
    session: date
    sa_d1: float | None
    status: LabStatus
    r_net: float | None
    marks: list[LabMark]
    counted: bool


class LabCandidateList(Model):
    items: list[LabCandidate]


class LabPivot(Model):
    key: str
    price: float | None


class LabOpeningRange(Model):
    minutes: int
    high: float
    low: float


class LabDaySignal(Model):
    time: datetime
    price: float
    entered: bool
    filters: list[RuleCheck]


class AverageRef(Model):
    key: str
    label: str


class AverageBar(Bar):
    average: float | None


class ReplayEvent(Model):
    time: datetime
    kind: str
    qty: int | None
    price: float | None
    stop: float | None
    tranches: list[int]
    remaining: int


class StopOrder(Model):
    from_: datetime = Field(alias="from")
    to: datetime | None
    price: float
    qty: int
    tranches: list[int]
    kind: str
    managed_by: Literal["broker", "software"]

    model_config = ConfigDict(extra="forbid", populate_by_name=True, serialize_by_alias=True)


class FollowedSession(Model):
    session: date
    signal_session: date
    signal_close: float
    signal_average: float
    opening_low: float | None
    stop: float | None
    outcome: Literal["hit", "held", "not_set"]


class TradeReplay(Model):
    """A trade bar by bar (ADR 0103); prices at the scale of the entry session."""

    trade: Trade
    direction: Literal["long", "short"]
    r_price: float
    average: AverageRef | None
    daily: list[AverageBar]
    intraday_tf: Literal["5m"]
    intraday: list[Bar]
    events: list[ReplayEvent]
    stops: list[StopOrder]
    follow: list[FollowedSession]


class LabDay(Model):
    instrument_id: str
    ticker: str
    session: date
    sa_d1: float | None
    status: LabStatus
    pivot: LabPivot
    opening_range: LabOpeningRange
    threshold: float | None
    intraday_tf: Literal["5m"]
    intraday: list[Bar]
    signals: list[LabDaySignal]
    replay: TradeReplay | None


class ReviewBar(Bar):
    ma10: float | None
    ma20: float | None
    ma50: float | None


class BaseVerdict(Model):
    key: str
    label: str
    verdict: Verdict
    checks: list[RuleCheck]


class ReviewChart(Model):
    """A chart to label: no bar of `session` or later, no result."""

    instrument_id: str
    ticker: str
    session: date
    previous_session: date | None = Field(description="Séance précédente, `null` au bord.")
    next_session: date | None = Field(
        description="Séance suivante, `null` à la fin de l'entraînement."
    )
    daily: list[ReviewBar]
    pivot: float | None
    measures: dict[str, bool | float | None]
    verdicts: list[BaseVerdict]


class ReviewCharts(Model):
    session: date
    items: list[ReviewChart]


# --- replay review (D88, ADR 0107) ----------------------------------------------------------

ReplayStatus = Literal["new", "started", "done"]
ReplayMarkKind = Literal[
    "consolidation_start",
    "setup_ready",
    "resistance",
    "missed",
    "anticipation",
    "support",
    "note",
]
AlertDirection = Literal["up", "down"]
SupportRole = Literal["consolidation_low", "wider"]
NoEntryReason = Literal["false_breakout", "low_rvol", "gap_too_large", "weak_market", "other"]


class ReplayItem(Model):
    id: str
    instrument_id: str
    ticker: str
    year: int
    sessions: int = Field(description="Séances de la fenêtre.")
    revealed: int = Field(description="Séances de la fenêtre déjà révélées.")
    status: ReplayStatus


class ReplayList(Model):
    items: list[ReplayItem]


class ReplayDailyBar(Model):
    time: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    ma10: float | None
    ma20: float | None
    ma50: float | None
    revealed_at: datetime | None = Field(
        description="Instant de la révélation par le serveur ; `null` pour le contexte."
    )


class ReplayLine(Model):
    kind: Literal["resistance", "support"] = "resistance"
    role: SupportRole | None = Field(
        default=None, description="Pour un support seulement : bas de la consolidation ou large."
    )
    start: DrawnPoint
    end: DrawnPoint


class ReplayMark(Model):
    id: int
    kind: ReplayMarkKind
    session: date
    position: int = Field(description="Séances de la fenêtre révélées à la pose de la marque.")
    created_at: datetime
    line: ReplayLine | None = None
    stop: float | None = None
    entry: Literal["next_open"] | None = None
    comment: str = ""


class ReplayIntradayBar(Model):
    time: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float
    revealed_at: datetime | None


class ReplayDecision(Model):
    kind: Literal["entry", "no_entry"]
    time: datetime | None
    price: float | None
    stop: float | None
    reason: NoEntryReason | None
    revealed: int = Field(description="Bougies de 5 minutes révélées à la décision.")
    created_at: datetime


class ReplayCrossing(Model):
    alert_id: int
    direction: AlertDirection = Field(description="`up` : résistance ; `down` : bas de conso.")
    time: datetime | None = Field(
        description="Bougie de 5 minutes du franchissement (UTC) ; `null` : vu sur la bougie "
        "journalière (bas de la consolidation, jour sans séance en 5 minutes)."
    )
    level: float = Field(description="Le trait à cette séance.")
    threshold: float = Field(description="Le trait dépassé d'un tick.")


class ReplayAlert(Model):
    id: int
    mark_id: int = Field(description="Le trait qui l'arme.")
    direction: AlertDirection
    armed_at: datetime
    position: int = Field(description="Séances de la fenêtre révélées quand elle a été armée.")
    level: float | None = Field(
        description="Le trait à la séance surveillée : en 5 minutes, ou « demain »."
    )
    threshold: float | None = Field(description="Le prix qui la déclenche (trait ± 1 tick).")


class ReplayIntraday(Model):
    session: date
    setup_mark_id: int
    slots: int = Field(description="78 bougies une séance pleine, 42 une demi-séance.")
    bars: list[ReplayIntradayBar]
    decision: ReplayDecision | None
    line_level: float | None = Field(
        description="Niveau à cette séance du trait qui l'a ouverte (la résistance, en général)."
    )
    prev_close: float | None
    prev_high: float | None
    low_of_day: float | None = Field(description="Plus bas connu jusqu'à la dernière bougie.")
    alert_id: int | None = Field(
        default=None, description="Alerte qui a ouvert la séance ; `null` : « setup prêt » (essai)."
    )
    crossings: list[ReplayCrossing] = Field(
        default_factory=lambda: list[ReplayCrossing](),
        description="Alertes déclenchées dans la séance, à la bougie du franchissement.",
    )
    awaiting_decision: bool = Field(
        default=False, description="Résistance franchie : E ou N avant tout autre pas."
    )


class ReplayState(Model):
    id: str
    instrument_id: str
    ticker: str
    sessions: int
    revealed: int
    next_session: date | None = Field(description="« Demain » : la séance suivante, non révélée.")
    done: bool
    daily: list[ReplayDailyBar] = Field(
        description="Le contexte puis les séances révélées, rien après ; prix à l'échelle de la "
        "dernière séance montrée."
    )
    marks: list[ReplayMark]
    intraday: ReplayIntraday | None
    alerts: list[ReplayAlert] = Field(
        default_factory=lambda: list[ReplayAlert](),
        description="Alertes armées : chaque séance où l'une l'est s'ouvre en 5 minutes.",
    )
    crossings: list[ReplayCrossing] = Field(
        default_factory=lambda: list[ReplayCrossing](),
        description="Hors séance en 5 minutes : alertes déclenchées à la dernière séance montrée "
        "(le bas de la consolidation franchi par le plus bas du jour).",
    )
    trial: bool = Field(default=False, description="Rejeu d'essai, mis de côté (24/12).")


class ReplayNextIn(Model):
    revealed: int | None = Field(
        default=None, description="État attendu : sinon 409 et rien n'avance (double clic)."
    )
    intraday_revealed: int | None = None


class ReplayMarkIn(Model):
    kind: ReplayMarkKind
    session: date | None = Field(
        default=None,
        description="`consolidation_start` : une séance montrée (la dernière par défaut) ; les "
        "autres marques : la dernière séance montrée seulement.",
    )
    line: ReplayLine | None = None
    comment: str | None = Field(default=None, max_length=2000)
    stop: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    entry: Literal["next_open"] | None = None


class ReplayDecisionIn(Model):
    kind: Literal["entry", "no_entry"]
    time: datetime | None = Field(
        default=None, description="Ouverture d'une bougie de 5 minutes révélée (UTC)."
    )
    price: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    stop: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
        description="Par défaut : plus bas du jour connu jusqu'à la bougie d'entrée.",
    )
    reason: NoEntryReason | None = None


# --- inventory of the breakouts: the owner's confirmation (ADR 0108) ---------------------------

BreakoutVerdict = Literal["yes", "no", "unsure"]


class BreakoutCheckItem(Model):
    id: str
    ticker: str
    session: date = Field(description="Séance D à juger.")
    verdict: BreakoutVerdict | None = Field(description="Réponse en cours ; `null` à faire.")


class BreakoutCheckList(Model):
    items: list[BreakoutCheckItem] = Field(
        description="Échantillon mêlé, cassures et contre-exemples sans distinction."
    )


class BreakoutDailyBar(Model):
    time: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    ma10: float | None
    ma20: float | None
    ma50: float | None


class BreakoutCheck(Model):
    id: str
    ticker: str
    session: date = Field(description="Séance D : la dernière bougie montrée.")
    consolidation_first: date = Field(description="Première des 5 séances avant D.")
    consolidation_last: date = Field(description="Dernière des 5 séances avant D (D-1).")
    bars: list[BreakoutDailyBar] = Field(description="60 séances jusqu'à D comprise, rien après.")
    verdict: BreakoutVerdict | None
    note: str | None


class BreakoutVerdictIn(Model):
    verdict: BreakoutVerdict = Field(
        description="`yes` : D casse une consolidation ; `no` : non ; `unsure` : douteux."
    )
    note: str | None = None
