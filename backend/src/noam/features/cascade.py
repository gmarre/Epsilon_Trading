"""Funnel cascade for validation: scan counts and remaining stocks at each stage, per session.

Provisional reading of the funnel (pass A comes with P1-08 and will reuse the same blocks):
universe of D -> candidates of D after retention (SCN-006 registry) -> trend -> momentum ->
base -> purchase (MAR-002) -> ACTIONNABLE (ranked, capped at 300). Filters are those of the
row of D-1; a missing value (UNKNOWN) eliminates.

Input `results`: one row per (instrument, session) with `in_universe`, one boolean column per
rule id of `noam.features.scans` and the ranking column `MOM_RATING`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.features import scans
from noam.strategy.blocks import retention

STAGES = ("univers", "scans", "tendance", "momentum", "base", "achat", "actionnable")


@dataclass(frozen=True)
class Cascade:
    per_session: pl.DataFrame  # session, week_end, counts by scan and by stage
    eliminations: pl.DataFrame  # session, stage, rule, eliminated
    actionable: pl.DataFrame  # session, instrument_id, rank, labels
    candidates: pl.DataFrame  # session, instrument_id, labels (after retention)


def _ids(df: pl.DataFrame, column: str) -> dict[date, frozenset[str]]:
    rows = df.filter(pl.col(column)).group_by("session").agg(pl.col("instrument_id"))
    return {s: frozenset(ids) for s, ids in rows.iter_rows()}


def cascade(
    results: pl.DataFrame,
    calendar: TradingCalendar,
    *,
    start: date,
    params: retention.RetentionParams | None = None,
    max_size: int = scans.MAX_SIZE,
) -> Cascade:
    params = params or retention.RetentionParams()
    weekly_ids = [rule.id for rule in scans.WEEKLY]
    base = pl.col(scans.BASE.id).fill_null(False)
    member = pl.col("in_universe")
    flags = results.with_columns(
        [(member & base & pl.col(i).fill_null(False)).alias(i) for i in weekly_ids]
        + [
            (member & pl.col(rule.id).fill_null(False)).alias(rule.id)
            for rule in (scans.GAP, scans.POWER, scans.KEEP)
        ]
    )
    days = sorted(results.get_column("session").unique().to_list())
    week_end = {d: calendar.is_week_end(d) for d in days}
    weekly = {i: _ids(flags, i) for i in weekly_ids}
    keep = _ids(flags, scans.KEEP.id)
    power = _ids(flags, scans.POWER.id)
    # SCN-003 is evaluated at 09:30 of D on the row of D-1 (open space): gap of D.
    gap_rows = _ids(flags, scans.GAP.id)
    gaps = {_next(calendar, d): ids for d, ids in gap_rows.items()}
    universe = _ids(results, "in_universe")

    state = retention.RegistryState()
    candidate_rows: list[tuple[date, str, str]] = []
    counts: list[dict[str, object]] = []
    for day in days:
        todays = retention.candidates(state, gaps.get(day, frozenset()))
        if day >= start:
            members = universe.get(day, frozenset())
            for instrument, labels in todays.items():
                if instrument in members:
                    candidate_rows.append((day, instrument, ",".join(sorted(labels))))
            row: dict[str, object] = {
                "session": day,
                "week_end": week_end[day],
                "univers": len(members),
                "SCN-003": len(gaps.get(day, frozenset()) & members),
                "SCN-004": len(power.get(day, frozenset())),
            }
            if week_end[day]:
                union: set[str] = set()
                for i in weekly_ids:
                    hits = weekly[i].get(day, frozenset())
                    row[i] = len(hits)
                    union |= hits
                row["SCN-002"] = len(union)
            counts.append(row)
        detected: dict[str, set[str]] = defaultdict(set)
        if week_end[day]:
            for i in weekly_ids:
                for instrument in weekly[i].get(day, frozenset()):
                    detected[instrument].add(i)
        state = retention.close(
            state,
            retention.CloseScans(
                week_end=week_end[day],
                weekly={k: frozenset(v) for k, v in detected.items()},
                keep=keep.get(day, frozenset()),
                power=power.get(day, frozenset()),
            ),
            params,
        )
    per_session = pl.DataFrame(counts, infer_schema_length=None)
    candidates = pl.DataFrame(
        candidate_rows,
        schema={"session": pl.Date, "instrument_id": pl.String, "labels": pl.String},
        orient="row",
    )
    checked = _checked(results, candidates, calendar)
    staged, eliminations = _filter_stages(checked, max_size)
    per_session = per_session.join(staged, on="session", how="left").with_columns(
        [pl.col(s).fill_null(0) for s in STAGES[1:]]
    )
    return Cascade(per_session, eliminations, _actionable(checked, max_size), candidates)


def _next(calendar: TradingCalendar, day: date) -> date:
    return calendar.next_session(day)


def _previous_rows(results: pl.DataFrame, calendar: TradingCalendar) -> pl.DataFrame:
    """Filter values of the row of D-1, keyed by D (`for_session`)."""
    days = sorted(results.get_column("session").unique().to_list())
    mapping = pl.DataFrame(
        {"session": days, "for_session": [_next(calendar, d) for d in days]},
        schema={"session": pl.Date, "for_session": pl.Date},
    )
    filters = [rule.id for _, rules in scans.FILTER_STAGES for rule in rules]
    return (
        results.select("session", "instrument_id", *filters, scans.RANK_BY)
        .join(mapping, on="session")
        .drop("session")
    )


def _checked(
    results: pl.DataFrame, candidates: pl.DataFrame, calendar: TradingCalendar
) -> pl.DataFrame:
    previous = _previous_rows(results, calendar)
    return candidates.join(
        previous,
        left_on=["session", "instrument_id"],
        right_on=["for_session", "instrument_id"],
        how="left",
    )


def _filter_stages(checked: pl.DataFrame, max_size: int) -> tuple[pl.DataFrame, pl.DataFrame]:
    alive = pl.lit(True)
    counts = [pl.len().alias("scans")]
    elim: list[pl.DataFrame] = []
    for stage, rules in scans.FILTER_STAGES:
        for rule in rules:
            # FALSE and UNKNOWN apart: a rule that needs another one (TEC-007 needs the base
            # of CON-001) is UNKNOWN wherever that one fails, and is not what eliminates.
            value = pl.col(rule.id)
            elim.append(
                checked.group_by("session")
                .agg(
                    (alive & value.is_not_null() & ~value).sum().alias("false"),
                    (alive & value.is_null()).sum().alias("unknown"),
                )
                .with_columns(pl.lit(stage).alias("stage"), pl.lit(rule.id).alias("rule"))
            )
        stage_ok = pl.all_horizontal([pl.col(r.id).fill_null(False) for r in rules])
        alive = alive & stage_ok
        counts.append(alive.sum().alias(stage))
    per = checked.group_by("session").agg(counts)
    per = per.with_columns(
        pl.min_horizontal(pl.col("achat"), pl.lit(max_size)).alias("actionnable")
    )
    eliminations = pl.concat(elim).select("session", "stage", "rule", "false", "unknown")
    return per, eliminations


def _actionable(checked: pl.DataFrame, max_size: int) -> pl.DataFrame:
    """ACTIONNABLE rows: all filters TRUE at D-1, ranked by MOM_RATING then instrument_id."""
    every = [pl.col(r.id).fill_null(False) for _, rules in scans.FILTER_STAGES for r in rules]
    passed = checked.filter(pl.all_horizontal(every))
    ranked = passed.sort(
        ["session", scans.RANK_BY, "instrument_id"],
        descending=[False, True, False],
        nulls_last=True,
    ).with_columns(pl.int_range(1, pl.len() + 1).over("session").alias("rank"))
    return ranked.filter(pl.col("rank") <= max_size).select(
        "session", "instrument_id", "rank", "labels"
    )


def yearly(per_session: pl.DataFrame, columns: Sequence[str]) -> pl.DataFrame:
    """min / median / p95 / max per year of each count column (sessions where it exists)."""
    frames: list[pl.DataFrame] = []
    for column in columns:
        if column not in per_session.columns:
            continue
        values = per_session.filter(pl.col(column).is_not_null()).with_columns(
            pl.col(column).cast(pl.Int64)
        )
        frames.append(
            values.group_by(pl.col("session").dt.year().alias("year"))
            .agg(
                pl.len().alias("sessions"),
                pl.col(column).min().alias("min"),
                pl.col(column).median().cast(pl.Float64).alias("median"),
                pl.col(column).quantile(0.95, interpolation="linear").cast(pl.Float64).alias("p95"),
                pl.col(column).max().alias("max"),
            )
            .with_columns(pl.lit(column).alias("count"))
        )
    return (
        pl.concat(frames)
        .select("count", "year", "sessions", "min", "median", "p95", "max")
        .sort("count", "year")
    )


def top_eliminations(eliminations: pl.DataFrame) -> pl.DataFrame:
    """Per year and stage, FALSE and UNKNOWN counts by rule among the rows still alive before
    the stage, summed over the sessions; most FALSE first."""
    return (
        eliminations.group_by(pl.col("session").dt.year().alias("year"), "stage", "rule")
        .agg(pl.col("false").sum(), pl.col("unknown").sum())
        .sort(["year", "stage", "false"], descending=[False, False, True])
    )


__all__ = ["STAGES", "Cascade", "cascade", "top_eliminations", "yearly"]
