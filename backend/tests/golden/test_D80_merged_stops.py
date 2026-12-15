"""D80: the example of Noam, from the path engine to the portfolio.

100 shares: at 2R one single stop at BE for 100; at 3R, 30 sold and the stop at BE covers 70.
The stops at the broker always cover exactly the quantity held.
"""

from __future__ import annotations

from typing import Any

from fixtures import paths_kit as pk
from fixtures import portfolio_kit as kit
from noam.engine.paths import ENTRY
from noam.engine.portfolio import PathEvent, Portfolio, Trade, merge_stop_sales
from noam.engine.reference import path_event
from noam.strategy.blocks.orders import StopOrder, broker_quantity, stop_orders


class Recorder(Portfolio):
    """Portfolio that records the stop orders of the trade after each event."""

    book: list[tuple[str, int, list[StopOrder]]]

    def _event(self, trade: Trade, e: PathEvent) -> None:
        super()._event(trade, e)
        self.book.append((e.kind, trade.qty, trade.stop_orders()))


def example(merge: bool) -> Recorder:
    """Entry 100, stop 97 (R = 3), 2R = 106, 3R = 109, then a fall through BE."""
    rows: list[pk.Row] = [(5, 100, 100, 100, 100), (6, 100, 106, 100, 106)]
    rows += [(7, 106, 109.5, 106, 109), (8, 109, 109, 105, 105), (9, 105, 105, 99, 99.5)]
    path = pk.run(pk.plan_version(), pk.signal(), "tranches", [(pk.day(1), pk.bars(1, rows))])
    events = [path_event(e) for e in path.events if e.kind != ENTRY]
    # 1 % of a bar of 10 000 shares: 100 shares (EXE-004)
    c = kit.candidate("AAA", next_volume=10_000)
    per_path = {c.paths["tranches"].path_id: merge_stop_sales(events) if merge else events}
    portfolio = Recorder(kit.inputs([c], events=per_path), kit.config(), kit.calendar())
    portfolio.book = []
    portfolio.run()
    return portfolio


def test_one_stop_at_be_for_100_then_for_70() -> None:
    portfolio = example(merge=True)
    held: dict[str, Any] = {}
    for kind, qty, orders in portfolio.book:
        held[kind] = (qty, [(o.price, o.quantity, o.managed_by) for o in orders])
    assert portfolio.result.trades[0]["qty"] == 100
    assert held["free"] == (100, [(100.0, 100, "broker")])  # 2R
    assert held["target_r"] == (70, [(100.0, 70, "broker")])  # 3R: 30 sold
    assert held["stop_be"] == (0, [])


def test_the_stops_always_cover_the_quantity_held() -> None:
    for merge in (True, False):
        portfolio = example(merge)
        assert portfolio.book
        assert all(broker_quantity(orders) == qty for _, qty, orders in portfolio.book)


def test_the_merged_stop_is_one_executed_order() -> None:
    merged, split = example(merge=True).result, example(merge=False).result
    sold = [(f["kind"], f["qty"]) for f in merged.fills]
    assert sold == [("entry", 100), ("target_r", 30), ("stop_be", 70)]
    assert (merged.trades[0]["orders"], split.trades[0]["orders"]) == (3, 5)
    assert sum(f["qty"] for f in split.fills if f["kind"] == "stop_be") == 70


def test_initial_stops_and_gaps_stay_separate_orders() -> None:
    assert stop_orders([99.0, 98.0, 97.0], [33, 33, 34]) == [
        StopOrder(99.0, 33, (1,)),
        StopOrder(98.0, 33, (2,)),
        StopOrder(97.0, 34, (3,)),
    ]
    # J2 opens under the three stops: three orders filled at the same Open
    days = [
        (pk.day(1, close=100), pk.bars(1, [(5, 100, 100, 100, 100)])),
        (pk.day(2, close=96), pk.bars(2, [(0, 96, 96, 96, 96)])),
    ]
    path = pk.run(pk.plan_version(), pk.signal(), "tranches", days)
    sales = [path_event(e) for e in path.events if e.kind == "stop_initial"]
    assert [e.price for e in sales] == [96.0, 96.0, 96.0]
    assert merge_stop_sales(sales) == sales


def test_the_software_stop_is_over_the_broker_stops() -> None:
    book = stop_orders([100.0, 100.0, 100.0], [0, 35, 35], software=103.49)
    assert book == [
        StopOrder(100.0, 70, (2, 3)),
        StopOrder(103.49, 70, (2, 3), "software"),
    ]
    assert broker_quantity(book) == 70
