"""Strategy format v1: Pydantic models of the ten sections (docs/STRATEGY_TEMPLATE.md).

The format is independent of the engine: this module is its source of truth and is exported
as JSON Schema (`noam strategy schema`). Structural rules live here; the rules that need the
expression compiler, the hard rules or the whole document live in `noam.strategy.validate`.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Any, Literal, Self, cast

from pydantic import (
    BaseModel,
    ConfigDict,
    Discriminator,
    Field,
    Tag,
    field_validator,
    model_validator,
)

SCHEMA_VERSION = 1
SECTIONS = (
    "meta",
    "universe",
    "regime",
    "funnel",
    "entry",
    "risk",
    "management",
    "account_rules",
    "execution",
    "research",
)

Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Expression = Annotated[str, Field(min_length=1)]
Pct = Annotated[float, Field(gt=0, le=100)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


# --- 0. meta ------------------------------------------------------------------------------


class Timeframes(Model):
    selection: Literal["1d"] = "1d"
    entry: Literal["1m", "5m", "1d"] = "5m"
    decision_step: Literal["1m", "5m", "1d"] = "1m"


class Meta(Model):
    schema_version: Literal[1]
    id: Identifier
    # D72: declared family of the trial counter (D62); every run of a variant of the family
    # on the test period counts, whatever changed. A new family needs a new id and a README.
    family: Identifier
    name: str = Field(min_length=1)
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    status: Literal["draft", "backtested", "validated", "paper", "live", "archived"]
    direction: Literal["long", "short"]
    scope: Literal["multi", "mono"]
    timeframes: Timeframes
    hypothesis: str = Field(min_length=1)
    sources: list[str] = Field(default_factory=list[str])
    notes: str = ""


# --- 1. universe --------------------------------------------------------------------------


class UsEquities(Model):
    type: Literal["us_equities"]
    exchanges: list[Literal["NYSE", "NASDAQ"]] = Field(min_length=1)
    security_types: list[Literal["common", "adr"]] = Field(min_length=1)
    exclude: list[Literal["etf", "warrant", "spac", "otc", "preferred"]] = Field(
        default_factory=list[Literal["etf", "warrant", "spac", "otc", "preferred"]]
    )
    price_min: float = Field(ge=0)
    dollar_volume_min: float = Field(ge=0)
    liquidity_window: int = Field(ge=1)


class FixedSymbols(Model):
    type: Literal["fixed_symbols"]
    symbols: list[Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9.]*$")]] = Field(min_length=1)


Universe = Annotated[UsEquities | FixedSymbols, Field(discriminator="type")]


# --- 2. regime ----------------------------------------------------------------------------


class Outcome(Model):
    size_multiplier: float = Field(ge=0)
    allow_long: bool
    allow_short: bool


_COUNT_KEY = re.compile(r"^(\d+)(\+?)$")


class RegimeDisabled(Model):
    enabled: Literal[False]


class RegimeRules(Model):
    enabled: Literal[True] = True
    type: Literal["rules"]
    mode: Literal["count", "activation"]
    conditions: dict[Identifier, Expression] = Field(min_length=1)
    activation: Expression | None = None
    outcomes: dict[str, Outcome] = Field(min_length=1)
    block_entries_if_unknown: bool = True

    @model_validator(mode="after")
    def _outcomes_match_the_mode(self) -> Self:
        keys = set(self.outcomes)
        if self.mode == "activation":
            if self.activation is None:
                raise ValueError("mode activation : l'expression `activation` est obligatoire")
            if keys != {"active", "inactive"}:
                raise ValueError("mode activation : `outcomes` doit contenir active et inactive")
            return self
        if self.activation is not None:
            raise ValueError("mode count : `activation` n'a pas de sens ici")
        counts: list[tuple[int, bool]] = []
        for key in keys:
            match = _COUNT_KEY.match(key)
            if match is None:
                raise ValueError(f'mode count : clé d\'outcome « {key} » invalide ("0", "1", "2+")')
            counts.append((int(match.group(1)), match.group(2) == "+"))
        counts.sort()
        open_ended = [n for n, plus in counts if plus]
        if len(open_ended) != 1 or counts[-1] != (open_ended[0], True):
            raise ValueError("mode count : une seule clé « N+ », la plus grande, est attendue")
        if [n for n, _ in counts] != list(range(len(counts))):
            raise ValueError("mode count : les clés doivent couvrir 0, 1, … sans trou")
        return self


class RegimeSituationalAwareness(Model):
    """SPEC section 14 (SA). The block reads its parameters from `params` (P1-08)."""

    enabled: Literal[True] = True
    type: Literal["noam_situational_awareness"]
    params: dict[str, float | int | str | bool | list[str]] = Field(
        default_factory=dict[str, float | int | str | bool | list[str]]
    )
    block_entries_if_unknown: bool = True
    # watchlist of the session note: the ACTIONNABLE list, or every candidate of the scans
    # (those run at the open and `watchlist: false` excluded in both cases, D81)
    note_watchlist: Literal["actionable", "scans"] = "actionable"
    # empty watchlist: note unknown (entries blocked), or its two shares at 0.5 (D81)
    empty_watchlist: Literal["unknown", "neutral"] = "unknown"


def _regime_tag(value: Any) -> str | None:
    """`enabled: false` selects the disabled form; otherwise `type` chooses the block."""
    if isinstance(value, BaseModel):
        value = value.model_dump()
    if not isinstance(value, dict):
        return None
    fields = cast(dict[str, Any], value)
    if fields.get("enabled") is False:
        return "disabled"
    tag = fields.get("type")
    return tag if isinstance(tag, str) else None


Regime = Annotated[
    Annotated[RegimeDisabled, Tag("disabled")]
    | Annotated[RegimeRules, Tag("rules")]
    | Annotated[RegimeSituationalAwareness, Tag("noam_situational_awareness")],
    Discriminator(
        _regime_tag,
        custom_error_type="regime_type",
        custom_error_message="type de régime inconnu (attendu : rules, noam_situational_awareness)",
    ),
]


# --- 3. funnel ----------------------------------------------------------------------------

Cadence = Literal["daily", "weekly"]
At = Literal["close", "open"]


class Branch(Model):
    id: Identifier
    when: Expression
    valid_sessions: int = Field(ge=1)
    cadence: Cadence | None = None  # default: the stage's cadence
    at: At | None = None  # default: the stage's `at`
    # False: an instrument found by this scan alone is a candidate like any other, but stays
    # out of the watchlist of the session note (SA), as those of a scan run at the open
    watchlist: bool = True


class Retention(Model):
    mode: Literal["fixed", "hysteresis"]
    applies_to: list[Cadence] = Field(min_length=1)
    keep_while: Expression | None = None
    check: Cadence = "weekly"
    max_sessions_without_detection: int = Field(ge=1)

    @model_validator(mode="after")
    def _keep_while_for_hysteresis(self) -> Self:
        if self.mode == "hysteresis" and self.keep_while is None:
            raise ValueError("retention hysteresis : `keep_while` est obligatoire")
        if self.mode == "fixed" and self.keep_while is not None:
            raise ValueError("retention fixed : `keep_while` n'a pas de sens")
        return self


class UnionStage(Model):
    id: Identifier
    kind: Literal["union"]
    cadence: Cadence = "daily"
    at: At = "close"
    branches: list[Branch] = Field(min_length=1)
    retention: Retention | None = None


class Bonus(Model):
    when: Expression
    points: float = 1.0


class Criterion(Model):
    """A mandatory condition of a filter stage. A plain string is a criterion without id;
    its id is then `<stage id>.<position from 1>` (failed criteria log, D65)."""

    id: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_.-]*$")] | None = None
    when: Expression
    label: str = ""


class FilterStage(Model):
    id: Identifier
    kind: Literal["filter"]
    at: At = "close"
    all: list[Criterion] = Field(min_length=1)
    bonus: list[Bonus] = Field(default_factory=list[Bonus])

    @field_validator("all", mode="before")
    @classmethod
    def _plain_strings_are_criteria(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [{"when": v} if isinstance(v, str) else v for v in value]  # pyright: ignore[reportUnknownVariableType]
        return value

    def criteria(self) -> list[tuple[str, Criterion]]:
        """(id, criterion) in order; the id defaults to `<stage id>.<position>`."""
        return [(c.id or f"{self.id}.{j + 1}", c) for j, c in enumerate(self.all)]

    @field_validator("bonus", mode="before")
    @classmethod
    def _plain_strings_are_one_point(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [{"when": v} if isinstance(v, str) else v for v in value]  # pyright: ignore[reportUnknownVariableType]
        return value


TIE_BREAKER = "instrument_id"
BONUS = "BONUS"  # rank key: sum of the bonus points of the filter stages


class RankStage(Model):
    id: Identifier
    kind: Literal["rank"]
    by: list[Expression] = Field(min_length=1)
    max_size: int = Field(ge=1)


Stage = Annotated[UnionStage | FilterStage | RankStage, Field(discriminator="kind")]


class Funnel(Model):
    stages: list[Stage] = Field(min_length=1)
    levels: dict[Identifier, Expression] = Field(default_factory=dict[str, str])
    # values shown with the candidates (funnel_log `ctx_<name>`, row of D-1), never a rule
    context: dict[Identifier, Expression] = Field(default_factory=dict[str, str])

    @model_validator(mode="after")
    def _stage_ids_are_unique(self) -> Self:
        ids = [s.id for s in self.stages]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"identifiants d'étage en double : {', '.join(dup)}")
        criteria = [c for s in self.stages if isinstance(s, FilterStage) for c, _ in s.criteria()]
        dup = sorted({c for c in criteria if criteria.count(c) > 1})
        if dup:
            raise ValueError(f"identifiants de critère en double : {', '.join(dup)}")
        return self


# --- 4. entry -----------------------------------------------------------------------------


class _Trigger(Model):
    buffer_ticks: int = Field(default=1, ge=0)


# Opening range on a session that gaps against the trade (an open below the previous close
# for a long, above it for a short; D68): keep the opening range, trigger on the level
# alone (fresh cross after the opening range), or no trigger that session.
AgainstGap = Literal["keep", "level_only", "skip"]


class OpeningRangeBreakout(_Trigger):
    """Threshold max(OR high, level) + buffer from the end of the opening range (D68)."""

    type: Literal["opening_range_breakout"]
    or_minutes: int = Field(ge=1)
    above_level: Identifier | None = None
    against_gap: AgainstGap = "keep"

    @model_validator(mode="after")
    def _level_only_needs_a_level(self) -> Self:
        if self.against_gap == "level_only" and self.above_level is None:
            raise ValueError("against_gap: level_only demande `above_level`")
        return self


class OpeningRangeBreakdown(_Trigger):
    """Threshold min(OR low, level) - buffer from the end of the opening range."""

    type: Literal["opening_range_breakdown"]
    or_minutes: int = Field(ge=1)
    below_level: Identifier | None = None
    against_gap: AgainstGap = "keep"

    @model_validator(mode="after")
    def _level_only_needs_a_level(self) -> Self:
        if self.against_gap == "level_only" and self.below_level is None:
            raise ValueError("against_gap: level_only demande `below_level`")
        return self


class LevelBreakout(_Trigger):
    type: Literal["level_breakout"]
    level: Identifier
    after_minutes: int = Field(default=0, ge=0)
    require_fresh_cross: bool = True


class LevelBreakdown(_Trigger):
    type: Literal["level_breakdown"]
    level: Identifier
    after_minutes: int = Field(default=0, ge=0)
    require_fresh_cross: bool = True


class DailyNextOpen(Model):
    type: Literal["daily_next_open"]


class DailyLevelBreak(_Trigger):
    type: Literal["daily_level_break"]
    level: Identifier
    side: Literal["above", "below"]
    after_minutes: int = Field(default=0, ge=0)
    require_fresh_cross: bool = True


Trigger = Annotated[
    OpeningRangeBreakout
    | OpeningRangeBreakdown
    | LevelBreakout
    | LevelBreakdown
    | DailyNextOpen
    | DailyLevelBreak,
    Field(discriminator="type"),
]


class EntryWindow(Model):
    first_minute: int = Field(ge=0)
    last_minute_before_close: int = Field(ge=0)


class StopLod(Model):
    type: Literal["lod"]
    buffer_ticks: int = Field(default=1, ge=0)


class StopHod(Model):
    """Mirror of `lod` for a short: high of the day known at the signal."""

    type: Literal["hod"]
    buffer_ticks: int = Field(default=1, ge=0)


class StopAtrMultiple(Model):
    type: Literal["atr_multiple"]
    atr: str = "ATR14"
    multiple: float = Field(gt=0)


class StopSwingHigh(Model):
    type: Literal["swing_high"]
    level: Identifier
    buffer_ticks: int = Field(default=1, ge=0)


class StopSwingLow(Model):
    type: Literal["swing_low"]
    level: Identifier
    buffer_ticks: int = Field(default=1, ge=0)


class StopExpression(Model):
    type: Literal["expression"]
    expression: Expression


InitialStop = Annotated[
    StopLod | StopHod | StopAtrMultiple | StopSwingHigh | StopSwingLow | StopExpression,
    Field(discriminator="type"),
]


class FilterNote(Model):
    """A reason logged with an entry filter that is FALSE when its condition is TRUE
    (D69: RVOL insufficient with an unknown market cap)."""

    id: Identifier
    when: Expression
    label: str = ""


class EntryFilter(Criterion):
    notes: list[FilterNote] = Field(default_factory=list[FilterNote])


class Entry(Model):
    triggers: list[Trigger] = Field(min_length=1)
    # intraday conditions, all TRUE at the signal; a string or { id, when, label, notes },
    # the id defaulting to entry.<position from 1>
    filters: list[EntryFilter] = Field(default_factory=list[EntryFilter])
    window: EntryWindow
    initial_stop: InitialStop

    @field_validator("filters", mode="before")
    @classmethod
    def _plain_strings_are_filters(cls, value: Any) -> Any:
        if isinstance(value, list):
            return [{"when": v} if isinstance(v, str) else v for v in value]  # pyright: ignore[reportUnknownVariableType]
        return value

    def named_filters(self) -> list[tuple[str, EntryFilter]]:
        return [(c.id or f"entry.{j + 1}", c) for j, c in enumerate(self.filters)]

    @model_validator(mode="after")
    def _filter_ids_are_unique(self) -> Self:
        ids = [i for i, _ in self.named_filters()]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"identifiants de filtre d'entrée en double : {', '.join(dup)}")
        return self


# --- 5. risk ------------------------------------------------------------------------------


class Sizing(Model):
    type: Literal["risk_pct_equity"]
    base_pct: Pct
    apply_regime_multiplier: bool
    cap_pct: Pct

    @model_validator(mode="after")
    def _cap_above_base(self) -> Self:
        if self.cap_pct < self.base_pct:
            raise ValueError("cap_pct doit être >= base_pct")
        return self


class DrawdownLadder(Model):
    enabled: bool
    rates_pct: dict[Literal["START", "DD1", "DD2", "DD3", "DD4"], float] | None = None
    down_after_consecutive_losses: int | None = Field(default=None, ge=1)
    down_after_loss_debt_R: float | None = Field(default=None, gt=0)
    up_after_recovery_R: float | None = Field(default=None, gt=0)
    up_min_wins: int | None = Field(default=None, ge=1)
    # MM-008 (D76): |r| <= neutral_band_R is a flat result, neither a loss nor a win
    neutral_band_R: float = Field(default=0.0, ge=0)
    # MM-004 (D76): a signal refused only by the budget or the cost gate of the current level
    # is followed without capital (three stops) and its r feeds the counters
    shadow_trades: bool = False
    # D77: `reference` = the ladder sizes the reference portfolio; `companion` = the
    # reference portfolio runs at constant risk (ladder off) and the ladder profile is
    # simulated alongside, reported for comparison only (EXE-008)
    role: Literal["reference", "companion"] = "reference"

    @model_validator(mode="after")
    def _complete_when_enabled(self) -> Self:
        if self.enabled:
            missing = [
                name
                for name in (
                    "rates_pct",
                    "down_after_consecutive_losses",
                    "down_after_loss_debt_R",
                    "up_after_recovery_R",
                    "up_min_wins",
                )
                if getattr(self, name) is None
            ]
            if missing:
                raise ValueError(f"drawdown_ladder activé : manque {', '.join(missing)}")
        return self


class ExceptionalPermission(Model):
    """MM-009: coded, disabled by default in every profile (D12)."""

    enabled: bool = False
    params: dict[str, float | int | bool] = Field(default_factory=dict[str, float | int | bool])


class Tranches(Model):
    """MM-006: one stop per tranche at E - f x D (f in `stops`, D = E - final stop), equal
    quantities floor(Q / n) and the remainder on the final stop; under `min_qty_for_tranches`
    shares, a single final stop. A value within 5e-4 of a simple fraction (1/3, 2/3...) is
    read as that fraction, so that 0.3333 x 3.00 gives 1.00."""

    stops: list[Annotated[float, Field(gt=0, le=1)]] = Field(min_length=1)
    min_qty_for_tranches: int = Field(ge=1)
    # when the tranche plan fails the cost gate: one or two shares on the final stop (MM-006),
    # or the whole quantity on the final stop (`final_stop`, profile REPLI_STOP_FINAL, MM-007)
    cost_fallback: Literal["one_or_two_shares", "final_stop"] = "one_or_two_shares"
    # D80: stops at the same price are one order (one commission); false: one per tranche
    merge_equal_stops: bool = False

    @field_validator("stops")
    @classmethod
    def _simple_fractions(cls, values: list[float]) -> list[float]:
        return [_snap_fraction(v) for v in values]

    @model_validator(mode="after")
    def _increasing(self) -> Self:
        if any(b <= a for a, b in zip(self.stops, self.stops[1:], strict=False)):
            raise ValueError("tranches.stops : fractions de D strictement croissantes")
        if abs(self.stops[-1] - 1.0) > 1e-9:
            raise ValueError("tranches.stops : la dernière fraction (stop final) doit valoir 1.0")
        if len(self.stops) > 1 and self.min_qty_for_tranches < len(self.stops):
            raise ValueError(
                "tranches.min_qty_for_tranches : au moins une action par tranche "
                f"({len(self.stops)} tranches)"
            )
        return self


def _snap_fraction(value: float) -> float:
    for q in range(2, 13):
        p = round(value * q)
        if abs(value - p / q) < 5e-4:
            return p / q
    return value


class PortfolioCaps(Model):
    gross_exposure_pct: Pct
    symbol_exposure_pct: Pct
    aggregate_stop_risk_pct: Pct


PRIORITY_TIE_BREAKER = "instrument_id"


class Risk(Model):
    sizing: Sizing
    drawdown_ladder: DrawdownLadder
    exceptional_permission: ExceptionalPermission
    tranches: Tranches
    portfolio_caps: PortfolioCaps
    # EXE-005: order of the signals of one step in pass C, keys as in a rank stage: a daily
    # name read at D-1 (`-` for descending), or `instrument_id` (always added last)
    priority: list[Expression] = Field(default_factory=lambda: [PRIORITY_TIE_BREAKER])

    @field_validator("priority")
    @classmethod
    def _priority_names(cls, values: list[str]) -> list[str]:
        for raw in values:
            key = raw.strip().removeprefix("-").strip()
            if key != PRIORITY_TIE_BREAKER and not re.fullmatch(r"[A-Z][A-Z0-9_]*", key):
                raise ValueError(
                    f"risk.priority : « {raw} » n'est ni un nom daily (MOM_RATING) ni "
                    f"{PRIORITY_TIE_BREAKER}"
                )
        return values

    def priority_names(self) -> list[str]:
        """Daily names of `priority`, without the direction and the tie breaker."""
        keys = [k.strip().removeprefix("-").strip() for k in self.priority]
        return [k for k in keys if k != PRIORITY_TIE_BREAKER]


# --- 6. management ------------------------------------------------------------------------

Execute = Literal["next_open", "close"]
Layout = Literal["tranches", "single"]
LAYOUTS: tuple[Layout, ...] = ("tranches", "single")


class _Days(Model):
    """Sessions of the trade where a rule applies: J1 is the session of the entry fill."""

    from_day: int = Field(default=1, ge=1)
    to_day: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _ordered_days(self) -> Self:
        if self.to_day is not None and self.to_day < self.from_day:
            raise ValueError("to_day doit être >= from_day")
        return self


class MoveStopsToBe(_Days):
    """TG-002: stops raised to break-even (BE = entry price) once the high touches
    E + at_R x R_prix, or right after the first execution of an earlier rule (`after`).

    `tranches` (numbers from 1, the closest stop first; all when omitted) names the stops
    moved: by construction (`select: by_design`, D73: those still active among them), or the
    `len(tranches)` highest stops still active (`nearest_active`). `layouts`: tranche layout
    (several stops) and/or single stop. A stop is never lowered. The move takes effect from
    the next bar."""

    type: Literal["move_stops_to_be"]
    at_R: float | None = Field(default=None, gt=0)
    after: str | None = None  # type of an earlier rule
    tranches: list[Annotated[int, Field(ge=1)]] | None = None
    select: Literal["by_design", "nearest_active"] = "by_design"
    layouts: list[Layout] = Field(default_factory=lambda: list(LAYOUTS), min_length=1)

    @model_validator(mode="after")
    def _one_trigger(self) -> Self:
        if (self.at_R is None) == (self.after is None):
            raise ValueError("move_stops_to_be : renseigner exactement un de at_R ou after")
        if self.tranches is not None and len(set(self.tranches)) != len(self.tranches):
            raise ValueError("move_stops_to_be.tranches : numéros en double")
        if self.select == "nearest_active" and self.tranches is None:
            raise ValueError("move_stops_to_be : nearest_active demande tranches")
        return self


class PartialAtR(_Days):
    """TG-003: limit sell of `pct_of_remaining` % at E + at_R x R_prix, posted in advance.
    Filled at the level when the high of a minute exceeds it by `through_ticks` ticks, or at
    the Open when the minute opens that far above it (D71)."""

    type: Literal["partial_at_R"]
    at_R: float = Field(gt=0)
    pct_of_remaining: Pct
    once: bool = True
    through_ticks: int = Field(default=1, ge=0)


class ReviewAction(Model):
    """First action of the list whose `when` is TRUE runs. Names: GAIN_R (gain of the last
    price over the entry, in R_prix), GAIN_PCT (in %), STOPPED (a stop of the trade was
    executed), DAY. An action without effect keeps the trade as it is."""

    when: Expression
    partial_pct: Pct | None = None  # sell this % of the remaining shares
    stops_to_be: bool = False  # every remaining stop to BE at least (EXE-001 if above)
    # D79: every remaining stop to the low of the session known at the review, minus
    # `buffer_ticks` ticks; never lowered, EXE-001 if above the price
    stops_to_day_low: bool = False
    buffer_ticks: int = Field(default=1, ge=0)
    exit: bool = False  # sell everything

    @model_validator(mode="after")
    def _one_stop_move(self) -> Self:
        if self.stops_to_be and self.stops_to_day_low:
            raise ValueError("réexamen : choisir stops_to_be ou stops_to_day_low, pas les deux")
        return self


class ReviewOnDay(Model):
    """TG-004: one review on session J`day`, on the close of the bar before minute
    `at_minute` (minute 0 = the opening bar); the actions run at the Open of minute
    `at_minute` (D71: 09:34 close, 09:35 Open)."""

    type: Literal["review_on_day"]
    day: int = Field(ge=1)
    at_minute: int = Field(default=5, ge=1)
    actions: list[ReviewAction] = Field(min_length=1)


class PartialAtExtension(_Days):
    """TG-005: sell `pct_of_remaining` % at each first cross of EXT = (P - A) x P / (A x ATR)
    over each level, A and ATR read at D-1 (`average`, `atr`; DEC 01). Limit orders posted
    in advance, filled as `partial_at_R` (D71); levels crossed at once go in ascending
    order; a consumed level never comes back."""

    type: Literal["partial_at_extension"]
    levels: list[Annotated[float, Field(gt=0)]] = Field(min_length=1)
    pct_of_remaining: Pct
    average: str = "AVGC50"
    atr: str = "ATR14"
    through_ticks: int = Field(default=1, ge=0)

    @model_validator(mode="after")
    def _ascending(self) -> Self:
        if any(b <= a for a, b in zip(self.levels, self.levels[1:], strict=False)):
            raise ValueError("partial_at_extension.levels : valeurs strictement croissantes")
        return self


class ExitOnCloseCondition(_Days):
    """TG-006: daily condition read at the close of a session from J`from_day`; TRUE sells
    everything at the next Open (`next_open`) or at that close (`close`). Stops stay until
    then."""

    type: Literal["exit_on_close_condition"]
    expression: Expression
    execute: Execute = "next_open"


class OpeningRangeStop(Model):
    """D80: software stop of a free trade (every remaining stop at or above BE). A close where
    `expression` is TRUE arms the next session only: once the first `or_minutes` minutes are
    over, the stop of the whole position is max(stops in place, their low - `buffer_ticks`
    ticks) until the close; touched, everything is sold. The stops in place at the broker
    never move, so the position is back on them at the close, where `expression` is read
    again. No bar in the opening range: no software stop that session."""

    type: Literal["opening_range_stop"]
    expression: Expression
    or_minutes: int = Field(default=5, ge=1)
    buffer_ticks: int = Field(default=1, ge=0)
    managed_by: Literal["software"] = "software"  # no order at the broker in live


class TrailingAtr(Model):
    """Every stop raised to (highest high since the entry - multiple x ATR of D-1) at the
    close of each minute, from the next bar; never lowered."""

    type: Literal["trailing_atr"]
    atr: str = "ATR14"
    multiple: float = Field(gt=0)
    reference: Literal["highest_high_since_entry", "lowest_low_since_entry"]


class TimeExit(Model):
    """Exit after `sessions` sessions (J1 included): at the next Open or at that close."""

    type: Literal["time_exit"]
    sessions: int = Field(ge=1)
    execute: Execute = "next_open"


ManagementRule = Annotated[
    MoveStopsToBe
    | PartialAtR
    | ReviewOnDay
    | PartialAtExtension
    | ExitOnCloseCondition
    | OpeningRangeStop
    | TrailingAtr
    | TimeExit,
    Field(discriminator="type"),
]


class Management(Model):
    rules: list[ManagementRule] = Field(default_factory=list[ManagementRule])


# --- 7. account_rules ---------------------------------------------------------------------


class AccountRules(BaseModel):
    """Tightenings of config/hard_rules.yaml, keyed by hard-rule name or id.

    A value is a mapping of parameters, or a single value when the hard rule has exactly one
    parameter (`max_new_positions_per_session: 2`). Checked by `noam.strategy.hard_rules`.
    """

    model_config = ConfigDict(extra="allow", frozen=True)

    enabled: bool = False

    def overrides(self) -> dict[str, Any]:
        return dict(self.model_extra or {})


# --- 8. execution -------------------------------------------------------------------------


class EntryOrder(Model):
    type: Literal["limit_after_trigger", "market"]
    band: str | None = None  # EXE-003: formula of `trigger` and D = distance to the stop
    timeout_s: int = Field(default=5, ge=1)


class SlippageTiers(Model):
    model: Literal["liquidity_tiers"]
    tiers_bps: list[tuple[float, float]] = Field(min_length=1)
    min_usd: float = Field(ge=0)

    @model_validator(mode="after")
    def _descending_to_zero(self) -> Self:
        floors = [t[0] for t in self.tiers_bps]
        if floors != sorted(floors, reverse=True) or len(set(floors)) != len(floors):
            raise ValueError("tiers_bps : seuils de DVOL20 strictement décroissants")
        if floors[-1] != 0:
            raise ValueError("tiers_bps : le dernier palier doit partir de 0")
        return self


class SlippageFixed(Model):
    model: Literal["fixed_bps"]
    bps: float = Field(ge=0)
    min_usd: float = Field(default=0.01, ge=0)


class CommissionPerOrder(Model):
    """A flat fee per executed order (D21, replaced by D76 for Noam)."""

    model: Literal["per_order"]
    usd: float = Field(ge=0)


class CommissionIbkrFixed(Model):
    """IBKR Fixed (D76): max(min_usd, per_share_usd x shares) per order, capped at
    max_pct_of_value % of the order's value; sells add SEC and FINRA TAF fees."""

    model: Literal["ibkr_fixed"]
    per_share_usd: float = Field(default=0.005, ge=0)
    min_usd: float = Field(default=1.0, ge=0)
    max_pct_of_value: float | None = Field(default=1.0, gt=0, le=100)
    sec_fee_rate: float = Field(default=0.0000206, ge=0)
    finra_taf_per_share: float = Field(default=0.000195, ge=0)


