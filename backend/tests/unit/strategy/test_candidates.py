"""Generic candidate registry of a union stage (strategy/blocks/candidates.py)."""

from __future__ import annotations

import random
from datetime import date

from hypothesis import given, settings
from hypothesis import strategies as st

from noam.core.calendar import xnys
from noam.strategy.blocks import candidates as reg
from noam.strategy.blocks import retention

CAL = xnys()
X = "X"
NOTHING: frozenset[str] = frozenset()

W1 = reg.BranchSpec("sc_w01", "weekly", "close", 5)
W2 = reg.BranchSpec("sc_w02", "weekly", "close", 5)
POWER = reg.BranchSpec("power", "daily", "close", 5)
GAP = reg.BranchSpec("gap", "daily", "open", 1)
BRANCHES = {b.id: b for b in (W1, W2, POWER, GAP)}
HYSTERESIS = reg.RetentionSpec("hysteresis", frozenset({"weekly"}), "weekly", 20)
FIXED = reg.RetentionSpec("fixed", frozenset({"weekly"}), "weekly", 20)


def run(
    days: list[date],
    close_hits: dict[date, dict[str, frozenset[str]]],
    open_hits: dict[date, dict[str, frozenset[str]]] | None = None,
    keep: dict[date, frozenset[str]] | None = None,
    retention_spec: reg.RetentionSpec | None = HYSTERESIS,
) -> dict[date, dict[str, frozenset[str]]]:
    state = reg.State()
    out: dict[date, dict[str, frozenset[str]]] = {}
    for day in days:
        state = reg.open_session(state, BRANCHES, (open_hits or {}).get(day, {}))
        out[day] = reg.candidates(state)
        state = reg.close_session(
            state,
            BRANCHES,
            close_hits.get(day, {}),
            week_end=CAL.is_week_end(day),
            retention=retention_spec,
            keep=(keep or {}).get(day, NOTHING),
        )
    return out


def days_with(result: dict[date, dict[str, frozenset[str]]]) -> list[date]:
    return [d for d, c in result.items() if X in c]


def test_a_power_detection_is_valid_for_the_next_five_sessions() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 3, 21))
    result = run(days, {date(2025, 3, 5): {"power": frozenset({X})}})
    assert days_with(result) == days[3:8]
    assert result[days[3]][X] == frozenset({"power"})


def test_a_gap_is_a_candidate_of_its_own_session_only() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 3, 7))
    result = run(days, {}, open_hits={date(2025, 3, 5): {"gap": frozenset({X})}})
    assert days_with(result) == [date(2025, 3, 5)]


def test_a_weekly_detection_holds_the_following_week_then_expires() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 3, 21))
    result = run(days, {date(2025, 3, 7): {"sc_w01": frozenset({X})}}, retention_spec=FIXED)
    assert days_with(result) == CAL.sessions_in_range(date(2025, 3, 10), date(2025, 3, 14))


def test_a_weekly_detection_on_a_short_week_ends_at_the_next_week_end() -> None:
    # Good Friday 2025-04-18: the week of the 14th ends on Thursday the 17th.
    days = CAL.sessions_in_range(date(2025, 4, 7), date(2025, 4, 25))
    result = run(days, {date(2025, 4, 11): {"sc_w01": frozenset({X})}}, retention_spec=FIXED)
    assert days_with(result) == CAL.sessions_in_range(date(2025, 4, 14), date(2025, 4, 17))


def test_hysteresis_keeps_a_member_while_the_keep_condition_holds() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 4, 4))
    keep = {date(2025, 3, 14): frozenset({X}), date(2025, 3, 21): frozenset({X})}
    result = run(days, {date(2025, 3, 7): {"sc_w01": frozenset({X})}}, keep=keep)
    assert days_with(result) == CAL.sessions_in_range(date(2025, 3, 10), date(2025, 3, 28))
    assert result[date(2025, 3, 17)][X] == frozenset({"sc_w01", reg.RETAINED})


def test_hysteresis_stops_after_max_sessions_without_detection() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 5, 2))
    keep = {d: frozenset({X}) for d in days if CAL.is_week_end(d)}
    result = run(days, {date(2025, 3, 7): {"sc_w01": frozenset({X})}}, keep=keep)
    members = days_with(result)
    # detected on 03-07; kept at the week ends while fewer than 20 sessions have passed
    assert members[0] == date(2025, 3, 10)
    assert members[-1] == date(2025, 4, 4)


def test_a_new_detection_supersedes_the_retained_members() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 3, 21))
    hits = {
        date(2025, 3, 7): {"sc_w01": frozenset({X})},
        date(2025, 3, 14): {"sc_w02": frozenset({X})},
    }
    keep = {date(2025, 3, 14): frozenset({X})}
    result = run(days, hits, keep=keep)
    assert result[date(2025, 3, 17)][X] == frozenset({"sc_w02"})


def test_no_retention_without_the_keep_condition() -> None:
    days = CAL.sessions_in_range(date(2025, 3, 3), date(2025, 3, 21))
    result = run(days, {date(2025, 3, 7): {"sc_w01": frozenset({X})}})
    assert days_with(result) == CAL.sessions_in_range(date(2025, 3, 10), date(2025, 3, 14))


# --- equivalence with the SCN-006 registry of P1-06 ---------------------------------------

NAMES = {"sc_w01": "SC-W01", "sc_w02": "SC-W02", "power": retention.POWER, "gap": retention.GAP}
NAMES[reg.RETAINED] = retention.RETAINED


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 10**6), mode=st.sampled_from(["hysteresis", "fixed"]))
def test_same_candidates_and_labels_as_the_scn006_registry(seed: int, mode: str) -> None:
    rng = random.Random(seed)
    instruments = ["A", "B", "C"]
    days = CAL.sessions_in_range(date(2024, 12, 2), date(2025, 4, 30))

    def some(p: float) -> frozenset[str]:
        return frozenset(i for i in instruments if rng.random() < p)

    weekly = {d: {"sc_w01": some(0.3), "sc_w02": some(0.3)} for d in days}
    power = {d: some(0.08) for d in days}
    gaps = {d: some(0.05) for d in days}
    keep = {d: some(0.7) for d in days}
    spec = HYSTERESIS if mode == "hysteresis" else FIXED
    params = retention.RetentionParams(mode="hysteresis" if mode == "hysteresis" else "fixed")

    new_state = reg.State()
    old_state = retention.RegistryState()
    for day in days:
        week_end = CAL.is_week_end(day)
        new_state = reg.open_session(new_state, BRANCHES, {"gap": gaps[day]})
        new = {
            i: frozenset(NAMES[label] for label in labels)
            for i, labels in reg.candidates(new_state).items()
        }
        old = retention.candidates(old_state, gaps[day])
        assert new == old, day
        hits = {**weekly[day], "power": power[day]}
        new_state = reg.close_session(
            new_state, BRANCHES, hits, week_end=week_end, retention=spec, keep=keep[day]
        )
        detected: dict[str, set[str]] = {}
        if week_end:
            for branch in ("sc_w01", "sc_w02"):
                for i in weekly[day][branch]:
                    detected.setdefault(i, set()).add(NAMES[branch])
        old_state = retention.close(
            old_state,
            retention.CloseScans(
                week_end=week_end,
                weekly={k: frozenset(v) for k, v in detected.items()},
                keep=keep[day],
                power=power[day],
            ),
            params,
        )
