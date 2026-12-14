"""Path engine (engine.paths): D71, D73 and the conventions of the P1-10 plan."""

from __future__ import annotations

import dataclasses
from datetime import timedelta

import pytest

from fixtures.paths_kit import (
    bars,
    calendar,
    day,
    flat,
    noam_plan,
    run,
    sells,
    session,
    signal,
    stops_of,
    with_rules,
)
from noam.engine.paths import (
    CLOSE_EXIT,
    DATA_END,
    FREE,
    PERIOD_END,
    REVIEW_EXIT,
    REVIEW_PARTIAL,
    STOP_BE,
    STOP_INITIAL,
    STOP_TRAILING,
    TARGET_R,
    TIME_EXIT,
    Bars,
    Day,
    Path,
)
from noam.strategy import schema as s
from noam.strategy.blocks import management as mg

EXIT_RULE = "exit_5"  # exit_on_close_condition is the 6th rule of the Noam YAML


def _first_days(price: float, n: int = 3) -> list[tuple[Day, Bars | None]]:
    return [
        (day(k, close=price), bars(k, flat(range(0 if k > 1 else 5, 10), price)))
        for k in range(1, n + 1)
    ]


# --- D71 (1): limit orders posted in advance, exceeded by one tick ------------------------


@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        ((7, 108.5, 109.0, 108.0, 108.7), None),  # a touch is not enough
        ((7, 108.5, 109.01, 108.0, 108.7), 109.0),  # exceeded by one tick: at the level
        ((7, 109.01, 109.5, 109.0, 109.2), 109.01),  # opens above: at the Open
        ((7, 109.0, 109.01, 109.0, 109.0), 109.0),  # opens on the level, then one tick above
    ],
)
def test_3r_target_needs_a_high_one_tick_through(
    bar: tuple[int, float, float, float, float], expected: float | None
) -> None:
    rows = [(5, 100.0, 100.0, 100.0, 100.0), (6, 100.0, 108.0, 100.0, 108.0), bar]
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=108.5, last=True), bars(1, rows))])
    targets = [price for k, _, _, price in sells(path) if k == TARGET_R]
    assert targets == ([] if expected is None else [expected])


# --- D71 (2): trend exit from J4, at the next Open, on everything held ---------------------


def test_close_under_sma20_exits_at_the_next_open_from_j4_only() -> None:
    days = []
    for n in (1, 2, 3, 4):
        rows = flat(range(0 if n > 1 else 5, 10), 101.0)
        days.append((day(n, close=101.0, at_close={EXIT_RULE: True}), bars(n, rows)))
    days.append((day(5, open_=100.7, close=100.0, last=True), bars(5, flat(range(0, 5), 100.0))))
    path = run(noam_plan(), signal(), "tranches", days)
    # J3 under the SMA20 does nothing; J4 under it sells everything at the Open of J5
    exits = [(k, pct, price) for k, _, pct, price in sells(path) if k == CLOSE_EXIT]
    assert exits == [(CLOSE_EXIT, 100.0, 100.7)]
    assert path.exit_session == session(5) and path.exit_type == CLOSE_EXIT
    assert path.exit_ts == calendar().session_open(session(5))


# --- D71 (3): J4 review -------------------------------------------------------------------


def test_j4_never_stopped_and_losing_sells_30_pct_then_exits_at_be_above_the_price() -> None:
    days = _first_days(99.5)
    j4 = bars(4, [*flat(range(0, 5), 99.5), (5, 99.4, 99.6, 99.3, 99.5)])
    path = run(noam_plan(), signal(), "tranches", [*days, (day(4, close=99.5, last=True), j4)])
    assert sells(path) == [(REVIEW_PARTIAL, 0, 30.0, 99.4), (REVIEW_EXIT, 0, 100.0, 99.4)]
    assert path.exit_type == REVIEW_EXIT  # « J4 temps »
    assert path.exit_ts == calendar().session_open(session(4)) + timedelta(minutes=5)


def test_j4_partly_stopped_and_losing_keeps_its_stops() -> None:
    days = _first_days(99.5)
    days[1] = (day(2, close=99.2), bars(2, [(0, 99.5, 99.5, 98.9, 99.2), *flat(range(1, 5), 99.2)]))
    j4 = bars(4, [*flat(range(0, 5), 99.2), (5, 99.2, 99.3, 99.1, 99.2)])
    path = run(noam_plan(), signal(), "tranches", [*days, (day(4, close=99.2, last=True), j4)])
    assert [k for k, *_ in sells(path)] == [STOP_INITIAL, PERIOD_END]
    assert stops_of(path) == [99.0, 98.0, 97.0] and path.active == [False, False, False]