Commission = Annotated[CommissionPerOrder | CommissionIbkrFixed, Field(discriminator="model")]


class Execution(Model):
    entry_order: EntryOrder
    slippage: Annotated[SlippageTiers | SlippageFixed, Field(discriminator="model")]
    commission: Commission
    borrow_fee_annual_pct: float = Field(default=0, ge=0)
    max_cost_to_risk: float = Field(gt=0, le=1)
    # EXE-004: an entry fill takes at most this % of the volume of its bar (D75); None: no cap
    participation_max_pct: float | None = Field(default=None, gt=0, le=100)


# --- 9. research (D62) --------------------------------------------------------------------

PeriodName = Literal["train", "test", "validation"]


class Period(Model):
    start: date = Field(alias="from")
    end: date = Field(alias="to")

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.end < self.start:
            raise ValueError("la fin de la période précède son début")
        return self

    def overlaps(self, other: Period) -> bool:
        return self.start <= other.end and other.start <= self.end


class Periods(Model):
    """D62: warm-up, then train (free), test (runs counted as trials), validation (locked)."""

    warmup_sessions: int = Field(ge=0)
    train: Period
    test: Period
    validation: Period

    @model_validator(mode="after")
    def _no_overlap(self) -> Self:
        named = self.named()
        for i, (a, pa) in enumerate(named):
            for b, pb in named[i + 1 :]:
                if pa.overlaps(pb):
                    raise ValueError(f"les périodes {a} et {b} se chevauchent")
        return self

    def named(self) -> list[tuple[PeriodName, Period]]:
        return [("train", self.train), ("test", self.test), ("validation", self.validation)]


