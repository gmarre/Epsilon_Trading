"""SPEC cases of pass C (P1-11): V02, V10, V11, V12, V13, V16, V17, V18, V20."""

from __future__ import annotations

from datetime import date

import pytest

from fixtures import portfolio_kit as kit
from noam.strategy.blocks import regime as rb
from noam.strategy.blocks import sizing as sz
from noam.strategy.blocks.progressive import Exceptional, ExceptionalRule, Ladder

THIRDS = (1 / 3, 2 / 3, 1.0)
NO_COSTS = sz.Costs(commission_usd=0.0, bps=0.0, min_usd=0.0, max_cost_to_risk=1.0)
WIDE = sz.Limits(
    budget=1e9, cash=1e12, symbol_value=1e12, gross_room=1e12, risk_room=1e12, max_shares=None
)


def limits(**kw: float) -> sz.Limits:
    values = {
        "budget": WIDE.budget,
        "cash": WIDE.cash,
        "symbol_value": WIDE.symbol_value,
        "gross_room": WIDE.gross_room,
        "risk_room": WIDE.risk_room,
    }
    values.update(kw)
    return sz.Limits(max_shares=None, **values)


def test_V02_tranches() -> None:
    # without costs nor caps: E = 100, stop 97, budget 100 -> Q = 49 = 16, 16, 17, risk 99
    plan = sz.size(100.0, 97.0, THIRDS, 3, NO_COSTS, limits(budget=100.0))
    assert (plan.qty, plan.layout, plan.quantities) == (49, "tranches", (16, 16, 17))
    assert plan.risk == pytest.approx(99.0)
    assert plan.stops == (99.0, 98.0, 97.0)
    # Q = 2: a single stop
    two = sz.plan_for(2, 100.0, 97.0, THIRDS, 3, NO_COSTS)
    assert (two.layout, two.quantities, two.stops) == ("single", (2,), (97.0,))


def test_V10_one_slot_two_signals_one_buy_after_ranking() -> None:
    # one risky trade is open, HR-01 allows two: one slot for two signals of the same step
    first = kit.candidate("A", minute=4, order=0)
    better = kit.candidate("B", minute=10, order=1)  # ranked first at the step
    worse = kit.candidate("C", minute=10, order=2)
    result = kit.run([first, better, worse])
    taken = {d["instrument_id"]: d["motive"] for d in result.decisions}
    assert taken == {"A": None, "B": None, "C": "HR-01"}


def test_V11_a_duplicate_fill_counts_once_and_sales_never_exceed_the_buy() -> None:
    c = kit.candidate("A")
    path_id = c.paths["tranches"].path_id
    stop = kit.event(path_id, 1, "stop_initial", tranche=3, pct=100.0, price=97.0, minute=30)
    events = {
        path_id: [
            kit.event(path_id, 0, "stop_initial", tranche=1, pct=100.0, price=99.0, minute=20),
            stop,
            stop,  # the same fill twice
            kit.event(path_id, 2, "stop_initial", tranche=2, pct=100.0, price=98.0, minute=40),
            kit.event(path_id, 3, "period_end", pct=100.0, price=98.0, minute=60),
        ]
    }
    result = kit.run([c, c], events=events)
    assert [d["motive"] for d in result.decisions] == [None, "already_held"]
    trade = result.trades[0]
    sold = sum(f["qty"] for f in result.fills if f["kind"] != "entry")
    assert sold == trade["qty"]
    assert trade["orders"] == 4  # entry + three stops, the duplicate does nothing


def test_V12_split_two_for_one() -> None:
    c = kit.candidate("A")
    path_id = c.paths["tranches"].path_id
    events = {
        path_id: [
            kit.event(path_id, 0, "period_end", pct=100.0, price=101.0, minute=60, day=2, scale=2.0)
        ]
    }
    result = kit.run([c], events=events)
    trade = result.trades[0]
    exit_fill = result.fills[-1]
    # quantities x 2, prices / 2 at the scale of the session; the prices of J1 stay
    assert exit_fill["shares"] == 2 * trade["qty"]
    assert exit_fill["price"] == 101.0
    assert exit_fill["exec_price"] / 2 == pytest.approx(round(101.0 / 2 - 0.01, 2))


