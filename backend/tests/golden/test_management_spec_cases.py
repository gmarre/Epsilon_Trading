"""SPEC v1.1 cases of trade management (P1-10): V03, V06, V09, V15, with TG-001 and TG-005,
on the reference Noam YAML (management rules, tranches) and HR-05 of config/hard_rules.yaml.

E = 100 and initial stop 97 unless stated (no slippage): tranche stops 99, 98, 97; 1R = 103,
2R = 106, 3R = 109.
"""

from __future__ import annotations

from datetime import timedelta

from fixtures.paths_kit import bars, calendar, day, flat, noam_plan, run, sells, session, signal
from noam.engine.paths import (
    EARNINGS_EXIT,
    EARNINGS_HOLD,
    FREE,
    REVIEW_PARTIAL,
    STOP_INITIAL,
    STOP_MOVE,
    TARGET_R,
)
from noam.strategy.blocks import management as mg


def test_tg001_one_r_of_e_100_and_stop_97_is_103() -> None:
    assert mg.r_level(100.0, 3.0, 1.0) == 103.0
    assert mg.tranche_stops(100.0, 97.0, noam_plan().fractions) == [99.0, 98.0, 97.0]


def test_v03_two_stops_at_be_at_103_keep_the_slot_all_at_106_free_it() -> None:
    j1 = bars(
        1,
        [
            (5, 100.0, 100.5, 99.5, 100.2),
            (6, 100.2, 103.0, 100.1, 102.5),  # 1R touched: tranches 1 and 2 at BE
            (7, 102.5, 105.0, 102.0, 104.0),
            (8, 104.0, 106.0, 103.5, 105.0),  # 2R touched: every stop at BE
            (9, 105.0, 105.5, 104.5, 105.2),
        ],
    )
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=105.2, last=True), j1)])
    moves = [(e.ts, e.tranche, e.stop) for e in path.events if e.kind == STOP_MOVE]
    open_ = calendar().session_open(session(1))
    at = [open_ + timedelta(minutes=m) for m in (7, 9)]  # end of the bars 6 and 8
    assert moves == [(at[0], 1, 100.0), (at[0], 2, 100.0), (at[1], 3, 100.0)]
    free = [e.ts for e in path.events if e.kind == FREE]
    assert free == [at[1]]  # the stop final under E kept the trade risky until 2R
    assert path.free_ts == at[1]


def test_v06_earnings_gain_of_3_adr_holds_and_just_under_sells_before_the_announcement() -> None:
    plan = noam_plan()
    sig = signal(stop=80.0)  # R = 20: no rule in R before the review

    def path(close_1544: float):
        rows = [
            (5, 100.0, 100.0, 100.0, 100.0),
            (374, close_1544, close_1544, close_1544, close_1544),
            (375, 111.9, 112.0, 111.8, 111.9),
            (376, 111.9, 111.9, 111.9, 111.9),
        ]
        d = day(1, close=111.9, previous={"ADR20": 4.0}, earnings_review=True, last=True)
        return run(plan, sig, "tranches", [(d, bars(1, rows))])

    held = path(112.0)  # 12 % >= 3 x 4 %
    assert [e.kind for e in held.events if e.kind.startswith("earnings")] == [EARNINGS_HOLD]
    assert held.exit_type == "period_end"
    sold = path(111.99)  # 11.99 %
    assert sells(sold) == [(EARNINGS_EXIT, 0, 100.0, 111.9)]  # market, Open of 15:45
    review = calendar().session_open(session(1)) + timedelta(minutes=375)
    assert sold.exit_ts == review and sold.exit_type == EARNINGS_EXIT


def test_v09_a_stop_gapped_through_fills_at_the_open() -> None:
    j1 = bars(1, flat(range(5, 10), 100.0))
    j2 = bars(2, [(0, 94.0, 95.0, 93.5, 94.5), (1, 94.5, 95.0, 94.0, 94.8)])
    path = run(
        noam_plan(),
        signal(),
        "tranches",
        [(day(1, close=100.0), j1), (day(2, close=94.8, last=True), j2)],
    )
    assert sells(path) == [(STOP_INITIAL, k, 100.0, 94.0) for k in (1, 2, 3)]
    assert path.exit_type == STOP_INITIAL