class Tunable(Model):
    path: str = Field(min_length=1)
    values: list[Any] = Field(min_length=2)


class Research(Model):
    benchmark: str = Field(pattern=r"^[A-Z][A-Z0-9.]*$")
    initial_capital_usd: float = Field(gt=0)
    periods: Periods
    tunable: list[Tunable] = Field(default_factory=list[Tunable])
    max_trials: int = Field(ge=1)


# --- the document -------------------------------------------------------------------------


class Strategy(Model):
    """A strategy file (`strategies/<id>/strategy.yaml`), format v1."""

    meta: Meta
    universe: Universe
    regime: Regime
    funnel: Funnel
    entry: Entry
    risk: Risk
    management: Management
    account_rules: AccountRules
    execution: Execution
    research: Research

    @model_validator(mode="after")
    def _scope_matches_universe(self) -> Self:
        if self.meta.scope == "multi" and self.universe.type != "us_equities":
            raise ValueError("meta.scope multi : universe.type doit être us_equities")
        if self.meta.scope == "mono" and self.universe.type != "fixed_symbols":
            raise ValueError("meta.scope mono : universe.type doit être fixed_symbols")
        return self


def json_schema() -> dict[str, Any]:
    """JSON Schema of the format (`noam strategy schema`)."""
    schema = Strategy.model_json_schema(by_alias=True)
    schema["$id"] = f"https://noam.local/strategy.v{SCHEMA_VERSION}.schema.json"
    schema["title"] = f"NOAM strategy, format v{SCHEMA_VERSION}"
    return schema
