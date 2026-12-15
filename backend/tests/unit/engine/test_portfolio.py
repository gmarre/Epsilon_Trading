"""Pass C (engine.portfolio) on synthetic inputs."""

from __future__ import annotations

import dataclasses
from datetime import date

import polars as pl
import pytest

from fixtures import portfolio_kit as kit
from noam.engine.pass_c import CONSTANT, DEFENSIVE, profiles
from noam.engine.portfolio import NoteRow, RegimeDay
from noam.research.stress import reprice
from noam.strategy import schema as s
from noam.strategy.blocks import regime as rb
from noam.strategy.blocks import sizing as sz


def be_moves(path_id: str, entry: float, minute: int = 6, day: int = 1) -> list[kit.PathEvent]:
    """Every stop of the tranches path to break-even (the trade becomes free)."""
    return [
        kit.event(path_id, k, "stop_move", tranche=k + 1, stop=entry, minute=minute, day=day)
        for k in range(3)
    ]


def test_a_trade_sells_its_tranches_and_pays_its_costs() -> None:
    c = kit.candidate("A", entry=100.0, stop=97.0, bps=10.0)
    pid = c.paths["tranches"].path_id
    events = {
        pid: [
            kit.event(pid, 0, "target_r", pct=30.0, price=109.0, minute=40),
            kit.event(pid, 1, "stop_initial", tranche=1, pct=100.0, price=99.0, minute=50),
            kit.event(pid, 2, "period_end", pct=100.0, price=105.0, minute=60, day=2),
        ]
    }
    result = kit.run([c], events=events)
    t = result.trades[0]
    q = t["qty"]
    assert t["layout"] == "tranches" and q >= 3
    fills = result.fills
    assert [f["kind"] for f in fills] == ["entry", "target_r", "stop_initial", "period_end"]
    sold = [f["qty"] for f in fills[1:]]
    assert sum(sold) == q
    assert sold[0] == int(q * 0.30)  # rounded down (TG-003)
    # sales pay the slippage of the entry's tier, rounded down to the cent
    assert fills[1]["exec_price"] == pytest.approx(108.89)  # 109 - 0.109, down to the cent
    assert t["orders"] == 4 and t["commissions"] == pytest.approx(6.0)
    net = sum(f["qty"] * f["exec_price"] for f in fills[1:]) - q * 100.0 - 6.0
    assert t["net"] == pytest.approx(net)
    assert t["r"] == pytest.approx(net / t["r_money"])
    # flat at the end: the equity of the last session is the cash
    last = result.equity[-1]
    assert last["open_trades"] == 0 and last["equity"] == pytest.approx(100_000.0 + net)


def test_a_fill_through_the_stop_leaves_at_once_as_one_order() -> None:
    # the signal is sized on three tranches, then the next Open is under the stop: pass B
    # gives a path with one stop, sold at its fill (EXE-001)
    c = kit.candidate("A", entry=96.0, stop=97.0, limit=100.0)
    info = dataclasses.replace(c.paths["tranches"], tranche_stops=(97.0,))
    c = dataclasses.replace(c, paths={**c.paths, "tranches": info})
    out = kit.event(info.path_id, 1, "stop_initial", pct=100.0, price=96.0, minute=5)
    t = kit.run([c], events={info.path_id: [out]}).trades[0]
    assert t["layout"] == "tranches" and t["qty"] > 3
    assert list(t["tranche_qty"]) == [t["qty"]]
    assert t["exit_type"] == "stop_initial"
    assert t["net"] == pytest.approx(-t["commissions"] - 0.01 * t["qty"])  # minimum slippage


def test_hr01_counts_risky_trades_and_free_trades_do_not() -> None:
    cands = [kit.candidate(x, minute=4 + i, order=i) for i, x in enumerate("ABC")]
    pid = cands[0].paths["tranches"].path_id
    events = {pid: [*be_moves(pid, 100.0, minute=5), kit.period_end(pid, 100.0)]}
    result = kit.run(cands, events=events)
    assert [d["motive"] for d in result.decisions] == [None, None, None]


def test_hr02_three_new_positions_per_session() -> None:
    cands = [kit.candidate(x, minute=4 + i, order=i) for i, x in enumerate("ABCD")]
    cands.append(kit.candidate("E", minute=4, day=2, order=9))
    events = {}
    for c in cands:
        pid = c.paths["tranches"].path_id
        events[pid] = [
            *be_moves(pid, 100.0, minute=c.minute + 1, day=1),
            kit.period_end(pid, 100.0),
        ]
    result = kit.run(cands, events=events)
    motives = {d["instrument_id"]: d["motive"] for d in result.decisions}
    assert motives == {"A": None, "B": None, "C": None, "D": "HR-02", "E": None}


