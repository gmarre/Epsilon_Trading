"""Blocks of pass C: sizing, progressive exposure, session note (P1-11)."""

from __future__ import annotations

import dataclasses
from datetime import date

import polars as pl
import pytest

from noam.engine.session_note import last_prices, note_rows
from noam.strategy.blocks import regime as rb
from noam.strategy.blocks import sizing as sz
from noam.strategy.blocks.progressive import Ladder

THIRDS = (1 / 3, 2 / 3, 1.0)
COSTS = sz.Costs(commission=sz.Commission.flat(1.5), bps=10.0, min_usd=0.01, max_cost_to_risk=0.20)


def limits(**kw: float | int | None) -> sz.Limits:
    values: dict[str, float | int | None] = {
        "budget": 1e9,
        "cash": 1e12,
        "symbol_value": 1e12,
        "gross_room": 1e12,
        "risk_room": 1e12,
        "max_shares": None,
    }
    values.update(kw)
    return sz.Limits(**values)  # pyright: ignore[reportArgumentType]


def test_the_budget_includes_commissions_and_estimated_slippage() -> None:
    plan = sz.size(100.0, 97.0, THIRDS, 3, COSTS, limits(budget=500.0))
    assert plan.risk + plan.commissions + plan.slippage <= 500.0
    bigger = sz.plan_for(plan.qty + 1, 100.0, 97.0, THIRDS, 3, COSTS)
    assert bigger.risk + bigger.costs > 500.0
    # slippage: 10 bp of each price, on the entry and on each stop
    assert plan.slippage == pytest.approx(
        plan.qty * 0.10
        + sum(q * s * 1e-3 for q, s in zip(plan.quantities, plan.stops, strict=True))
    )
    assert plan.binding == sz.BUDGET


def test_cash_and_the_gross_room_bound_the_quantity() -> None:
    cash = sz.size(100.0, 70.0, THIRDS, 3, COSTS, limits(cash=1_000.0))
    assert cash.qty == 9 and cash.binding == sz.CASH  # 9 x 100.10 + 1.5 <= 1 000
    gross = sz.size(100.0, 70.0, THIRDS, 3, COSTS, limits(gross_room=550.0))
    assert gross.qty == 5 and gross.binding == sz.GROSS_CAP


def test_refusals_carry_their_motive() -> None:
    assert sz.size(100.0, 97.0, THIRDS, 3, COSTS, limits(budget=2.0)).binding == sz.BUDGET
    assert sz.size(100.0, 97.0, THIRDS, 3, COSTS, limits(max_shares=0)).binding == sz.PARTICIPATION
    assert sz.size(100.0, 100.0, THIRDS, 3, COSTS, limits()).binding == sz.INVALID_STOP
    # one share of 3 USD of risk never passes the cost gate (2 orders, 3 USD)
    assert sz.size(100.0, 97.0, THIRDS, 3, COSTS, limits(cash=150.0)).binding == sz.COST_GATE


def test_a_single_fraction_never_builds_tranches() -> None:
    plan = sz.size(100.0, 90.0, (1.0,), 1, COSTS, limits(budget=500.0))
    assert plan.layout == "single" and plan.quantities == (plan.qty,)


@pytest.mark.parametrize(
    ("qty", "quantities", "expected"),
    [
        (30, (33, 33, 34), (10, 10, 10)),
        (21, (23, 23, 24), (7, 7, 7)),
        (1, (1, 1, 1), (0, 0, 1)),  # ties go to the farthest stop
        (5, (0, 0, 4), (0, 0, 4)),  # never more than a tranche holds
    ],
)
def test_partial_sales_by_largest_remainder(
    qty: int, quantities: tuple[int, ...], expected: tuple[int, ...]
) -> None:
    assert sz.distribute(qty, quantities) == expected


def test_sale_quantity_rounds_down_with_one_share_at_least() -> None:
    assert sz.sale_quantity(30, 100) == 30
    assert sz.sale_quantity(30, 49) == 14
    assert sz.sale_quantity(30, 2) == 1
    assert sz.sale_quantity(30, 0) == 0


def test_dd4_does_not_go_down_and_resets_its_counters() -> None:
    lad = Ladder({"START": 1, "DD1": 0.5, "DD2": 0.25, "DD3": 0.125, "DD4": 0.0625}, 4, 2, 6, 3)
    for _ in range(8):
        lad.close_trade(-1.0)
    assert lad.name == "DD4" and lad.consecutive_losses == 0
    lad.close_trade(-1.0)
    assert lad.close_trade(-1.0) is None and lad.name == "DD4"
    assert lad.at_least(1) is None
    lad = Ladder({"START": 1, "DD1": 0.5, "DD2": 0.25, "DD3": 0.125, "DD4": 0.0625}, 4, 2, 6, 3)
    assert lad.at_least(1) == "START→DD1"


def test_a_loss_debt_of_four_r_goes_down() -> None:
    lad = Ladder({"START": 1, "DD1": 0.5, "DD2": 0.25, "DD3": 0.125, "DD4": 0.0625}, 4, 2, 6, 3)
    lad.close_trade(-3.0)
    lad.close_trade(0.5)  # a gain resets the losses, not the debt (2.5 R)
    assert lad.name == "START" and lad.loss_debt == pytest.approx(2.5)
    assert lad.close_trade(-1.5) == "START→DD1"


def test_gap_component_and_holdings() -> None:
    assert rb.gap_component(0.5, 0.5) == 1
    assert rb.gap_component(-0.5, 0.5) == -1
    assert rb.gap_component(-0.16, 0.5) == 0
    assert rb.gap_component(None, 0.5) is None
    assert rb.holdings_state(0, 0) == 0.5
    assert rb.holdings_state(2, 3) == 1.0
    assert rb.holdings_state(1, 3) == 0.0
    assert rb.holdings_state(1, 2) == 0.5