def test_v09_a_bar_touching_a_stop_and_the_target_takes_the_adverse_case() -> None:
    rows = [
        (5, 100.0, 100.5, 99.5, 100.2),
        (6, 100.2, 109.5, 98.5, 100.0),  # tranche 1 stopped; 3R exceeded in the same bar
        (7, 100.0, 100.2, 99.9, 100.1),
    ]
    path = run(noam_plan(), signal(), "tranches", [(day(1, close=100.1, last=True), bars(1, rows))])
    sales = sells(path)
    assert sales[0] == (STOP_INITIAL, 1, 100.0, 99.0)
    assert TARGET_R not in [k for k, *_ in sales]


def test_v15_j4_review_then_3r_target_100_70_49_once_and_stops_never_lowered() -> None:
    days = [
        (day(n, close=101.0), bars(n, flat(range(0 if n > 1 else 5, 10), 101.0))) for n in (1, 2, 3)
    ]
    j4 = bars(
        4,
        [
            *flat(range(0, 5), 101.0),
            (5, 101.2, 101.5, 101.0, 101.3),  # review: 0.33R < 3R, never stopped
            (6, 101.3, 109.01, 101.2, 108.0),  # 3R exceeded by one tick
            (7, 108.0, 110.0, 107.0, 109.5),
            (8, 109.5, 112.0, 108.5, 111.0),  # above 3R again: not repeated
        ],
    )
    days.append((day(4, close=111.0, last=True), j4))
    path = run(noam_plan(), signal(), "tranches", days)
    partials = [(k, pct, price) for k, _, pct, price in sells(path) if k != "period_end"]
    assert partials == [(REVIEW_PARTIAL, 30.0, 101.2), (TARGET_R, 30.0, 109.0)]
    remaining = 1.0
    for _, pct, _ in partials:
        assert pct is not None
        remaining *= 1 - pct / 100
    assert round(remaining, 6) == 0.49  # 100 -> 70 -> 49 shares
    last: dict[int, float] = {}
    for e in path.events:
        if e.kind == STOP_MOVE:
            assert e.stop is not None and e.stop > last.get(e.tranche, 0.0)
            last[e.tranche] = e.stop
    assert last == {1: 100.0, 2: 100.0, 3: 100.0}


def test_tg005_extension_level_8_of_avgc50_100_and_atr14_2() -> None:
    price = mg.extension_price(8.0, 100.0, 2.0)
    # the root 114.031 of the SPEC example, rounded up to the tick
    assert price == 114.04
    assert mg.extension(114.04, 100.0, 2.0) >= 8.0 > mg.extension(114.03, 100.0, 2.0)


def test_tg005_extension_sells_30_pct_from_j4_on_first_cross() -> None:
    plan = noam_plan()
    sig = signal(stop=80.0)  # R = 20: 3R at 160
    prev = {"AVGC50": 100.0, "ATR14": 2.0}
    days = [
        (day(n, close=110.0, previous=prev), bars(n, flat(range(0 if n > 1 else 5, 8), 110.0)))
        for n in (1, 2, 3)
    ]
    j1_high = bars(1, [(5, 110.0, 110.0, 110.0, 110.0), (6, 110.0, 115.0, 110.0, 110.0)])
    days[0] = (days[0][0], j1_high)  # crossed on J1: TG-005 starts at J4
    j4 = bars(
        4,
        [
            *flat(range(0, 6), 110.0),
            (6, 110.0, 114.05, 110.0, 114.0),
            (7, 114.0, 116.0, 113.0, 115.0),
        ],
    )
    days.append((day(4, close=115.0, previous=prev, last=True), j4))
    path = run(plan, sig, "tranches", days)
    ext = [(k, pct, price) for k, _, pct, price in sells(path) if k == "extension"]
    # level 8 at 114.04 exceeded by one tick, then level 9 (115.58) in the next bar
    assert ext == [("extension", 30.0, 114.04), ("extension", 30.0, 115.58)]
    assert all(e.session >= session(4) for e in path.events if e.kind == "extension")