def test_hr03_blocks_the_eve_of_a_macro_event_and_a_missing_calendar() -> None:
    c = kit.candidate("A")
    rules = dataclasses.replace(kit.RULES, macro_events=("CPI",))
    result = kit.run([c], macro={kit.session(1): "CPI 2024-03-05"}, rules=rules)
    assert result.decisions[0]["motive"] == "HR-03"
    assert result.decisions[0]["macro"] == "CPI 2024-03-05"
    blocked = kit.run([c], macro_missing=True, rules=rules)
    assert blocked.decisions[0]["motive"] == "HR-03_calendar"


def test_one_trade_per_symbol_and_a_reentry_after_the_close() -> None:
    first = kit.candidate("A", minute=4, order=0)
    again = kit.candidate("A", minute=20, order=1)
    later = kit.candidate("A", minute=50, order=2)
    pid = first.paths["tranches"].path_id
    events = {pid: [kit.event(pid, 0, "review_exit", pct=100.0, price=100.0, minute=30)]}
    result = kit.run([first, again, later], events=events)
    assert [d["motive"] for d in result.decisions] == [None, "already_held", None]
    assert len(result.trades) == 2


def test_the_session_note_sets_the_sa_and_an_unknown_note_blocks() -> None:
    sa = rb.sa_params({})
    c = kit.candidate("A")
    note = {(kit.session(1), 5): NoteRow(0.6, 50, 50, 1.0, 1.0)}  # fill minute
    result = kit.run([c], note=note, sa=sa)
    d = result.decisions[0]
    # gap +1, watchlist 1, Top10 1, Holdings 0.5 without position: note 3.5, SA 1.5
    assert d["note"] == pytest.approx(3.5) and d["sa"] == 1.5
    assert d["risk_pct"] == pytest.approx(1.5)
    unknown = kit.run([c], note={(kit.session(1), 5): NoteRow(0.6, 0, 0, None, None)}, sa=sa)
    assert unknown.decisions[0]["motive"] == "sa_unknown"
    missing_daily = kit.run(
        [c], note=note, sa=sa, regime={kit.session(1): RegimeDay(None, None, True, None)}
    )
    assert missing_daily.decisions[0]["motive"] == "regime_blocked"


def test_holdings_read_the_marks_of_the_lines_held() -> None:
    sa = rb.sa_params({})
    a = kit.candidate("A", minute=4, order=0)
    b = kit.candidate("B", minute=10, order=1)
    note = {
        (kit.session(1), 5): NoteRow(0.0, 10, 10, 0.5, 0.5),
        (kit.session(1), 11): NoteRow(0.0, 10, 10, 0.5, 0.5),
    }
    marks: dict[tuple[date, int | None], dict[str, tuple[float | None, float | None]]] = {
        (kit.session(1), 11): {"A": (101.0, 99.0)}  # A is up at B's fill (minute 11)
    }
    result = kit.run([a, b], note=note, marks=marks, sa=sa)
    assert result.decisions[1]["holdings"] == 1.0
    assert result.decisions[1]["note"] == pytest.approx(2.0)


def test_two_losses_lower_the_rate_of_the_next_entry() -> None:
    cands = [kit.candidate(x, minute=4, day=d, order=d) for d, x in ((1, "A"), (2, "B"), (3, "C"))]
    events = {}
    for c, day in zip(cands[:2], (1, 2), strict=True):
        pid = c.paths["tranches"].path_id
        events[pid] = [kit.event(pid, 0, "stop_initial", pct=100.0, price=97.0, minute=30, day=day)]
    result = kit.run(cands, events=events)
    rates = [t["rate_pct"] for t in result.trades]
    assert rates == [1.0, 1.0, 0.5]
    assert result.trades[2]["level"] == "DD1"


def test_participation_caps_the_quantity() -> None:
    # 1 % of 150 shares: 1 share; a wide stop so that its risk passes the cost gate
    c = kit.candidate("A", stop=80.0, next_volume=150.0)
    result = kit.run([c])
    t = result.trades[0]
    assert (t["qty"], t["layout"], t["binding"]) == (1, "single", "participation")
    refused = kit.run([kit.candidate("A", stop=80.0, next_volume=50.0)])
    assert refused.decisions[0]["motive"] == "participation"


def test_exits_over_the_participation_are_counted_not_capped() -> None:
    c = kit.candidate("A")
    pid = c.paths["tranches"].path_id
    events = {pid: [kit.event(pid, 0, "review_exit", pct=100.0, price=101.0, volume=10.0)]}
    result = kit.run([c], events=events)
    assert result.fills[-1]["over_participation"]
    assert result.trades[0]["over_participation"] == 1
    assert result.fills[-1]["qty"] == result.trades[0]["qty"]