def test_j4_partly_stopped_and_at_least_at_be_raises_the_remaining_stops() -> None:
    days = _first_days(99.5)
    days[1] = (
        day(2, close=100.5),
        bars(2, [(0, 99.5, 99.5, 98.9, 99.2), *flat(range(1, 5), 100.5)]),
    )
    j4 = bars(4, [*flat(range(0, 5), 100.5), (5, 100.6, 100.7, 100.5, 100.6)])
    path = run(noam_plan(), signal(), "tranches", [*days, (day(4, close=100.6), j4)])
    assert [k for k, *_ in sells(path)] == [STOP_INITIAL]
    assert stops_of(path) == [99.0, 100.0, 100.0]
    assert path.free_ts == calendar().session_open(session(4)) + timedelta(minutes=5)


# --- D73: TG-002 at 1R once tranche 1 is stopped ------------------------------------------


def _stopped_then_1r(select: str) -> Path:
    plan = noam_plan()
    rules = list(plan.rules)
    rules[0] = rules[0].model_copy(update={"select": select})
    rows = [
        (5, 100.0, 100.0, 100.0, 100.0),
        (6, 100.0, 100.0, 98.9, 99.5),  # tranche 1 stopped at 99
        (7, 99.5, 103.0, 99.5, 102.5),  # 1R touched
        (8, 102.5, 102.6, 102.4, 102.5),
    ]
    return run(
        with_rules(plan, rules), signal(), "tranches", [(day(1, close=102.5), bars(1, rows))]
    )


def test_d73_by_design_moves_tranche_2_only_and_the_trade_stays_risky() -> None:
    path = _stopped_then_1r("by_design")
    assert stops_of(path) == [99.0, 100.0, 97.0]
    assert path.free_ts is None


def test_d73_reading_a_nearest_active_moves_tranches_2_and_3_and_frees_the_slot() -> None:
    path = _stopped_then_1r("nearest_active")
    assert stops_of(path) == [99.0, 100.0, 100.0]
    assert path.free_ts is not None


def test_single_stop_does_nothing_at_1r_and_goes_to_be_at_2r() -> None:
    rows = [
        (5, 100.0, 100.0, 100.0, 100.0),
        (6, 100.0, 103.5, 100.0, 103.0),
        (7, 103.0, 103.0, 103.0, 103.0),
        (8, 103.0, 106.0, 103.0, 105.0),
        (9, 105.0, 105.0, 105.0, 105.0),
    ]
    path = run(noam_plan(), signal(), "single", [(day(1, close=105.0), bars(1, rows))])
    moves = [(e.ts.minute, e.stop) for e in path.events if e.kind == "stop_move"]
    assert moves == [(39, 100.0)]  # end of the 09:38 bar, the 2R one
    assert stops_of(path) == [100.0]


# --- D71 (5): TG-002 limited to J1-J3, late thresholds flagged ----------------------------


def test_thresholds_first_reached_after_j3_move_nothing_and_are_flagged() -> None:
    plan = noam_plan()
    rules = [r for r in plan.rules if r.type != "review_on_day"]
    days = _first_days(101.0)
    j4 = bars(4, [*flat(range(0, 3), 101.0), (3, 101.0, 106.5, 101.0, 106.0)])
    path = run(with_rules(plan, rules), signal(), "tranches", [*days, (day(4, close=106.0), j4)])
    summary = path.summary()
    assert stops_of(path) == [99.0, 98.0, 97.0]
    assert summary["first_day_1r"] == 4 and summary["late_1r"] is True
    assert summary["late_2r"] is True


# --- stops, gaps, ends --------------------------------------------------------------------


def test_stop_raised_during_a_bar_takes_effect_from_the_next_bar() -> None:
    rows = [
        (5, 100.0, 100.0, 100.0, 100.0),
        (6, 100.0, 103.0, 99.8, 101.0),  # 1R and 99.8
        (7, 101.0, 101.0, 99.95, 100.5),
    ]
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=100.5), bars(1, rows))])
    # in bar 6 the stops were still 99 / 98 / 97; in bar 7 tranches 1 and 2 are at 100
    assert sells(path) == [(STOP_BE, 1, 100.0, 100.0), (STOP_BE, 2, 100.0, 100.0)]
    assert path.active == [False, False, True]


