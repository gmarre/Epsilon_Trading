"""NOAM scan catalogue (SPEC v1.1 section 4bis) and mandatory filters of the ACTIONNABLE list
(sections 4, 8, 9), written in the expression language.

These strings are the ones the strategy file `strategies/noam/strategy.yaml` will carry
(P1-07): the catalogue exercises the parser on the real rules and feeds the validation
commands (`noam features stats`, `explain`, `parity`).

Evaluation rows: the Weekly scans run on the last session of the week, SCN-004 after each
close, SCN-003 at 09:30 on the row of the previous close plus the official open (space
`open`). The mandatory filters run on the row of D-1 for a candidate of the session D.
"""

from __future__ import annotations

from dataclasses import dataclass

from noam.features.expr.compiler import Program, Space, compile_expression

SCN001_BASE = "C > 1 AND ADR20 > 4 AND C > AVGC20 > AVGC50 > AVGC200 AND AVGV90 > 500000"


@dataclass(frozen=True)
class Rule:
    id: str
    expr: str
    space: Space = "daily"
    label: str = ""


WEEKLY: tuple[Rule, ...] = (
    Rule("SC-W01", "rank_pct(PERF21) >= 90 AND rank_pct(MOM) >= 90", label="1M top 10 %"),
    Rule("SC-W02", "rank_pct(PERF63) >= 90 AND rank_pct(MOM) >= 90", label="3M top 10 %"),
    Rule("SC-W03", "rank_pct(PERF126) >= 90 AND rank_pct(MOM) >= 90", label="6M top 10 %"),
    Rule("SC-W04", "rank_pct(MOM) >= 90", label="MOM 1-3-6 top 10 %"),
    Rule("SC-W05", "rank_pct(MOM) >= 90 AND RSL >= max(RSL, 21)", label="RS New High"),
    Rule("SC-W06", "H >= MAXH252", label="New 52 week high"),
)

BASE = Rule("SCN-001", SCN001_BASE, label="Socle des scans Weekly")
GAP = Rule(
    "SCN-003",
    "C > 1 AND ADR20 > 2.5 AND C > AVGC50 > AVGC200 AND AVGC20 > AVGC50 > AVGC200 "
    "AND AVGV90 > 500000 AND gap_pct >= 2",
    space="open",
    label="Gap Up (09:30)",
)
POWER = Rule(
    "SCN-004",
    "C > 1 AND ADR20 > 4 AND C > AVGC20 > AVGC50 > AVGC200 AND rank_pct(MOM) >= 90 "
    "AND V > 90000 AND NR7",
    label="Power Consolidation",
)
KEEP = Rule("SCN-006", f"{SCN001_BASE} AND rank_pct(MOM) >= 80", label="Maintien (hystérésis)")

# Mandatory filters by stage of the funnel cascade, evaluated on the row of D-1.
FILTER_STAGES: tuple[tuple[str, tuple[Rule, ...]], ...] = (
    (
        "tendance",
        (
            Rule("TEC-002", "C > AVGC20 AND C > AVGC50 AND C > AVGC200", label="Prix > MM"),
            Rule("TEC-003", "AVGC20 > AVGC50 AND AVGC50 > AVGC200", label="Alignement"),
        ),
    ),
    (
        "momentum",
        (
            Rule("MOM-001", "RS25 > 0", label="Force relative"),
            Rule("MOM-002", "MOM_RATING > 85", label="Rating de momentum"),
            Rule("MOM-003", "ADR20 > 4", label="ADR"),
            Rule("MOM-004", "EXT50 < 5", label="Extension"),
            Rule("TEC-004", "RSI14 >= 50", label="RSI"),
            Rule("TEC-005", "NOT bear_div(2, 2, 3, 10)", label="Pas de divergence"),
        ),
    ),
    (
        "base",
        (
            Rule("CON-001", "base_len(5, 20, 15, 20, 15) >= 5", label="Base"),
            Rule("TEC-007", "base_updown(5, 20, 15, 20, 15) >= 1.2", label="Participation"),
        ),
    ),
    (
        "achat",
        (Rule("MAR-002", "C >= 5 AND DVOL20 >= 20000000", label="Négociabilité"),),
    ),
)

# Ranking of the ACTIONNABLE list (FON-009, D12): QG_SCORE (unknown = 50 in V1, so equal
# for all), then the momentum rating, then instrument_id; capped at max_size.
RANK_BY = "MOM_RATING"
MAX_SIZE = 300
PIVOT = "base_high(5, 20, 15, 20, 15)"  # CON-001: frozen high of the base


def all_rules() -> tuple[Rule, ...]:
    filters = tuple(rule for _, rules in FILTER_STAGES for rule in rules)
    return (BASE, *WEEKLY, GAP, POWER, KEEP, *filters)


def programs(rules: tuple[Rule, ...] | None = None) -> dict[str, Program]:
    """Compiled rules by id, plus the ranking value."""
    out = {
        rule.id: compile_expression(rule.expr, rule.space, want="bool")
        for rule in rules or all_rules()
    }
    out[RANK_BY] = compile_expression(RANK_BY)
    return out