def test_the_aggregate_risk_cap() -> None:
    # 100 000 USD at START (1 %): budget 1 000 USD per trade; an aggregate cap of 1.5 %
    # leaves about 500 USD of risk for the second trade
    caps = kit.strategy().risk.portfolio_caps.model_copy(update={"aggregate_stop_risk_pct": 1.5})
    a = kit.candidate("A", entry=100.0, stop=50.0, minute=4, order=0)
    b = kit.candidate("B", entry=100.0, stop=50.0, minute=10, order=1)
    result = kit.run([a, b], caps=caps)
    first, second = result.trades
    assert first["binding"] == "budget" and first["planned_risk"] <= 1_000.0
    assert second["binding"] == "aggregate_risk"
    assert first["planned_risk"] + second["planned_risk"] <= 1_500.0 + 1e-6


def test_replay_is_identical() -> None:
    cands = [kit.candidate(x, minute=4 + 3 * i, order=i) for i, x in enumerate("ABCD")]
    assert kit.run(cands) == kit.run(cands)


def test_later_candidates_never_change_earlier_decisions() -> None:
    early = [kit.candidate(x, minute=4 + i, order=i) for i, x in enumerate("AB")]
    late = [kit.candidate(x, minute=4, day=3, order=10 + i) for i, x in enumerate("CD")]
    full = kit.run([*early, *late])
    cut = kit.run(early)
    assert full.decisions[: len(early)] == cut.decisions


def shadow_risk(**updates: object) -> s.Risk:
    st = kit.strategy()
    ladder = st.risk.drawdown_ladder.model_copy(
        update={"enabled": True, "shadow_trades": True, "neutral_band_R": 0.1, **updates}
    )
    return st.risk.model_copy(update={"drawdown_ladder": ladder})


def stopped_out(c: kit.Candidate, day: int) -> list[kit.PathEvent]:
    pid = c.paths["tranches"].path_id
    return [
        kit.event(pid, k, "stop_initial", tranche=k + 1, pct=100.0, price=p, minute=30 + k, day=day)
        for k, p in enumerate(c.paths["tranches"].tranche_stops)
    ]


def test_signals_refused_by_the_budget_are_followed_without_capital() -> None:
    # D76: 1 000 USD at 1 %: 10 USD of budget, the cost gate refuses every plan; both signals
    # are followed as shadow trades, stopped out, and their r takes the ladder down
    a = kit.candidate("A", day=1)
    b = kit.candidate("B", day=2)
    events = {
        a.paths["tranches"].path_id: stopped_out(a, 1),
        b.paths["tranches"].path_id: stopped_out(b, 2),
    }
    result = kit.run([a, b], events=events, capital=1_000.0, risk=shadow_risk())
    assert [d["motive"] for d in result.decisions] == [sz.COST_GATE, sz.COST_GATE]
    assert [d["shadow"] for d in result.decisions] == [True, True]
    assert result.trades == [] and result.fills == []
    assert len(result.shadows) == 2
    assert all(s["r"] < -0.1 for s in result.shadows)  # every stop hit: about -1 R
    assert [(c["change"], c["shadow"]) for c in result.ladder_changes] == [("START→DD1", True)]
    # no capital: the equity never moves
    assert {row["equity"] for row in result.equity} == {1_000.0}
    assert result.equity[-1]["level"] == "DD1"


def test_refusals_by_a_hard_rule_are_not_followed() -> None:
    c = kit.candidate("A")
    rules = dataclasses.replace(kit.RULES, max_new=0)
    result = kit.run([c], capital=1_000.0, risk=shadow_risk(), rules=rules)
    assert result.decisions[0]["motive"] == "HR-02"
    assert result.shadows == [] and not result.decisions[0]["shadow"]


def test_shadow_trades_are_off_unless_enabled() -> None:
    c = kit.candidate("A")
    result = kit.run([c], capital=1_000.0, risk=shadow_risk(shadow_trades=False))
    assert result.decisions[0]["motive"] == sz.COST_GATE and result.shadows == []


