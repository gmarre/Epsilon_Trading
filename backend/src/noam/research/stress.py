"""Cost stress on the trades of a run (EXE-004, EXE-008, ADR 0029).

The stress of the verdict replays pass C with the commissions and the slippage multiplied
(`engine.pass_c.config_of(..., cost_multiplier)`): the sizing and the cost gate see the higher
costs, so some trades change or disappear. `reprice` gives the second reading, for
information: the very same trades and quantities, their costs alone recomputed, as if the
real costs had been a multiple of the planned ones. R_monétaire stays the planned one.
"""

from __future__ import annotations

from typing import Any

import polars as pl

from noam.engine.paths import ENTRY
from noam.engine.portfolio import Config, PathInfo, entry_paid, sell_price


def reprice(trades: pl.DataFrame, fills: pl.DataFrame, config: Config) -> pl.DataFrame:
    """trade_id, net and r of `trades` (costs x 1) at the costs of `config`."""
    schema = {"trade_id": pl.Int64, "net": pl.Float64, "r": pl.Float64}
    if trades.height == 0:
        return pl.DataFrame(schema=schema)
    m = config.cost_multiplier
    by_trade: dict[int, list[dict[str, Any]]] = {}
    for f in fills.iter_rows(named=True):
        by_trade.setdefault(int(f["trade_id"]), []).append(f)
    rows: list[dict[str, Any]] = []
    for t in trades.iter_rows(named=True):
        bps = float(t["slippage_bps"])
        info = PathInfo(
            path_id=t["path_id"],
            layout=t["layout"],
            entry_price=float(t["entry_price"]),
            tranche_stops=(),
            j1_factor=1.0,
            slippage_bps=bps,
            fill_price=t["fill_price"],
        )
        net = 0.0
        for f in by_trade[int(t["trade_id"])]:
            qty = int(f["qty"])
            if f["kind"] == ENTRY:
                paid = entry_paid(info, config.min_usd, m)
                net -= qty * paid + config.commission.order(qty, paid, sell=False)
                continue
            scale = float(f["shares"]) / qty
            price = sell_price(float(f["price"]), scale, bps * m, config.min_usd)
            net += qty * price - config.commission.order(qty * scale, price / scale, sell=True)
        r_money = float(t["r_money"])
        rows.append(
            {
                "trade_id": int(t["trade_id"]),
                "net": net,
                "r": net / r_money if r_money > 0 else None,
            }
        )
    return pl.DataFrame(rows, schema=schema)
