"""Trade accounting of the dataset: the same as a trade taken alone by pass C (D83)."""

from __future__ import annotations

import pytest

from fixtures import portfolio_kit as kit
from noam.lab.trades import Request, lab_config, net_r, plan_alone


@pytest.mark.parametrize("last", [90.0, 100.0, 112.0])
def test_the_net_r_is_the_one_of_pass_c(last: float) -> None:
    # stop at 10 %: neither the cash nor the exposure cap of pass C binds
    c = kit.candidate("A", entry=100.0, stop=90.0, bps=10.0)
    info = c.paths["tranches"]
    pid = info.path_id
    events = [
        kit.event(pid, 0, "target_r", pct=30.0, price=130.0, minute=40),
        kit.event(pid, 1, "stop_move", tranche=1, stop=100.0, minute=41),
        kit.event(pid, 2, "stop_initial", tranche=2, pct=100.0, price=93.3, minute=50),
        kit.event(pid, 3, "period_end", pct=100.0, price=last, minute=60, day=2),
    ]
    config = kit.config()
    trade = kit.run([c], events={pid: events}).trades[0]
    plan = plan_alone(c.limit, c.stop, info.slippage_bps, config)
    assert plan.qty == trade["qty"] and plan.layout == trade["layout"] == "tranches"
    request = Request((c.session, "A"), "pivot3", "sig", c, plan)
    assert net_r(request, info, events, lab_config(config)) == pytest.approx(trade["r"], abs=1e-12)


def test_a_budget_under_one_share_still_gives_one_share() -> None:
    plan = plan_alone(5_000.0, 3_000.0, 0.0, kit.config())
    assert (plan.qty, plan.layout) == (1, "single")
