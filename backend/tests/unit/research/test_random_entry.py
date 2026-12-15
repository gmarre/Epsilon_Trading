"""Random entry of the verdict (D67, ADR 0029) on hand-made lists."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from fixtures import portfolio_kit as kit
from noam.engine.funnel import compile_plan
from noam.engine.signals import FILLED, NOT_FILLED, compile_entry
from noam.research import random_entry as rnd

SESSIONS = kit.sessions(12)


def log(rows: dict[str, dict[int, bool]]) -> pl.DataFrame:
    """instrument -> {session number (1..): actionable}."""
    return pl.DataFrame(
        [
            {"session": SESSIONS[n - 1], "instrument_id": iid, "actionable": ok}
            for iid, days in rows.items()
            for n, ok in days.items()
        ],
        schema={"session": pl.Date, "instrument_id": pl.String, "actionable": pl.Boolean},
    )


def test_the_validity_comes_from_the_union_stage() -> None:
    assert rnd.validity(kit.strategy()) == 5


def test_windows_are_blocks_of_consecutive_candidate_sessions() -> None:
    frame = log(
        {
            "A": dict.fromkeys(range(1, 8), True),  # 7 sessions: a block of 5, a block of 2
            "B": {2: True, 3: False, 6: True},  # a gap starts a new window
        }
    )
    w = rnd.candidate_windows(frame, SESSIONS, 5).sort("instrument_id", "session")
    a = w.filter(pl.col("instrument_id") == "A")
    assert a.get_column("slot").to_list() == [0, 1, 2, 3, 4, 0, 1]
    assert a.get_column("window").n_unique() == 2
    b = w.filter(pl.col("instrument_id") == "B")
    assert b.get_column("slot").to_list() == [0, 1, 0]
    assert b.get_column("window").n_unique() == 2
    assert sorted(w.get_column("window").unique().to_list()) == [0, 1, 2, 3]


def test_a_draw_takes_at_most_one_actionable_day_per_window() -> None:
    frame = log({"A": dict.fromkeys(range(1, 6), True), "B": {1: True, 2: False, 3: True}})
    w = rnd.candidate_windows(frame, SESSIONS, 5)
    counts: dict[tuple[date, str], int] = {}
    draws = 4000
    for i in range(draws):
        days = rnd.draw_days(w, 5, 7, i)
        assert len([d for d in days if d[1] == "A"]) == 1
        assert len([d for d in days if d[1] == "B"]) <= 1
        assert (SESSIONS[1], "B") not in days  # not ACTIONNABLE that day
        for d in days:
            counts[d] = counts.get(d, 0) + 1
    # every (symbol, ACTIONNABLE day) has the same probability, whatever happens later
    for n in counts.values():
        assert n / draws == pytest.approx(1 / 5, abs=0.025)
    assert len(counts) == 7


def test_draws_are_replayed_and_differ_between_seeds() -> None:
    frame = log({x: dict.fromkeys(range(1, 13), True) for x in "ABCDEFGH"})
    w = rnd.candidate_windows(frame, SESSIONS, 5)
    assert rnd.draw_days(w, 5, 1, 3) == rnd.draw_days(w, 5, 1, 3)
    assert rnd.draw_days(w, 5, 1, 3) != rnd.draw_days(w, 5, 1, 4)
    assert rnd.draw_days(w, 5, 1, 3) != rnd.draw_days(w, 5, 2, 3)


def test_later_sessions_never_change_an_earlier_draw() -> None:
    """Causality: the list truncated after a date gives the same entries up to that date."""
    frame = log(
        {
            "A": dict.fromkeys(range(1, 13), True),
            "B": dict.fromkeys(range(3, 10), True),
            "C": {1: True, 2: True, 8: True, 9: True},
        }
    )
    full = rnd.candidate_windows(frame, SESSIONS, 5)
    for cut in range(1, 13):
        last = SESSIONS[cut - 1]
        part = rnd.candidate_windows(frame.filter(pl.col("session") <= last), SESSIONS, 5)
        for i in range(20):
            expected = {d for d in rnd.draw_days(full, 5, 11, i) if d[0] <= last}
            assert rnd.draw_days(part, 5, 11, i) == expected


def test_the_stop_distance_is_the_median_of_the_trades_in_atr() -> None:
    day = SESSIONS[0]
    signals = pl.DataFrame(
        {
            "session": [day] * 4,
            "instrument_id": ["A", "B", "C", "D"],
            "minute": [5, 6, 7, 8],
            "D1.ATR14": [2.0, 4.0, 1.0, 1.0],
        }
    )
    trades = pl.DataFrame(
        {
            "signal_id": [f"{day.isoformat()}:{i}:{m}" for i, m in (("A", 5), ("B", 6), ("C", 7))],
            "entry_price": [10.0, 20.0, 30.0],
            "initial_stop": [9.0, 19.0, 29.0],  # 0.5, 0.25 and 1 ATR
        }
    )
    assert rnd.stop_distance_atr(trades, signals) == pytest.approx(0.5)


def test_the_entry_is_at_the_open_of_the_first_bar_of_the_window() -> None:
    strategy = kit.strategy()
    entry = compile_entry(strategy, compile_plan(strategy))
    cands = pl.DataFrame(
        {
            "ticker": ["A", "B", "C"],
            "kind": ["actionable"] * 3,
            "D1.ATR14": [4.0, 4.0, None],
            "D1.DVOL20": [5e7, 5e7, 5e7],  # 10 bps
        }
    )
    state = pl.DataFrame(
        {
            "ticker": ["A", "A", "A", "B", "C"],
            "minute": [4, 5, 6, 7, 5],
            "open": [99.0, 100.0, 101.0, 50.0, 30.0],
            "volume": [1.0, 5000.0, 1.0, 1.0, 1.0],
            "flagged": [False, True, False, False, False],
        }
    )
    out = rnd.random_signals(cands, state, entry, strategy, 0.5)
    a, b, c = out.iter_rows(named=True)
    assert a["outcome"] == FILLED and a["minute"] == 4  # filled at the Open of minute 5
    assert a["fill_price"] == 100.0 and a["next_volume"] == 5000.0 and a["flagged"] is True
    assert a["stop"] == pytest.approx(98.10)  # E = 100.10, k x ATR = 2
    # same band as the strategy: min(0.1 % of the trigger, 0.10 x distance)
    assert a["limit"] == pytest.approx(100.10)
    assert b["outcome"] == NOT_FILLED and b["fill_price"] is None  # no bar at 09:35
    assert c["outcome"] != FILLED  # ATR unknown


def test_draws_replay_pass_c_on_their_own_candidates() -> None:
    cands = [kit.candidate(x, minute=4, day=d, order=i) for i, (x, d) in enumerate(
        [("A", 1), ("A", 2), ("A", 3), ("A", 4), ("A", 5)]
    )]  # fmt: skip
    events = {
        c.paths["tranches"].path_id: [
            kit.event(
                c.paths["tranches"].path_id, 0, "target_r", pct=100.0, price=100.0 + i, day=i + 1
            )
        ]
        for i, c in enumerate(cands)
    }
    inputs = kit.inputs(cands, events=events)
    frame = log({"A": dict.fromkeys(range(1, 6), True)})
    windows = rnd.candidate_windows(frame, SESSIONS, 5)
    draws = rnd.run_draws(
        inputs, windows, 5, kit.config(), kit.calendar(), seed=3, draws=30, log=lambda _: None
    )
    assert [d.draw for d in draws] == list(range(30))
    assert all(d.entries == 1 and d.trades == 1 for d in draws)
    assert len({round(d.expectancy_r, 9) for d in draws}) == 5  # one value per day drawn
    again = rnd.run_draws(
        inputs, windows, 5, kit.config(), kit.calendar(), seed=3, draws=30, log=lambda _: None
    )
    assert again == draws
