"""Management of the version faithful to the plan of Noam: stops at the low of J4 (D79) and
software stop under the opening range after a close below the SMA10 (D80).

Every path also runs bar by bar (`paths_kit.run`): both modes give the same events.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest
from pydantic import ValidationError

from fixtures.paths_kit import (
    Row,
    bars,
    day,
    flat,
    noam_plan,
    plan_version,
    run,
    sells,
    signal,
    stops_of,
)
from noam.engine.paths import FREE, SOFT_STOP, Bars, Day, Path
from noam.strategy import schema as s

RULE = next(i for i, r in enumerate(plan_version().rules) if r.type == "opening_range_stop")
UNDER = {f"exit_{RULE}": True}
ABOVE = {f"exit_{RULE}": False}
TO_2R: list[Row] = [(5, 100, 100, 100, 100), (6, 100, 106, 100, 106), *flat(range(7, 10), 105)]


def opening(low: float, price: float) -> list[Row]:
    """09:30 to 09:34 at `price`, with one low."""
    return [
        (0, price, price, price, price),
        (2, price, price, low, price),
        *flat(range(3, 5), price),
    ]


def free_trade(days: Sequence[tuple[Day, Bars | None]], close: float = 105) -> Path:
    """J1 reaches 2R (every stop at BE) and closes under the SMA10."""
    first = (day(1, close=close, at_close=UNDER), bars(1, TO_2R))
    return run(plan_version(), signal(), "tranches", [first, *days])


# --- D80: software stop after a close under the SMA10 -------------------------------------


def test_nothing_is_sold_at_the_close_nor_at_the_next_open() -> None:
    path = free_trade(
        [(day(2, open_=104, close=104, at_close=ABOVE), bars(2, opening(103.5, 104)))]
    )
    assert sells(path) == []
    assert not path.closed


def test_touched_after_the_opening_range_sells_everything() -> None:
    rows = [*opening(103.5, 104), (5, 104, 104, 103.8, 104), (6, 104, 104, 103.4, 103.6)]
    path = free_trade([(day(2, open_=104, close=103, at_close=UNDER), bars(2, rows))])
    assert sells(path) == [("stop_opening_range", 0, 100.0, 103.49)]
    last = path.events[-1]
    assert (last.order, last.stop) == ("software", 103.49)
    assert path.summary()["follow_days"] == 1 and path.summary()["soft_stops"] == 1


def test_the_stop_is_not_active_during_the_opening_range() -> None:
    # the low of 09:32 is the low of the range: it cannot hit the stop it defines
    path = free_trade(
        [
            (
                day(2, close=104, at_close=ABOVE),
                bars(2, [*opening(101, 104), (5, 104, 104, 104, 104)]),
            )
        ]
    )
    assert sells(path) == []


def test_a_bar_that_opens_through_the_stop_sells_at_its_open() -> None:
    rows = [*opening(103.5, 104), (5, 103.2, 103.3, 103.1, 103.2)]
    path = free_trade([(day(2, close=103, at_close=UNDER), bars(2, rows))])
    assert sells(path) == [("stop_opening_range", 0, 100.0, 103.2)]


def test_untouched_the_stop_is_back_to_be_at_the_close() -> None:
    quiet = [*opening(103.5, 104), (5, 104, 104, 104, 104)]
    # J2 stays under the SMA10: J3 has its own opening range; J3 closes above: J4 has none
    down = [*opening(102.5, 103), (5, 103, 103, 102.6, 103)]
    free = [*opening(101, 103), (5, 103, 103, 100.5, 103)]  # above BE, under every past low
    path = free_trade(
        [
            (day(2, close=104, at_close=UNDER), bars(2, quiet)),
            (day(3, close=103, at_close=ABOVE), bars(3, down)),
            (day(4, close=103, at_close=ABOVE), bars(4, free)),
        ]
    )
    softs = [(e.day, e.stop) for e in path.events if e.kind == SOFT_STOP]
    assert softs == [(2, 103.49), (3, 102.49)]
    assert stops_of(path) == [100.0, 100.0, 100.0]  # the stops at the broker never moved
    assert [x for x in sells(path) if x[0].startswith("stop")] == []
    assert path.follow_days == 2


def test_the_stop_is_never_under_be() -> None:
    rows: list[Row] = [(1, 100.4, 100.5, 100.005, 100.4), (5, 100.4, 100.4, 100.2, 100.3)]
    rows += [(6, 100.2, 100.2, 99.9, 100.0)]
    path = free_trade([(day(2, close=100, at_close=UNDER), bars(2, rows))])
    # low of the range - 1 tick = 99.995, under BE: the stops at BE are the effective stop
    assert path.follow_days == 1 and path.soft_stops == 0
    assert sells(path) == [("stop_be", k, 100.0, 100.0) for k in (1, 2, 3)]


def test_a_trade_that_is_not_free_is_not_followed() -> None:
    to_1r: list[Row] = [(5, 100, 100, 100, 100), (6, 100, 103, 100, 103), (7, 103, 103, 102, 102)]
    rows = [*opening(101.5, 102), (5, 102, 102, 101, 101)]
    path = run(
        plan_version(),
        signal(),
        "tranches",
        [
            (day(1, close=102, at_close=UNDER), bars(1, to_1r)),
            (day(2, close=101, at_close=UNDER), bars(2, rows)),
        ],
    )
    assert path.follow_days == 0 and sells(path) == []


def test_no_bar_in_the_opening_range_gives_no_software_stop() -> None:
    rows: list[Row] = [(9, 104, 104, 103, 103), (10, 103, 103, 101, 102)]
    path = free_trade([(day(2, close=102, at_close=ABOVE), bars(2, rows))])
    assert path.follow_days == 1 and path.soft_stops == 0 and sells(path) == []


def test_unknown_close_condition_does_not_arm_the_stop() -> None:
    path = run(
        plan_version(),
        signal(),
        "tranches",
        [
            (day(1, close=105, at_close={f"exit_{RULE}": None}), bars(1, TO_2R)),
            (day(2, close=103), bars(2, [*opening(103.5, 104), (5, 104, 104, 103, 103)])),
        ],
    )
    assert path.follow_days == 0 and sells(path) == []


def test_a_split_keeps_one_tick_of_the_session() -> None:
    # 2 for 1 before J2: prices halved, F doubled; low of the range 51.75 -> stop 51.74
    halved: list[Row] = [(0, 52, 52, 51.75, 52), (5, 52, 52, 51.8, 52), (6, 52, 52, 51.7, 51.8)]
    path = free_trade([(day(2, factor=2.0, close=103, at_close=UNDER), bars(2, halved))])
    assert sells(path) == [("stop_opening_range", 0, 100.0, 103.48)]


def test_the_close_that_arms_the_stop_is_the_close_of_the_day_before() -> None:
    """No look-ahead: the condition of J2 changes nothing on J2."""
    rows = [*opening(103.5, 104), (5, 104, 104, 103.4, 103.6)]
    for at_close in (UNDER, ABOVE):
        path = free_trade([(day(2, close=103, at_close=at_close), bars(2, rows))])
        assert sells(path) == [("stop_opening_range", 0, 100.0, 103.49)]


# --- D79: losing and partly stopped at J4, stops at the low of the day --------------------


def partly_stopped(j4: list[Row]) -> Path:
    """J1 hits the first tranche stop (99); J4 is reviewed at 09:35."""
    j1: list[Row] = [(5, 100, 100, 100, 100), (6, 100, 100, 98.9, 99.2)]
    quiet = flat(range(0, 8), 99.0)
    return run(
        plan_version(),
        signal(),
        "tranches",
        [
            (day(1, close=99.2), bars(1, j1)),
            (day(2, close=99), bars(2, quiet)),
            (day(3, close=99), bars(3, quiet)),
            (day(4, close=99), bars(4, j4)),
        ],
    )


def test_losing_trade_raises_its_stops_to_the_low_of_j4() -> None:
    path = partly_stopped([*opening(98.6, 99), (5, 99, 99, 98.8, 98.9)])
    assert stops_of(path)[1:] == [98.59, 98.59]  # from 98 and 97
    assert FREE not in [e.kind for e in path.events]
    moves = [e for e in path.events if e.kind == "stop_move" and e.day == 4]
    assert [(e.tranche, e.detail) for e in moves] == [(2, "stop_day_low"), (3, "stop_day_low")]


def test_the_raised_stops_are_hit_with_their_own_label() -> None:
    path = partly_stopped(
        [*opening(98.6, 99), (5, 99, 99, 98.8, 98.9), (6, 98.9, 98.9, 98.5, 98.5)]
    )
    assert sells(path)[1:] == [("stop_day_low", 2, 100.0, 98.59), ("stop_day_low", 3, 100.0, 98.59)]


def test_the_low_of_the_review_bar_is_not_known() -> None:
    path = partly_stopped([*opening(98.6, 99), (5, 99, 99, 98.7, 98.9), (6, 98.9, 99, 98.65, 99)])
    assert stops_of(path)[1:] == [98.59, 98.59]


def test_stops_are_never_lowered() -> None:
    # low of J4 97.9: tranche 2 (98) was hit on the way; the final stop rises to 97.89
    path = partly_stopped([*opening(97.9, 99), (5, 99, 99, 98.8, 98.9)])
    assert sells(path)[1] == ("stop_initial", 2, 100.0, 98.0)
    assert stops_of(path)[2] == 97.89


def test_price_already_under_the_low_sells_at_once() -> None:
    path = partly_stopped([*opening(98.6, 99), (5, 98.5, 98.6, 98.4, 98.5)])
    assert sells(path)[1:] == [("review_exit", 0, 100.0, 98.5)]


# --- D81: 2R moves every stop to BE after J3 too -------------------------------------------


def test_2r_after_j3_frees_a_trade_that_was_stopped() -> None:
    # losing at J4, then 2R on J5: BE, then the close of J5 under the SMA10 arms J6
    j1: list[Row] = [(5, 100, 100, 100, 100), (6, 100, 100, 98.9, 99.2)]
    j5: list[Row] = [(0, 104, 104, 104, 104), (30, 104, 106, 104, 105)]
    days = [
        (day(1, close=99.2), bars(1, j1)),
        *[(day(n, close=99), bars(n, flat(range(0, 8), 99.0))) for n in (2, 3, 4)],
        (day(5, close=105, at_close=UNDER), bars(5, j5)),
        (day(6, close=103), bars(6, [*opening(103.5, 104), (5, 104, 104, 103, 103)])),
    ]
    path = run(plan_version(), signal(), "tranches", days)
    assert [(e.day, e.stop) for e in path.events if e.detail == "stop_be"] == [(5, 100)] * 2
    assert sells(path)[-1] == ("stop_opening_range", 0, 100.0, 103.49)


# --- schema -------------------------------------------------------------------------------


def test_the_old_version_keeps_its_rules() -> None:
    assert "opening_range_stop" not in [r.type for r in noam_plan().rules]
    assert "exit_on_close_condition" not in [r.type for r in plan_version().rules]


def test_a_review_action_moves_the_stops_to_one_level() -> None:
    with pytest.raises(ValidationError, match="pas les deux"):
        s.ReviewAction(when="STOPPED", stops_to_be=True, stops_to_day_low=True)
