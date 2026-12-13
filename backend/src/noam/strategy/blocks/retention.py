"""Candidate registry with validity and retention (SPEC SCN-006, D39, D43).

A pure state machine advanced one session at a time. For a session s:

1. `candidates(state, gaps)` gives the candidates of s, known before its open (09:30 for
   the gap scan): the Weekly cohort fixed at the last week end, the Power Consolidation
   detections of the previous `power_valid_sessions` closes, and the gaps detected at the
   official open of s.
2. `close(state, scans, params)` runs after the close of s: it ages the cohort, records the
   Power detections and, after the last session of the week, renews the Weekly cohort.

Weekly cohort (hysteresis mode, profile of reference):
- entry: detected by a SCN-002 scan at the week end, candidate for the sessions of the
  following week;
- keep, checked at each week end: a member not detected again stays one more week if the
  SCN-001 base holds and percentile(MOM) >= 80 (`keep`); otherwise it leaves at this week end;
- maximum age: a member kept only by hysteresis leaves once `max_sessions_without_detection`
  sessions have passed since its last detection; a new detection resets the count.
In fixed mode a member leaves at the first week end without a new detection.

The registry knows nothing of the mandatory filters: a member that breaks its MA50 on a
Wednesday stays in the cohort (it is simply not ACTIONNABLE the next session).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

RetentionMode = Literal["hysteresis", "fixed"]

GAP = "SCN-003"
POWER = "SCN-004"
RETAINED = "SCN-006"  # kept by hysteresis, not detected at the last week end


@dataclass(frozen=True)
class RetentionParams:
    """SCN-006 parameters (SPEC v1.1, defaults of the profile of reference)."""

    mode: RetentionMode = "hysteresis"
    max_sessions_without_detection: int = 20
    power_valid_sessions: int = 5
    gap_valid_sessions: int = 1  # the gap session only (D43)

    def __post_init__(self) -> None:
        if self.max_sessions_without_detection < 1 or self.power_valid_sessions < 1:
            raise ValueError("validity windows must be at least one session")
        if self.gap_valid_sessions != 1:
            # TODO(RULE?): D43 fixes the gap validity at one session; a longer validity would
            # need to say whether the gap must be re-confirmed. Not supported.
            raise ValueError("gap_valid_sessions other than 1 is not supported")


@dataclass(frozen=True)
class Member:
    labels: frozenset[str]  # scans of the last detection (SC-W01…), plus SCN-006 if kept
    sessions_since_detection: int


@dataclass(frozen=True)
class RegistryState:
    cohort: Mapping[str, Member] = field(default_factory=lambda: MappingProxyType({}))
    power: Mapping[str, int] = field(  # instrument -> remaining sessions of validity
        default_factory=lambda: MappingProxyType({})
    )


@dataclass(frozen=True)
class CloseScans:
    """Scan results after the close of a session.

    `weekly` and `keep` are read only when `week_end` is true: instruments detected by a
    SCN-002 scan (with the scan labels), and instruments meeting the keep condition.
    """

    week_end: bool
    weekly: Mapping[str, frozenset[str]] = field(default_factory=lambda: MappingProxyType({}))
    keep: frozenset[str] = frozenset()
    power: frozenset[str] = frozenset()


def candidates(
    state: RegistryState, gaps: frozenset[str] = frozenset()
) -> dict[str, frozenset[str]]:
    """Candidates of the session that follows `state`, with their scan labels."""
    out: dict[str, set[str]] = {}
    for instrument, member in state.cohort.items():
        out.setdefault(instrument, set()).update(member.labels)
    for instrument, remaining in state.power.items():
        if remaining > 0:
            out.setdefault(instrument, set()).add(POWER)
    for instrument in gaps:
        out.setdefault(instrument, set()).add(GAP)
    return {k: frozenset(v) for k, v in sorted(out.items())}


def close(state: RegistryState, scans: CloseScans, params: RetentionParams) -> RegistryState:
    """State after the close of a session."""
    power = {k: v - 1 for k, v in state.power.items() if v - 1 > 0}
    for instrument in scans.power:
        power[instrument] = params.power_valid_sessions
    cohort = {k: Member(m.labels, m.sessions_since_detection + 1) for k, m in state.cohort.items()}
    if scans.week_end:
        cohort = _renew(cohort, scans, params)
    return RegistryState(MappingProxyType(dict(sorted(cohort.items()))), MappingProxyType(power))


def _renew(
    cohort: dict[str, Member], scans: CloseScans, params: RetentionParams
) -> dict[str, Member]:
    renewed: dict[str, Member] = {}
    for instrument, member in cohort.items():
        if instrument in scans.weekly or params.mode == "fixed":
            continue
        too_old = member.sessions_since_detection >= params.max_sessions_without_detection
        if instrument in scans.keep and not too_old:
            renewed[instrument] = Member(
                member.labels | {RETAINED}, member.sessions_since_detection
            )
    for instrument, labels in scans.weekly.items():
        renewed[instrument] = Member(frozenset(labels), 0)
    return renewed
