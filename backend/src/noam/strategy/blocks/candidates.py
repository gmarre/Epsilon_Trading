"""Candidate registry of a union stage: branch validity and retention (STRATEGY_TEMPLATE §3).

A pure state machine advanced one session at a time; it generalises the SCN-006 registry
of `retention.py` to the branches of any strategy. One member per (instrument, branch).

For a session s:

1. `open_session(state, hits)` adds the detections of the branches evaluated at 09:30 of s
   (`at: open`, row of s-1 plus the official open of s): candidates from s on.
2. `candidates(state)` lists the instruments with at least one valid member, with the ids
   of their branches (and `retained` when a member is kept by retention).
3. `close_session(state, detections, keep, week_end)` runs after the close of s:
   - every member ages by one session (`remaining` - 1, `since_detection` + 1);
   - detections of the `at: close` branches whose cadence fires (daily: every close;
     weekly: last session of the week) renew their member: valid for the next
     `valid_sessions` sessions;
   - a weekly member is valid until the next week end at most: at that close, a member not
     detected again expires, whatever its remaining sessions;
   - retention, at the closes of its `check` cadence: an expiring member of a branch whose
     cadence is in `applies_to` stays one more period (until the next check) if the
     instrument meets `keep_while` at this close and fewer than
     `max_sessions_without_detection` sessions have passed since its last detection
     (`hysteresis`); in `fixed` mode nothing is kept. An instrument detected again at this
     close by a branch of a cadence in `applies_to` keeps only its fresh members: the new
     detection supersedes the old ones (as the SCN-006 cohort of `retention.py`, one member
     per instrument).

The registry knows nothing of the mandatory filters, nor of the universe: callers pass
detections already restricted to the universe of the evaluated row.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal

Cadence = Literal["daily", "weekly"]
RETAINED = "retained"


@dataclass(frozen=True)
class BranchSpec:
    id: str
    cadence: Cadence
    at: Literal["close", "open"]
    valid_sessions: int


@dataclass(frozen=True)
class RetentionSpec:
    mode: Literal["fixed", "hysteresis"]
    applies_to: frozenset[Cadence]
    check: Cadence
    max_sessions_without_detection: int


@dataclass(frozen=True)
class Member:
    remaining: int  # candidate sessions left, the next one included
    since_detection: int
    retained: bool = False


Key = tuple[str, str]  # (instrument, branch id)


@dataclass(frozen=True)
class State:
    members: Mapping[Key, Member] = field(default_factory=lambda: MappingProxyType({}))


def open_session(
    state: State, branches: Mapping[str, BranchSpec], hits: Mapping[str, frozenset[str]]
) -> State:
    """Add the detections made at the open of the session (branches `at: open`)."""
    if not any(hits.values()):
        return state
    members = dict(state.members)
    for branch_id, instruments in hits.items():
        spec = branches[branch_id]
        for instrument in instruments:
            members[(instrument, branch_id)] = Member(spec.valid_sessions, 0)
    return State(MappingProxyType(members))


def candidates(state: State) -> dict[str, frozenset[str]]:
    """Candidates of the current session with their labels (branch ids, `retained`)."""
    out: dict[str, set[str]] = {}
    for (instrument, branch_id), member in state.members.items():
        if member.remaining > 0:
            labels = out.setdefault(instrument, set())
            labels.add(branch_id)
            if member.retained:
                labels.add(RETAINED)
    return {k: frozenset(v) for k, v in sorted(out.items())}


def close_session(
    state: State,
    branches: Mapping[str, BranchSpec],
    detections: Mapping[str, frozenset[str]],
    *,
    week_end: bool,
    retention: RetentionSpec | None = None,
    keep: frozenset[str] = frozenset(),
) -> State:
    """State after the close of a session. `detections`: branch id -> instruments detected
    at this close (only `at: close` branches whose cadence fires are read)."""
    fired = {
        b: ids
        for b, ids in detections.items()
        if branches[b].at == "close" and (branches[b].cadence == "daily" or week_end)
    }
    check = retention is not None and (retention.check == "daily" or week_end)
    fresh: set[str] = set()
    if retention is not None:
        for b, ids in fired.items():
            if branches[b].cadence in retention.applies_to:
                fresh |= ids
    members: dict[Key, Member] = {}
    for key, member in state.members.items():
        instrument, branch_id = key
        if instrument in fired.get(branch_id, frozenset()):
            continue  # renewed below
        spec = branches[branch_id]
        aged = Member(member.remaining - 1, member.since_detection + 1, member.retained)
        expiring = aged.remaining <= 0 or (spec.cadence == "weekly" and week_end)
        if not expiring:
            members[key] = aged
            continue
        if (
            check
            and retention is not None
            and retention.mode == "hysteresis"
            and spec.cadence in retention.applies_to
            and instrument in keep
            and instrument not in fresh
            and aged.since_detection < retention.max_sessions_without_detection
        ):
            members[key] = Member(_period(spec), aged.since_detection, True)
    for branch_id, instruments in fired.items():
        spec = branches[branch_id]
        for instrument in instruments:
            members[(instrument, branch_id)] = Member(spec.valid_sessions, 0)
    return State(MappingProxyType(dict(sorted(members.items()))))


def _period(spec: BranchSpec) -> int:
    """Validity granted by retention: until the next check (a weekly member expires at the
    next week end anyway; a daily one gets one more session)."""
    return spec.valid_sessions if spec.cadence == "weekly" else 1
