"""Candidate registry (SCN-006): SPEC cases V29, V33, V34 and short weeks."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest

from noam.core.calendar import xnys
from noam.strategy.blocks.retention import (
    GAP,
    POWER,
    RETAINED,
    CloseScans,
    RegistryState,
    RetentionParams,
    candidates,
    close,
)

CAL = xnys()
X = "X"
W04 = frozenset({"SC-W04"})

# (session) -> scans of that close; gaps of that open.
ScanFn = Callable[[date], CloseScans]
GapFn = Callable[[date], frozenset[str]]


def run(
    start: date,
    end: date,
    scans: ScanFn,
    gaps: GapFn = lambda _: frozenset(),
    params: RetentionParams | None = None,
) -> dict[date, dict[str, frozenset[str]]]:
    """Candidates of each session from start to end."""
    params = params or RetentionParams()
    state = RegistryState()
    out: dict[date, dict[str, frozenset[str]]] = {}
    for day in CAL.sessions_in_range(start, end):
        out[day] = candidates(state, gaps(day))
        state = close(state, scans(day), params)
    return out


def weekly(detect: dict[date, bool], keep: dict[date, bool]) -> ScanFn:
    def scans(day: date) -> CloseScans:
        end = CAL.is_week_end(day)
        return CloseScans(
            week_end=end,
            weekly={X: W04} if end and detect.get(day, False) else {},
            keep=frozenset({X}) if end and keep.get(day, False) else frozenset(),
        )

    return scans


def member_days(result: dict[date, dict[str, frozenset[str]]]) -> list[date]:
    return [d for d, c in result.items() if X in c]


# September 2024 has no holiday after Labor Day (Monday 2): weeks of five sessions.
FRI_1, FRI_2, FRI_3 = date(2024, 9, 6), date(2024, 9, 13), date(2024, 9, 20)
FRIDAYS = [date(2024, 9, d) for d in (13, 20, 27)] + [date(2024, 10, d) for d in (4, 11, 18, 25)]


def test_v33_hysteresis() -> None:
    # Week 1: percentile 92, detected. End of week 2: 85, base true -> kept for week 3.
    # End of week 3: 78 -> out.
    scans = weekly({FRI_1: True}, {FRI_2: True, FRI_3: False})
    result = run(date(2024, 9, 3), date(2024, 9, 30), scans)
    days = member_days(result)
    assert days == CAL.sessions_in_range(date(2024, 9, 9), FRI_3)
    assert result[date(2024, 9, 9)][X] == W04
    assert result[date(2024, 9, 16)][X] == W04 | {RETAINED}


def test_v33_fixed_variant_leaves_after_one_week() -> None:
    scans = weekly({FRI_1: True}, {FRI_2: True, FRI_3: True})
    params = RetentionParams(mode="fixed")
    days = member_days(run(date(2024, 9, 3), date(2024, 9, 30), scans, params=params))
    assert days == CAL.sessions_in_range(date(2024, 9, 9), FRI_2)


def test_v34_maximum_age_without_detection() -> None:
    # Detected once, then kept at percentiles 80-89 every week end: out after 20 sessions
    # without detection.
    scans = weekly({FRI_1: True}, dict.fromkeys(FRIDAYS, True))
    days = member_days(run(date(2024, 9, 3), date(2024, 10, 31), scans))
    assert days == CAL.sessions_in_range(date(2024, 9, 9), date(2024, 10, 4))
    assert len(days) == 20


def test_v34_new_detection_resets_the_count() -> None:
    # Detected on 6 September, then again at 91 in the third week (20 September).
    scans = weekly({FRI_1: True, FRI_3: True}, dict.fromkeys(FRIDAYS, True))
    days = member_days(run(date(2024, 9, 3), date(2024, 10, 31), scans))
    assert days == CAL.sessions_in_range(date(2024, 9, 9), date(2024, 10, 18))


def test_v34_cohort_is_independent_of_the_evening_filters() -> None:
    # The registry has no filter input: a member breaking its MA50 on Wednesday stays a
    # candidate until the week end check; ACTIONNABLE is decided by the filters elsewhere.
    scans = weekly({FRI_1: True}, {FRI_2: False})
    days = member_days(run(date(2024, 9, 3), date(2024, 9, 20), scans))
    assert date(2024, 9, 12) in days and date(2024, 9, 13) in days
    assert date(2024, 9, 16) not in days


def _power_on(detections: set[date]) -> ScanFn:
    def scans(day: date) -> CloseScans:
        hit = frozenset({X}) if day in detections else frozenset()
        return CloseScans(week_end=CAL.is_week_end(day), power=hit)

    return scans


def test_v29_power_and_gap_validity() -> None:
    monday, tuesday = date(2024, 9, 9), date(2024, 9, 10)
    result = run(date(2024, 9, 3), date(2024, 9, 30), _power_on({monday}))
    # Candidate from Tuesday to the next Monday, out on the next Tuesday.
    assert member_days(result) == CAL.sessions_in_range(tuesday, date(2024, 9, 16))
    assert result[tuesday][X] == frozenset({POWER})

    gap_result = run(
        date(2024, 9, 3),
        date(2024, 9, 30),
        lambda day: CloseScans(week_end=CAL.is_week_end(day)),
        gaps=lambda day: frozenset({X}) if day == tuesday else frozenset(),
    )
    assert member_days(gap_result) == [tuesday]
    assert gap_result[tuesday][X] == frozenset({GAP})


def test_gap_candidate_inside_the_cohort_keeps_both_labels() -> None:
    result = run(
        date(2024, 9, 3),
        date(2024, 9, 13),
        weekly({FRI_1: True}, {}),
        gaps=lambda day: frozenset({X}) if day == date(2024, 9, 11) else frozenset(),
    )
    assert result[date(2024, 9, 11)][X] == W04 | {GAP}
    assert result[date(2024, 9, 12)][X] == W04


def test_power_redetection_extends_the_validity() -> None:
    days = member_days(
        run(date(2024, 9, 3), date(2024, 9, 30), _power_on({date(2024, 9, 9), date(2024, 9, 12)}))
    )
    assert days == CAL.sessions_in_range(date(2024, 9, 10), date(2024, 9, 19))


def test_short_week_cohort_is_computed_on_thursday() -> None:
    # Good Friday 2024-03-29 is closed: the Weekly scans run after Thursday 28 March and the
    # cohort is candidate from Monday 1 April.
    thursday = date(2024, 3, 28)
    scans = weekly({thursday: True}, {})
    days = member_days(run(date(2024, 3, 25), date(2024, 4, 12), scans))
    assert days == CAL.sessions_in_range(date(2024, 4, 1), date(2024, 4, 5))


def test_short_week_counts_sessions_not_days() -> None:
    # Detected Friday 22 March; the next week has 4 sessions (Good Friday). Kept every week,
    # the member leaves after 20 sessions, i.e. after the week end that reaches 20.
    fridays = [date(2024, 3, 28)] + [date(2024, 4, d) for d in (5, 12, 19, 26)]
    scans = weekly({date(2024, 3, 22): True}, dict.fromkeys(fridays, True))
    days = member_days(run(date(2024, 3, 18), date(2024, 5, 10), scans))
    assert days[0] == date(2024, 3, 25)
    # 4 + 5 + 5 + 5 = 19 sessions at 19 April: kept; 24 at 26 April: out.
    assert days[-1] == date(2024, 4, 26)
    assert len(days) == 24


def test_parameters_are_checked() -> None:
    with pytest.raises(ValueError):
        RetentionParams(power_valid_sessions=0)
    with pytest.raises(ValueError):
        RetentionParams(gap_valid_sessions=2)