def test_period_end_closes_at_the_official_close_and_data_end_at_the_last_price() -> None:
    rows = flat(range(5, 8), 100.5)
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=100.6, last=True), bars(1, rows))])
    assert sells(path) == [(PERIOD_END, 0, 100.0, 100.6)]
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=100.6), bars(1, rows))])
    path.end_of_data(session(1))
    assert sells(path) == [(DATA_END, 0, 100.0, 100.5)]


def test_entry_price_adds_the_slippage_of_the_dvol20_tier() -> None:
    plan = dataclasses.replace(
        noam_plan(),
        slippage=s.SlippageTiers(
            model="liquidity_tiers", tiers_bps=[(1e8, 5), (2e7, 10), (0, 20)], min_usd=0.01
        ),
    )
    path = Path(plan, signal(fill=50.0, stop=48.0, dollar_volume=50e6), "tranches")
    assert path.bps == 10 and path.entry == 50.05 and path.r_price == pytest.approx(2.05)
    cheap = Path(plan, signal(fill=5.0, stop=4.5, dollar_volume=None), "single")
    assert cheap.bps == 20 and cheap.entry == 5.01  # 1 cent minimum


def test_fill_through_the_stop_exits_at_once() -> None:
    path = Path(noam_plan(), signal(fill=96.0, stop=97.0), "tranches")
    path.start(calendar().session_open(session(1)))
    assert path.closed and path.exit_type == STOP_INITIAL and path.summary()["r_price"] is None


def test_a_split_keeps_the_prices_at_the_scale_of_j1() -> None:
    # 2-for-1 split before J2: F(J1) = 0.5, F(J2) = 1, raw prices halve
    j1 = bars(1, flat(range(5, 8), 100.0))
    j2 = bars(2, [(0, 49.0, 49.0, 48.6, 48.7)])  # opens at 98, low 97.2 at the scale of J1
    path = run(
        noam_plan(),
        signal(factor=0.5),
        "tranches",
        [(day(1, factor=0.5, close=50.0), j1), (day(2, factor=1.0, close=24.3), j2)],
    )
    stop = [e for e in path.events if e.kind == STOP_INITIAL]
    assert [(e.tranche, e.price, e.scale) for e in stop] == [(1, 98.0, 2.0), (2, 98.0, 2.0)]


def test_a_stop_on_a_corrected_bar_flags_the_trade() -> None:
    j1 = bars(1, [(5, 100.0, 100.0, 100.0, 100.0), (6, 100.0, 100.0, 98.5, 99.5)], flagged=[6])
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=99.5), j1)])
    assert path.summary()["flagged"] is True


def test_a_short_runs_on_negated_prices() -> None:
    plan = dataclasses.replace(noam_plan(), direction="short", rules=())
    j1 = bars(1, [(5, 100.0, 100.0, 100.0, 100.0), (6, 100.0, 103.5, 99.0, 103.0)])
    path = run(plan, signal(fill=100.0, stop=103.0), "single", [(day(1, close=103.0), j1)])
    assert sells(path) == [(STOP_INITIAL, 1, 100.0, 103.0)]
    assert path.summary()["entry_price"] == 100.0 and path.summary()["mae_r"] == -1.0


def test_trailing_and_time_exit() -> None:
    plan = with_rules(
        noam_plan(),
        [
            s.TrailingAtr(
                type="trailing_atr", atr="ATR14", multiple=1.0, reference="highest_high_since_entry"
            ),
            s.TimeExit(type="time_exit", sessions=2, execute="next_open"),
        ],
    )
    prev = {"ATR14": 2.0}
    j1 = bars(
        1,
        [
            (5, 100.0, 100.0, 100.0, 100.0),
            (6, 100.0, 104.0, 100.0, 103.5),
            (7, 103.5, 103.6, 101.9, 102.5),
        ],
    )
    path = run(plan, signal(), "single", [(day(1, close=102.5, previous=prev), j1)])
    assert sells(path) == [(STOP_TRAILING, 1, 100.0, 102.0)]  # 104 - 2, from bar 7
    j1 = bars(1, flat(range(5, 8), 100.5))
    days = [
        (day(1, close=100.5, previous=prev), j1),
        (day(2, close=100.5, previous=prev), bars(2, flat(range(0, 3), 100.5))),
        (day(3, open_=100.8, previous=prev), bars(3, flat(range(0, 3), 100.8))),
    ]
    path = run(plan, signal(), "single", days)
    assert [k for k, *_ in sells(path)][-1] == TIME_EXIT and path.exit_session == session(3)