def _state() -> pl.DataFrame:
    rows = [
        # ticker, minute, open, close, volume
        ("AAA", 0, 10.0, 10.5, 1000.0),
        ("AAA", 1, 10.5, 10.6, 500.0),
        ("BBB", 0, 20.0, 19.0, 3000.0),
        ("CCC", 2, 5.0, 5.2, 100.0),  # first trade at minute 2
    ]
    return pl.DataFrame(rows, schema=["ticker", "minute", "open", "close", "volume"], orient="row")


def test_last_prices_are_causal() -> None:
    prices = {r["ticker"]: r for r in last_prices(_state(), 2).iter_rows(named=True)}
    assert prices["AAA"]["price"] == 10.6 and prices["AAA"]["volume"] == 1500.0
    assert prices["CCC"]["price"] == 5.0  # the Open of the bar of the signal
    assert prices["CCC"]["volume"] == 0.0


def test_the_note_counts_members_without_trade_as_not_up() -> None:
    members = pl.DataFrame(
        {
            "ticker": ["AAA", "BBB", "CCC", "DDD"],
            "instrument_id": ["a", "b", "c", "d"],
            "prev_close": [10.0, 19.5, 5.5, 3.0],
            "rvol_base": [1000.0, 1000.0, 1000.0, 1000.0],
        }
    )
    [row] = note_rows(date(2024, 3, 4), _state(), members, [1], 2, 0.3)
    # at minute 1: AAA 10.5 > 10 up; BBB 19 < 19.5; CCC and DDD without any trade: not up
    assert (row["wl_size"], row["wl_priced"]) == (4, 2)
    assert row["wl_up"] == pytest.approx(0.25)
    # Top 2 by RVOL: BBB (300 %), AAA (100 %): one up of two
    assert (row["top_size"], row["top_up"]) == (2, 0.5)
    [empty] = note_rows(date(2024, 3, 4), _state(), members.head(0), [1], 2, 0.3)
    assert empty["wl_up"] is None and empty["top_up"] is None
    # D81: an empty watchlist is neutral; a watchlist without any price stays unknown
    [neutral] = note_rows(date(2024, 3, 4), _state(), members.head(0), [1], 2, 0.3, 0.5)
    assert (neutral["wl_size"], neutral["wl_up"], neutral["top_up"]) == (0, 0.5, 0.5)
    [silent] = note_rows(date(2024, 3, 4), _state(), members.tail(1), [1], 2, 0.3, 0.5)
    assert silent["wl_up"] is None and silent["top_up"] is None


RATES = {"START": 1, "DD1": 0.5, "DD2": 0.25, "DD3": 0.125, "DD4": 0.0625}


def test_a_flat_result_is_neither_a_loss_nor_a_win() -> None:
    # D76: |r| <= 0.1 is flat; it resets the consecutive losses and is no win
    lad = Ladder(RATES, 4, 2, 6, 3, neutral_band_R=0.1)
    assert lad.close_trade(-0.08) is None and lad.close_trade(-0.1) is None
    assert lad.consecutive_losses == 0
    assert lad.close_trade(-0.5) is None and lad.close_trade(0.05) is None
    assert lad.close_trade(-0.5) is None  # the flat result broke the series
    assert lad.close_trade(-0.5) == "START→DD1"
    assert lad.close_trade(0.1) is None and lad.level_wins == 0
    assert lad.close_trade(0.11) is None and lad.level_wins == 1


def test_the_loss_debt_takes_flat_results_as_they_are() -> None:
    lad = Ladder(RATES, 4, 2, 6, 3, neutral_band_R=0.1)
    for _ in range(44):
        assert lad.close_trade(-0.09) is None
    assert lad.loss_debt == pytest.approx(3.96)
    assert lad.close_trade(-0.09) == "START→DD1"


def test_the_final_stop_fallback_sizes_the_whole_quantity() -> None:
    # REPLI_STOP_FINAL (MM-007): the three stops fail the cost gate, the whole quantity goes on
    # the final stop instead of one or two shares
    costs = sz.Costs(sz.Commission.flat(1.5), 0.0, 0.0, 0.20)
    lim = sz.Limits(
        budget=25.0, cash=1e9, symbol_value=1e9, gross_room=1e9, risk_room=1e9, max_shares=None
    )
    default = sz.size(100.0, 97.0, (1 / 3, 2 / 3, 1.0), 3, costs, lim)
    assert (default.qty, default.layout) == (0, "single") and default.binding == sz.COST_GATE
    full = sz.size(100.0, 97.0, (1 / 3, 2 / 3, 1.0), 3, costs, lim, final_stop_fallback=True)
    # three stops: risk <= 25 - 6 < 30 = 6 / 20 %; final stop: 7 x 3 = 21 + 3 <= 25, 3 <= 4.2
    assert (full.qty, full.layout, full.quantities) == (7, "single", (7,))


def test_exposure_ok_ignores_only_the_budget_and_the_cost_gate() -> None:
    costs = sz.Costs(sz.Commission.flat(1.5), 0.0, 0.0, 0.20)
    lim = sz.Limits(
        budget=0.0, cash=1e9, symbol_value=1e9, gross_room=1e9, risk_room=1e9, max_shares=None
    )
    assert sz.exposure_ok(100.0, 97.0, costs, lim)
    assert not sz.exposure_ok(100.0, 97.0, costs, dataclasses.replace(lim, symbol_value=50.0))
    assert not sz.exposure_ok(100.0, 97.0, costs, dataclasses.replace(lim, max_shares=0))
