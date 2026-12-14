"""Pass A: the funnel of a strategy, session by session (ARCHITECTURE, P1-08).

For each session D of the run, on the data of D-1 only:

1. universe of D (MAR-001 reference: type and exchange, point in time);
2. candidates of D: the union stage (the first stage), its branches and its retention,
   advanced one session at a time by the registry of `strategy.blocks.candidates`, from the
   first session of the data (warm-up) so that a run gives the same list whatever its start;
3. mandatory criteria of the filter stages, on the row of D-1 (a stage `at: open` reads the
   official open of D as well); a missing value is UNKNOWN and eliminates;
4. tradability of the universe section (`price_min`, `dollar_volume_min` over
   `liquidity_window`), checked before the first rank stage: these thresholds are "for a
   purchase" (MAR-002) and do not change the population of the percentiles;
5. rank stages: sort by their keys (`-X` descending, nulls last, `instrument_id` as final
   tie-break) and truncation to `max_size`;
6. regime of D, on the reference rows of D-1: a direction refused or an unknown regime that
   blocks makes the session non-actionable.

Output: one row per candidate and session (`funnel_log`) with its labels, the criteria it
failed (FALSE and UNKNOWN apart, all of them, not only up to the first failure: D65, ghost
trajectories of P1-09), its bonus points, its rank, the stage where it stopped and its
frozen levels; and one row per session with the counts at each stage and the regime.

The strategy file is compiled once into a `FunnelPlan`: the instrument expressions become
programs of the feature store, named `branch:<stage>:<branch>`, `keep:<stage>`,
`crit:<criterion>`, `bonus:<stage>:<j>`, `rank:<stage>:<j>` and `level:<name>`; the regime
expressions run on the SPY rows (unprefixed names refer to SPY).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Literal, Protocol

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.features import library as lib
from noam.features.evaluate import evaluate, prepare
from noam.features.expr.compiler import INTRADAY_NAMES, Program, compile_expression
from noam.features.expr.syntax import Binary, Call, Compare, Name, Node, Number, Unary, parse
from noam.strategy.blocks import candidates as reg
from noam.strategy.blocks import regime as rb
from noam.strategy.registry import REGISTRY, Registry
from noam.strategy.schema import (
    BONUS,
    TIE_BREAKER,
    FilterStage,
    Outcome,
    RankStage,
    RegimeDisabled,
    RegimeRules,
    StopAtrMultiple,
    StopExpression,
    Strategy,
    UnionStage,
    UsEquities,
)

TRADABLE = "tradable"  # criterion and pseudo-stage of the universe thresholds
REGIME_STAGE = "regime"
BONUS_COLUMN = "bonus"

# MAR-001 universe of the reference data (`base/reference/universe`): the only one P1 builds.
REFERENCE_EXCHANGES = frozenset({"NYSE", "NASDAQ"})
REFERENCE_TYPES = frozenset({"common", "adr"})
REFERENCE_EXCLUDE = frozenset({"etf", "warrant", "spac", "otc", "preferred"})


class FunnelError(ValueError):
    """A strategy pass A cannot run (yet): the message says why, in French."""


# --- plan ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class FilterStep:
    id: str
    criteria: tuple[tuple[str, str], ...]  # (criterion id, column)


@dataclass(frozen=True)
class RankStep:
    id: str
    keys: tuple[tuple[str, bool], ...]  # (column, descending)
    max_size: int


Step = FilterStep | RankStep


@dataclass(frozen=True)
class RegimePlan:
    kind: Literal["disabled", "rules", "situational_awareness"]
    programs: Mapping[str, Program] = field(default_factory=lambda: dict[str, Program]())
    conditions: tuple[str, ...] = ()  # columns of the unfavourable conditions
    mode: Literal["count", "activation"] | None = None
    outcomes: Mapping[str, Outcome] = field(default_factory=lambda: dict[str, Outcome]())
    block_if_unknown: bool = True


@dataclass(frozen=True)
class FunnelPlan:
    union_id: str
    branches: Mapping[str, reg.BranchSpec]
    branch_columns: Mapping[str, str]  # branch id -> column
    retention: reg.RetentionSpec | None
    keep_column: str | None
    steps: tuple[Step, ...]
    bonus: tuple[tuple[str, float], ...]  # (column, points), all filter stages
    levels: Mapping[str, str]  # level name -> column
    context: Mapping[str, str]  # context name -> column (shown, never a rule)
    entry_inputs: Mapping[str, str]  # daily name read at D-1 by the entry (D1.<name>) -> column
    programs: Mapping[str, Program]  # instrument programs, for the feature store
    direction: Literal["long", "short"]
    regime: RegimePlan

    @property
    def criteria(self) -> list[tuple[str, str]]:
        return [c for s in self.steps if isinstance(s, FilterStep) for c in s.criteria]

    @property
    def row_columns(self) -> list[str]:
        """Columns read on the row of D-1 for a candidate of D."""
        out = [col for _, col in self.criteria] + [col for col, _ in self.bonus]
        out += [c for s in self.steps if isinstance(s, RankStep) for c, _ in s.keys]
        out += list(self.levels.values()) + list(self.entry_inputs.values())
        out += list(self.context.values())
        # TIE_BREAKER is a key of the log; BONUS_COLUMN is computed later by `_statuses`
        return list(dict.fromkeys(c for c in out if c not in (TIE_BREAKER, BONUS_COLUMN)))


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def _check_universe(strategy: Strategy) -> UsEquities:
    universe = strategy.universe
    if not isinstance(universe, UsEquities):
        raise FunnelError(
            "univers fixed_symbols : pas encore pris en charge par la passe A (stratégies mono, P2)"
        )
    if (
        frozenset[str](universe.exchanges) != REFERENCE_EXCHANGES
        or frozenset[str](universe.security_types) != REFERENCE_TYPES
        or frozenset[str](universe.exclude) != REFERENCE_EXCLUDE
    ):
        raise FunnelError(
            "univers différent de MAR-001 (NYSE et NASDAQ, common et adr, toutes les "
            "exclusions) : seul l'univers de référence est construit en P1"
        )
    return universe


class _Add(Protocol):  # the signature of `add` in compile_plan, for the helpers above
    def __call__(
        self, name: str, text: str, space: Literal["daily", "open"], want_bool: bool
    ) -> str: ...


def compile_plan(strategy: Strategy) -> FunnelPlan:
    """Compile the universe, regime and funnel sections of a valid strategy."""
    universe = _check_universe(strategy)
    stages = strategy.funnel.stages
    union = stages[0]
    if not isinstance(union, UnionStage):
        raise FunnelError("le premier étage de l'entonnoir doit être une union (découverte)")
    if any(isinstance(s, UnionStage) for s in stages[1:]):
        raise FunnelError("une seule étape union est prise en charge, en tête d'entonnoir")
    programs: dict[str, Program] = {}

    def add(name: str, text: str, space: Literal["daily", "open"], want_bool: bool) -> str:
        programs[name] = compile_expression(text, space, want="bool" if want_bool else None)
        return name

    branches: dict[str, reg.BranchSpec] = {}
    branch_columns: dict[str, str] = {}
    for b in union.branches:
        at = b.at or union.at
        spec = reg.BranchSpec(b.id, b.cadence or union.cadence, at, b.valid_sessions)
        branches[b.id] = spec
        space = "open" if at == "open" else "daily"
        branch_columns[b.id] = add(f"branch:{union.id}:{b.id}", b.when, space, True)
    retention: reg.RetentionSpec | None = None
    keep_column: str | None = None
    if union.retention is not None:
        r = union.retention
        retention = reg.RetentionSpec(
            r.mode, frozenset(r.applies_to), r.check, r.max_sessions_without_detection
        )
        if r.keep_while is not None:
            keep_column = add(f"keep:{union.id}", r.keep_while, "daily", True)

    steps: list[Step] = []
    bonus: list[tuple[str, float]] = []
    tradable = _tradable(universe)
    for stage in stages[1:]:
        if isinstance(stage, FilterStage):
            space = "open" if stage.at == "open" else "daily"
            crits = tuple(
                (cid, add(f"crit:{cid}", c.when, space, True)) for cid, c in stage.criteria()
            )
            steps.append(FilterStep(stage.id, crits))
            for j, b in enumerate(stage.bonus):
                bonus.append((add(f"bonus:{stage.id}:{j}", b.when, space, True), b.points))
        elif isinstance(stage, RankStage):
            if tradable is not None:
                steps.append(_tradable_step(tradable, add))
                tradable = None
            steps.append(_rank_step(stage, add))
    if tradable is not None:
        steps.append(_tradable_step(tradable, add))
    levels = {
        name: add(f"level:{name}", text, "daily", False)
        for name, text in strategy.funnel.levels.items()
    }
    context = {
        name: add(f"ctx:{name}", text, "daily", False)
        for name, text in strategy.funnel.context.items()
    }
    entry_inputs = {
        name: add(f"d1:{name}", name, "daily", False) for name in entry_daily_names(strategy)
    }
    return FunnelPlan(
        union_id=union.id,
        branches=branches,
        branch_columns=branch_columns,
        retention=retention,
        keep_column=keep_column,
        steps=tuple(steps),
        bonus=tuple(bonus),
        levels=levels,
        context=context,
        entry_inputs=entry_inputs,
        programs=programs,
        direction=strategy.meta.direction,
        regime=_regime_plan(strategy),
    )


# Daily values the intraday runtime always reads at D-1: ATR_D1, ADR_D1, the RVOL
# denominator (ENT-001, D37) and the liquidity tier of the slippage (D24).
ENTRY_BUILTINS = ("ATR14", "ADR20", "AVGV_RTH50", "DVOL20")
ATR_D1, ADR_D1, RVOL_BASE, LIQUIDITY = ENTRY_BUILTINS


def _daily_names(node: Node) -> set[str]:
    match node:
        case Name(name=name):
            return set() if name in INTRADAY_NAMES else {name}
        case Call(args=args):
            return set[str]().union(*(_daily_names(a) for a in args))
        case Unary(operand=operand):
            return _daily_names(operand)
        case Binary(left=left, right=right):
            return _daily_names(left) | _daily_names(right)
        case Compare(operands=operands):
            return set[str]().union(*(_daily_names(o) for o in operands))
        case Number():
            return set()


def entry_daily_names(strategy: Strategy) -> list[str]:
    """Daily names read at D-1 by the entry section (`ATR14` in a filter means its value
    frozen at D-1), plus the built-in inputs of the intraday runtime."""
    names: set[str] = set(ENTRY_BUILTINS)
    texts = [c.when for c in strategy.entry.filters]
    texts += [n.when for c in strategy.entry.filters for n in c.notes]
    stop = strategy.entry.initial_stop
    if isinstance(stop, StopExpression):
        texts.append(stop.expression)
    elif isinstance(stop, StopAtrMultiple):
        names.add(stop.atr.strip().upper())
    for text in texts:
        names |= _daily_names(parse(text))
    names |= set(strategy.risk.priority_names())  # EXE-005 order of the signals (pass C)
    return sorted(names)


def _tradable(universe: UsEquities) -> str | None:
    parts: list[str] = []
    if universe.price_min > 0:
        parts.append(f"C >= {_number(universe.price_min)}")
    if universe.dollar_volume_min > 0:
        parts.append(f"DVOL{universe.liquidity_window} >= {_number(universe.dollar_volume_min)}")
    return " AND ".join(parts) or None


def _tradable_step(text: str, add: _Add) -> FilterStep:
    return FilterStep(TRADABLE, ((TRADABLE, add(f"crit:{TRADABLE}", text, "daily", True)),))


def _rank_step(stage: RankStage, add: _Add) -> RankStep:
    keys: list[tuple[str, bool]] = []
    for j, raw in enumerate(stage.by):
        text = raw.strip()
        descending = text.startswith("-")
        key = text.removeprefix("-").strip()
        if key == TIE_BREAKER:
            keys.append((TIE_BREAKER, descending))
        elif key == BONUS:
            keys.append((BONUS_COLUMN, descending))
        else:
            keys.append((add(f"rank:{stage.id}:{j}", key, "daily", False), descending))
    if all(k != TIE_BREAKER for k, _ in keys):
        keys.append((TIE_BREAKER, False))  # a total order: the replay is exact
    return RankStep(stage.id, tuple(keys), stage.max_size)


def _regime_plan(strategy: Strategy) -> RegimePlan:
    regime = strategy.regime
    if isinstance(regime, RegimeDisabled):
        return RegimePlan("disabled")
    if isinstance(regime, RegimeRules):
        programs = {
            f"regime:{name}": compile_expression(text, "daily", want="bool")
            for name, text in regime.conditions.items()
        }
        conditions = tuple(programs)
        if regime.mode == "activation" and regime.activation is not None:
            text = rb.activation_text(regime.activation, regime.conditions)
            programs["regime:activation"] = compile_expression(text, "daily", want="bool")
        _no_percentile(programs)
        return RegimePlan(
            "rules",
            programs,
            conditions,
            regime.mode,
            dict(regime.outcomes),
            regime.block_entries_if_unknown,
        )
    try:
        texts = rb.sa_expressions(regime.params)
    except ValueError as exc:
        raise FunnelError(f"regime.params : {exc}") from exc
    programs = {
        f"sa:{name}": compile_expression(
            text, "daily", want="bool" if name in rb.SA_CONDITIONS else None
        )
        for name, text in texts.items()
    }
    programs["sa:vix_close"] = compile_expression("VIX.C", "daily")
    conditions = tuple(f"sa:{name}" for name in rb.SA_CONDITIONS)
    return RegimePlan(
        "situational_awareness",
        programs,
        conditions,
        block_if_unknown=regime.block_entries_if_unknown,
    )


def _no_percentile(programs: Mapping[str, Program]) -> None:
    for name, program in programs.items():
        if program.ranks:
            raise FunnelError(
                f"{name} : un percentile n'a pas de sens sur la seule série SPY du régime"
            )


# --- regime -------------------------------------------------------------------------------


def regime_sessions(
    plan: RegimePlan,
    references: Mapping[str, pl.DataFrame],
    calendar: TradingCalendar,
    sessions: Sequence[date],
) -> pl.DataFrame:
    """One row per session D: the regime read on the reference rows of D-1."""
    days = sorted(sessions)
    base = pl.DataFrame({"session": days}, schema={"session": pl.Date})
    if plan.kind == "disabled":
        return base.with_columns(
            pl.lit(None, pl.String).alias("regime_outcome"),
            pl.lit(None, pl.Int64).alias("regime_unfavourable"),
            pl.lit(1.0).alias("size_multiplier"),
            pl.lit(True).alias("allow_long"),
            pl.lit(True).alias("allow_short"),
            pl.lit(False).alias("regime_unknown"),
            pl.lit(False).alias("regime_blocked"),
        )
    if "SPY" not in references:
        raise FunnelError("série de référence SPY absente : le régime ne peut pas être évalué")
    if plan.kind == "situational_awareness" and "VIX" not in references:
        raise FunnelError(
            "série VIX absente (base/market/vix.parquet) : la SA ne peut pas être évaluée"
        )
    spy = prepare(references["SPY"], calendar)
    values = evaluate(spy, plan.programs, references).select("session", *plan.programs)
    previous = base.with_columns(
        pl.col("session").map_elements(calendar.previous_session, return_dtype=pl.Date).alias("d1")
    )
    rows = previous.join(values.rename({"session": "d1"}), on="d1", how="left").drop("d1")
    resolved = [_resolve(plan, row) for row in rows.iter_rows(named=True)]
    table = pl.DataFrame(
        resolved,
        schema={
            "regime_outcome": pl.String,
            "regime_unfavourable": pl.Int64,
            "size_multiplier": pl.Float64,
            "allow_long": pl.Boolean,
            "allow_short": pl.Boolean,
            "regime_unknown": pl.Boolean,
            "regime_blocked": pl.Boolean,
        },
        orient="row",
    )
    detail = rows.rename({c: c.replace(":", "_") for c in plan.programs})
    return pl.concat([base, table, detail.drop("session")], how="horizontal")


def _resolve(
    plan: RegimePlan, row: Mapping[str, object]
) -> tuple[str | None, int | None, float | None, bool, bool, bool, bool]:
    values = {c: _bool(row[c]) for c in plan.conditions}
    unknown = any(v is None for v in values.values())
    if plan.kind == "situational_awareness":
        # Daily part of the SA (SPEC section 14): the multiplier needs the session note,
        # computed minute by minute in passes B and C. SA never forbids a direction.
        n = None if unknown else sum(1 for v in values.values() if v)
        blocked = unknown and plan.block_if_unknown
        return None, n, None, True, True, unknown, blocked
    if plan.mode == "activation":
        active = _bool(row["regime:activation"])
        unknown = active is None
        # An unknown regime that does not block entries reads as the inactive outcome
        # (defensive reading, decision of 2026-12-13, ADR 0015).
        resolved = rb.activation_outcome(active if active is not None else False)
    else:
        # Same case in count mode: an unknown condition counts as unfavourable (defensive
        # reading, decision of 2026-12-13, ADR 0015).
        counted = {k: (True if v is None else v) for k, v in values.items()}
        resolved = rb.count_outcome(counted, plan.outcomes)
    blocked = unknown and plan.block_if_unknown
    if blocked or resolved.outcome is None:
        return None, None, None, False, False, True, True
    outcome = plan.outcomes[resolved.outcome]
    return (
        resolved.outcome,
        resolved.unfavourable,
        outcome.size_multiplier,
        outcome.allow_long,
        outcome.allow_short,
        unknown,
        False,
    )


def _bool(value: object) -> bool | None:
    return None if value is None else bool(value)


# --- pass A -------------------------------------------------------------------------------


@dataclass(frozen=True)
class FunnelResult:
    log: pl.DataFrame  # one row per (session, candidate)
    sessions: pl.DataFrame  # one row per session: counts per stage, regime


def _ids(frame: pl.DataFrame, condition: pl.Expr) -> dict[date, frozenset[str]]:
    rows = frame.filter(condition).group_by("session").agg(pl.col("instrument_id"))
    return {s: frozenset(ids) for s, ids in rows.iter_rows()}


def _shift(
    calendar: TradingCalendar, hits: Mapping[date, frozenset[str]]
) -> dict[date, frozenset[str]]:
    out: dict[date, frozenset[str]] = {}
    for day, ids in hits.items():
        try:
            out[calendar.next_session(day)] = ids
        except LookupError:
            continue  # beyond the calendar: no session to be a candidate for
    return out


def registry_candidates(
    results: pl.DataFrame, calendar: TradingCalendar, plan: FunnelPlan, *, start: date
) -> pl.DataFrame:
    """Candidates of each session from `start` on, with their labels (session,
    instrument_id, labels). The registry runs from the first session of `results`."""
    member = pl.col(lib.IN_UNIVERSE)
    universe = _ids(results, member)
    close_hits: dict[str, dict[date, frozenset[str]]] = {}
    open_hits: dict[str, dict[date, frozenset[str]]] = {}
    for branch_id, column in plan.branch_columns.items():
        # a detection needs the instrument in the universe of the evaluated row
        hits = _ids(results, member & pl.col(column).fill_null(False))
        if plan.branches[branch_id].at == "open":
            open_hits[branch_id] = _shift(calendar, hits)  # row D-1 + open of D -> D
        else:
            close_hits[branch_id] = hits
    keep = (
        _ids(results, member & pl.col(plan.keep_column).fill_null(False))
        if plan.keep_column is not None
        else {}
    )
    days = sorted(results.get_column("session").unique().to_list())
    empty: frozenset[str] = frozenset()
    state = reg.State()
    rows: list[tuple[date, str, list[str]]] = []
    for day in days:
        state = reg.open_session(
            state, plan.branches, {b: h.get(day, empty) for b, h in open_hits.items()}
        )
        if day >= start:
            # the universe of D: an instrument that left it is no candidate that session
            members = universe.get(day, empty)
            for instrument, labels in reg.candidates(state).items():
                if instrument in members:
                    rows.append((day, instrument, sorted(labels)))
        state = reg.close_session(
            state,
            plan.branches,
            {b: h.get(day, empty) for b, h in close_hits.items()},
            week_end=calendar.is_week_end(day),
            retention=plan.retention,
            keep=keep.get(day, empty),
        )
    return pl.DataFrame(
        rows,
        schema={
            "session": pl.Date,
            "instrument_id": pl.String,
            "labels": pl.List(pl.String),
        },
        orient="row",
    )


def _previous_rows(
    results: pl.DataFrame, calendar: TradingCalendar, columns: Sequence[str]
) -> pl.DataFrame:
    """Values of the row of D-1, keyed by D (`session`)."""
    days = sorted(results.get_column("session").unique().to_list())
    following: list[date | None] = []
    for d in days:
        try:
            following.append(calendar.next_session(d))
        except LookupError:
            following.append(None)
    mapping = pl.DataFrame(
        {"d1": days, "session": following}, schema={"d1": pl.Date, "session": pl.Date}
    )
    return (
        results.select(pl.col("session").alias("d1"), "instrument_id", *columns)
        .join(mapping, on="d1")
        .drop("d1")
    )


def run_funnel(
    results: pl.DataFrame,
    references: Mapping[str, pl.DataFrame],
    calendar: TradingCalendar,
    plan: FunnelPlan,
    *,
    start: date,
    end: date,
) -> FunnelResult:
    """Pass A over [start, end]. `results`: one row per (instrument, session) with
    `in_universe`, `ticker` and one column per program of the plan, from the first session
    of the data (warm-up of the registry) to `end` at least."""
    results = results.filter(pl.col("session") <= end)
    cands = registry_candidates(results, calendar, plan, start=start)
    previous = _previous_rows(results, calendar, plan.row_columns)
    tickers = results.select("session", "instrument_id", "ticker")
    log = (
        cands.join(previous, on=["session", "instrument_id"], how="left")
        .join(tickers, on=["session", "instrument_id"], how="left")
        .sort("session", "instrument_id")
    )
    log = _statuses(log, plan)
    log, counts = _steps(log, plan)
    days = [d for d in sorted(results.get_column("session").unique().to_list()) if d >= start]
    regime = regime_sessions(plan.regime, references, calendar, days)
    allowed = "allow_long" if plan.direction == "long" else "allow_short"
    log = log.join(regime.select("session", allowed, "regime_blocked"), on="session", how="left")
    ok = pl.col(allowed).fill_null(False) & ~pl.col("regime_blocked").fill_null(True)
    log = log.with_columns((pl.col("selected") & ok).alias("actionable"))
    log = log.with_columns(
        pl.when(pl.col("selected") & ~pl.col("actionable"))
        .then(pl.lit(REGIME_STAGE))
        .otherwise(pl.col("stopped_at"))
        .alias("stopped_at")
    ).drop(allowed, "regime_blocked")
    sessions = _sessions(results, log, counts, regime, calendar, plan, start)
    return FunnelResult(_final_columns(log, plan), sessions)


def _statuses(log: pl.DataFrame, plan: FunnelPlan) -> pl.DataFrame:
    """Failed criteria (FALSE and UNKNOWN apart) and bonus points of each row."""
    crits = plan.criteria

    def ids(status: Literal["false", "unknown"]) -> pl.Expr:
        hits: list[pl.Expr] = []
        for cid, column in crits:
            value = pl.col(column)
            hit = value.is_null() if status == "unknown" else (value.is_not_null() & ~value)
            hits.append(pl.when(hit).then(pl.lit(cid)))
        return pl.concat_list(hits).list.drop_nulls()

    if crits:
        failed, unknown = ids("false"), ids("unknown")
    else:
        failed = unknown = pl.lit([], pl.List(pl.String))
    points = (
        pl.sum_horizontal(
            [
                pl.when(pl.col(c).fill_null(False)).then(pl.lit(p)).otherwise(0.0)
                for c, p in plan.bonus
            ]
        )
        if plan.bonus
        else pl.lit(0.0)
    )
    return log.with_columns(
        failed.alias("failed"), unknown.alias("unknown"), points.alias(BONUS_COLUMN)
    ).with_columns(
        (pl.col("failed").list.len() + pl.col("unknown").list.len())
        .cast(pl.Int32)
        .alias("n_failed")
    )


def _steps(log: pl.DataFrame, plan: FunnelPlan) -> tuple[pl.DataFrame, list[str]]:
    """Run the filter and rank stages in order: `selected` (still alive after the last
    one), `stopped_at` (first stage that eliminated the row), `rank` (of the last rank
    stage, among the rows still alive before it)."""
    log = log.with_columns(
        pl.lit(True).alias("__alive"),
        pl.lit(None, pl.String).alias("stopped_at"),
        pl.lit(None, pl.Int32).alias("rank"),
    )
    counts: list[str] = []
    for step in plan.steps:
        before = pl.col("__alive")
        if isinstance(step, FilterStep):
            ok = pl.all_horizontal([pl.col(c).fill_null(False) for _, c in step.criteria])
            log = log.with_columns(
                pl.when(before & ~ok)
                .then(pl.lit(step.id))
                .otherwise(pl.col("stopped_at"))
                .alias("stopped_at"),
                (before & ok).alias("__alive"),
            )
        else:
            log = _rank(log, step)
        log = log.with_columns(pl.col("__alive").alias(f"__n:{step.id}"))
        counts.append(step.id)
    return log.rename({"__alive": "selected"}), counts


def _rank(log: pl.DataFrame, step: RankStep) -> pl.DataFrame:
    columns = [c for c, _ in step.keys]
    descending = [d for _, d in step.keys]
    ranked = (
        log.with_columns((~pl.col("__alive")).alias("__dead"))
        .sort(
            ["session", "__dead", *columns],
            descending=[False, False, *descending],
            nulls_last=True,
        )
        .with_columns(pl.int_range(1, pl.len() + 1, dtype=pl.Int32).over("session").alias("__r"))
    )
    alive = pl.col("__alive")
    kept = alive & (pl.col("__r") <= step.max_size)
    return (
        ranked.with_columns(
            pl.when(alive).then(pl.col("__r")).otherwise(pl.col("rank")).alias("rank"),
            pl.when(alive & ~kept)
            .then(pl.lit(step.id))
            .otherwise(pl.col("stopped_at"))
            .alias("stopped_at"),
            kept.alias("__alive"),
        )
        .drop("__dead", "__r")
        .sort("session", "instrument_id")
    )


def _final_columns(log: pl.DataFrame, plan: FunnelPlan) -> pl.DataFrame:
    levels = [pl.col(col).alias(f"level_{name}") for name, col in plan.levels.items()]
    return log.select(
        "session",
        "instrument_id",
        "ticker",
        "labels",
        "selected",
        "actionable",
        "rank",
        "stopped_at",
        "n_failed",
        "failed",
        "unknown",
        BONUS_COLUMN,
        *levels,
        *[pl.col(col).alias(f"D1.{name}") for name, col in plan.entry_inputs.items()],
        *[pl.col(col).alias(f"ctx_{name}") for name, col in plan.context.items()],
    )


def _sessions(
    results: pl.DataFrame,
    log: pl.DataFrame,
    counts: Sequence[str],
    regime: pl.DataFrame,
    calendar: TradingCalendar,
    plan: FunnelPlan,
    start: date,
) -> pl.DataFrame:
    universe = (
        results.filter((pl.col("session") >= start) & pl.col(lib.IN_UNIVERSE))
        .group_by("session")
        .agg(pl.len().cast(pl.Int64).alias("universe"))
    )
    per = log.group_by("session").agg(
        pl.len().cast(pl.Int64).alias(plan.union_id),
        *[pl.col(f"__n:{s}").sum().cast(pl.Int64).alias(s) for s in counts],
        pl.col("actionable").sum().cast(pl.Int64).alias("actionable"),
    )
    stage_columns = [plan.union_id, *counts, "actionable"]
    out = (
        regime.select("session")
        .with_columns(
            pl.col("session")
            .map_elements(calendar.is_week_end, return_dtype=pl.Boolean)
            .alias("week_end")
        )
        .join(universe, on="session", how="left")
        .join(per, on="session", how="left")
        .with_columns([pl.col(c).fill_null(0) for c in ["universe", *stage_columns]])
        .join(regime, on="session", how="left")
    )
    return out.sort("session")


def register_blocks(registry: Registry) -> None:
    """Pass A runs the regimes and the funnel stages (`noam strategy validate`)."""
    registry.register("regime", "rules", regime_sessions)
    registry.register("regime", "noam_situational_awareness", regime_sessions)
    registry.register("stage", "union", registry_candidates)
    registry.register("stage", "filter", run_funnel)
    registry.register("stage", "rank", run_funnel)


register_blocks(REGISTRY)

__all__ = [
    "TRADABLE",
    "FilterStep",
    "FunnelError",
    "FunnelPlan",
    "FunnelResult",
    "RankStep",
    "RegimePlan",
    "compile_plan",
    "regime_sessions",
    "register_blocks",
    "registry_candidates",
    "run_funnel",
]