def test_free_event_once_and_review_condition_evaluator() -> None:
    assert mg.condition("NOT STOPPED AND GAIN_R < 3", {"GAIN_R": 2.9, "STOPPED": False})
    assert not mg.condition("STOPPED AND GAIN_R >= 0", {"GAIN_R": 0.0, "STOPPED": False})
    with pytest.raises(mg.ConditionError):
        mg.check_condition("RSI14 > 3")
    with pytest.raises(mg.ConditionError):
        mg.check_condition("GAIN_R + 1")
    path = _stopped_then_1r("nearest_active")
    assert [e.kind for e in path.events].count(FREE) == 1


def test_tranches_read_four_decimals_as_thirds() -> None:
    t = s.Tranches(stops=[0.3333, 0.6667, 1.0], min_qty_for_tranches=3)
    assert t.stops == [1 / 3, 2 / 3, 1.0]
    assert mg.tranche_stops(50.0, 47.0, t.stops) == [49.0, 48.0, 47.0]
    with pytest.raises(ValueError, match="une action par tranche"):
        s.Tranches(stops=[0.3333, 0.6667, 1.0], min_qty_for_tranches=2)


# --- causality and replay -----------------------------------------------------------------


def _week(last: int) -> list[tuple[Day, Bars | None]]:
    """J1 to J`last` of a trade that rises, reviews at J4 and drifts; J`last` ends the run."""
    prices = {1: 101.0, 2: 103.5, 3: 104.0, 4: 102.0, 5: 107.0, 6: 110.5, 7: 98.0}
    out: list[tuple[Day, Bars | None]] = []
    for n in range(1, last + 1):
        p = prices[n]
        rows = [(m, p, p + 0.4, p - 0.4, p) for m in range(0 if n > 1 else 5, 12)]
        prev = {"AVGC50": 95.0, "ATR14": 2.0, "ADR20": 3.0}
        out.append(
            (
                day(n, close=p, previous=prev, at_close={EXIT_RULE: n == 6}, last=n == last),
                bars(n, rows),
            )
        )
    return out


def test_truncating_after_t_changes_no_event_up_to_t() -> None:
    full = run(noam_plan(), signal(), "tranches", _week(7))
    for t in range(1, 7):
        cut = run(noam_plan(), signal(), "tranches", _week(t))
        before = [e for e in cut.events if e.kind != PERIOD_END]
        assert before == [e for e in full.events if e.session <= session(t)][: len(before)]
        assert all(e.session <= session(t) for e in cut.events)


def test_two_runs_give_the_same_events() -> None:
    a = run(noam_plan(), signal(), "tranches", _week(7))
    b = run(noam_plan(), signal(), "tranches", _week(7))
    assert a.events == b.events and a.summary() == b.summary()


def test_the_book_closes_at_the_last_session_when_the_end_is_not_one() -> None:
    import polars as pl

    from noam.engine.path_book import PathBook

    plan = noam_plan()
    j1, last = session(1), session(5)  # 2024-03-08, a Friday; the run ends on the Sunday
    rows = [
        {
            "session": session(n),
            "instrument_id": "X",
            "ticker": "X",
            "open": 100.5,
            "close": 100.5,
            "adj_factor": 1.0,
        }
        for n in range(1, 6)
    ]
    context = pl.DataFrame(rows)
    reviews = pl.DataFrame(schema={"instrument_id": pl.String, "review_session": pl.Date})
    book = PathBook(plan, calendar(), context, reviews, last + timedelta(days=2))
    sig = pl.DataFrame(
        {
            "instrument_id": ["X"],
            "ticker": ["X"],
            "minute": [4],
            "outcome": ["filled"],
            "fill_price": [100.0],
            "stop": [97.0],
            "session": [j1],
        }
    )
    assert book.open_paths(j1, sig) == 2
    for n in range(1, 6):
        state = pl.DataFrame(
            {
                "ticker": ["X"] * 3,
                "minute": [5, 6, 7],
                "ts": [
                    calendar().session_open(session(n)) + timedelta(minutes=m) for m in (5, 6, 7)
                ],
                "open": [100.5] * 3,
                "high": [100.6] * 3,
                "low": [100.4] * 3,
                "close": [100.5] * 3,
                "flagged": [False] * 3,
            }
        )
        book.advance(session(n), state)
    paths, events = book.results()
    assert paths.get_column("exit_type").to_list() == [PERIOD_END, PERIOD_END]
    assert paths.get_column("exit_session").to_list() == [last, last]
    assert events.height > 0