def test_the_reference_profile_is_constant_risk_with_the_ladder_alongside() -> None:
    """D77: `role: companion` runs the reference at constant risk, the ladder next to it."""
    st = kit.strategy()
    assert st.risk.drawdown_ladder.role == "companion"
    plan = profiles(st)
    assert [p.name for p in plan] == [CONSTANT, DEFENSIVE]
    assert plan[0].strategy.risk.drawdown_ladder.enabled is False
    assert plan[1].strategy is st
    ladder = st.risk.drawdown_ladder
    as_reference = ladder.model_copy(update={"role": "reference"})
    st_ref = st.model_copy(
        update={"risk": st.risk.model_copy(update={"drawdown_ladder": as_reference})}
    )
    assert [p.name for p in profiles(st_ref)] == [DEFENSIVE]
    off = ladder.model_copy(update={"enabled": False})
    st_off = st.model_copy(update={"risk": st.risk.model_copy(update={"drawdown_ladder": off})})
    assert [p.name for p in profiles(st_off)] == [CONSTANT]


def stressed(multiplier: float) -> dict[str, object]:
    """Overrides of the configuration as `pass_c.config_of` builds them."""
    return {
        "cost_multiplier": multiplier,
        "commission": sz.Commission(per_order_usd=1.5, multiplier=multiplier),
        "min_usd": 0.01 * multiplier,
    }


def test_the_cost_stress_multiplies_commissions_and_slippage_only() -> None:
    """EXE-004: the prices, the stops and the instants of the path never move."""
    c = kit.candidate("A", entry=100.10, stop=97.0, limit=100.1, bps=10.0, fill=100.0)
    pid = c.paths["tranches"].path_id
    events = {
        pid: [
            kit.event(pid, 0, "target_r", pct=30.0, price=109.0, minute=40),
            kit.event(pid, 1, "period_end", pct=100.0, price=105.0, minute=60, day=2),
        ]
    }
    base = kit.run([c], events=events, **stressed(1.0))
    double = kit.run([c], events=events, **stressed(2.0))
    assert [f["price"] for f in double.fills] == [f["price"] for f in base.fills]
    assert [f["ts"] for f in double.fills] == [f["ts"] for f in base.fills]
    assert base.trades[0]["entry_price"] == pytest.approx(100.10)
    assert double.trades[0]["entry_price"] == pytest.approx(100.20)  # fill + 2 x 10 bps
    assert double.fills[0]["commission"] == pytest.approx(2 * base.fills[0]["commission"])
    assert base.fills[1]["exec_price"] == pytest.approx(108.89)
    assert double.fills[1]["exec_price"] == pytest.approx(108.78)  # 109 - 0.218, down
    assert double.trades[0]["tranche_stops"] == base.trades[0]["tranche_stops"]
    assert double.trades[0]["r"] < base.trades[0]["r"]
    net = sum(
        (f["exec_price"] if f["kind"] != "entry" else -f["exec_price"]) * f["qty"] - f["commission"]
        for f in double.fills
    )
    assert double.trades[0]["net"] == pytest.approx(net)
    assert double.equity[-1]["equity"] == pytest.approx(100_000.0 + net)


def test_the_cost_gate_reads_the_stressed_commissions() -> None:
    """20 shares (cap per symbol), risk near 40 USD, four orders at 1.5 USD: 6 USD pass the
    gate of 20 %, 12 USD do not."""
    c = kit.candidate("A", entry=100.0, stop=97.0, fill=99.99)
    assert kit.run([c], capital=10_000.0, **stressed(1.0)).trades[0]["qty"] == 20
    refused = kit.run([c], capital=10_000.0, **stressed(2.0))
    assert not refused.trades and refused.decisions[0]["motive"] == "cost_gate"


def test_the_trades_of_a_run_are_repriced_without_changing_them() -> None:
    c = kit.candidate("A", entry=100.10, stop=97.0, limit=100.1, bps=10.0, fill=100.0)
    pid = c.paths["tranches"].path_id
    events = {
        pid: [
            kit.event(pid, 0, "target_r", pct=30.0, price=109.0, minute=40),
            kit.event(pid, 1, "period_end", pct=100.0, price=210.0, day=2, scale=2.0),
        ]
    }
    base = kit.run([c], events=events, **stressed(1.0))
    trades, fills = pl.DataFrame(base.trades), pl.DataFrame(base.fills)
    same = reprice(trades, fills, kit.config(**stressed(1.0)))
    assert same.get_column("net")[0] == pytest.approx(base.trades[0]["net"])
    assert same.get_column("r")[0] == pytest.approx(base.trades[0]["r"])
    dear = reprice(trades, fills, kit.config(**stressed(2.0)))
    q = base.trades[0]["qty"]
    extra = base.trades[0]["net"] - dear.get_column("net")[0]
    assert extra > base.trades[0]["commissions"] + 0.10 * q  # fees again, entry slippage again
    assert dear.get_column("r")[0] == pytest.approx(
        dear.get_column("net")[0] / base.trades[0]["r_money"]
    )