def test_V13_situational_awareness() -> None:
    params = rb.sa_params({})
    # VIX 19.58 (favourable), two proxies favourable, SPY extension 6.75 (unfavourable),
    # note 1.25 (unfavourable): two conditions, SA = 0.25
    assert rb.sa_value(1, 2, 1.25, params) == (0.25, 2)
    assert rb.sa_value(0, 3, 3.0, params) == (1.5, 0)
    assert rb.sa_value(0, 2, 3.0, params) == (1.0, 0)
    assert rb.sa_value(0, 3, 1.4, params) == (0.5, 1)
    assert rb.sa_value(0, 3, None, params) is None


def ladder() -> Ladder:
    return Ladder(
        rates_pct={"START": 1, "DD1": 0.5, "DD2": 0.25, "DD3": 0.125, "DD4": 0.0625},
        down_debt_R=4,
        down_losses=2,
        up_recovery_R=6,
        up_wins=3,
    )


def test_V16_series() -> None:
    lad = ladder()
    ex = Exceptional(ExceptionalRule(enabled=True))
    day = date(2024, 3, 4)
    for r in (3.0, 2.0, -0.2):
        ex.close_trade(r, day, lad.level, day)
        lad.close_trade(r)
    assert ex.streak == 0
    assert lad.loss_debt == pytest.approx(0.2)
    assert lad.name == "START"
    # two losses: DD1
    lad = ladder()
    lad.close_trade(-1.0)
    assert lad.close_trade(-0.5) == "START→DD1"
    assert lad.rate_pct() == 0.5
    # DD1 then three gains totalling +6R: START
    lad.close_trade(2.0)
    lad.close_trade(2.0)
    assert lad.close_trade(2.0) == "DD1→START"


def test_V17_exceptional_permission() -> None:
    day = date(2024, 3, 4)
    sessions = [date(2024, 3, d) for d in (4, 5, 6, 7, 8, 11, 12)]
    off = Exceptional(ExceptionalRule(enabled=False))
    for d in sessions:
        assert not off.close_trade(3.0, d, 0, day)
    assert off.created == 0
    six = Exceptional(ExceptionalRule(enabled=True))
    assert not any(six.close_trade(22 / 6, d, 0, day) for d in sessions[:6])
    seven = Exceptional(ExceptionalRule(enabled=True))
    five_sessions = [*sessions[:5], sessions[4], sessions[4]]
    created = [seven.close_trade(3.0, d, 0, day) for d in five_sessions]
    assert created == [False] * 6 + [True]


def test_V18_capped_risk() -> None:
    # equity 10 000, E = 50, D = 2.40, Q = 40: tranches 13, 13, 14, risk 64.80; 20 % of the
    # equity per symbol caps the position at 2 000 USD, exactly 40 shares at 50
    plan = sz.size(50.0, 47.6, THIRDS, 3, NO_COSTS, limits(budget=100.0, symbol_value=2_000.0))
    assert (plan.qty, plan.quantities) == (40, (13, 13, 14))
    assert plan.risk == pytest.approx(64.80)
    assert plan.binding == sz.SYMBOL_CAP


def test_V20_costs() -> None:
    costs = sz.Costs(commission_usd=1.5, bps=0.0, min_usd=0.0, max_cost_to_risk=0.20)
    three = sz.Plan(9, "tranches", (3, 3, 3), (99.0, 98.0, 97.0), 25.0, 6.0, 0.0)
    assert three.commissions == 4 * 1.5
    assert sz.failing(three, 100.0, WIDE, costs) == sz.COST_GATE  # 24 %
    accepted = sz.Plan(9, "tranches", (3, 3, 3), (99.0, 98.0, 97.0), 30.0, 6.0, 0.0)
    assert sz.failing(accepted, 100.0, WIDE, costs) is None  # 20 %
    # 10 000 USD, START and SA 0.25: budget 25 USD; the three stops are refused, one or two
    # shares on a single stop remain (2 orders, 3 USD) if their risk reaches 15 USD
    plan = sz.size(100.0, 90.0, THIRDS, 3, costs, limits(budget=25.0))
    assert (plan.qty, plan.layout) == (2, "single")
    assert plan.commissions == 3.0
    assert plan.risk == pytest.approx(20.0)
