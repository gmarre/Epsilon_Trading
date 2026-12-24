"""Replay review in two levels (ADR 0107): reveals, marks, decisions and refusals."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl
import pytest

from noam.api.replays import ReplayConflict, ReplayRefused, ReplayStore
from noam.core.calendar import xnys
from noam.lab import replay as rp
from noam.research.registry import default_db_url, open_engine

CAL = xnys()
ANCHOR = date(2019, 3, 15)


class TickingClock:
    """Each call a second later: the order of the reveals shows in their instants."""

    def __init__(self) -> None:
        self.at = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


def _window() -> rp.Window:
    row = {"instrument_id": "I1", "ticker": "ABC", "session": ANCHOR, "sa_d1": 1.5}
    return rp.window_of(row, CAL)


class FakeStore(ReplayStore):
    """Daily bars made up (close = 10 + 0.1 per session), 5-minute bars of 1 cent steps."""

    def _rows(self, r: Any) -> pl.DataFrame:
        w = _window()
        days = CAL.sessions_in_range(w.context_start, w.window_end)
        closes = [10 + 0.1 * i for i in range(len(days))]
        frame = pl.DataFrame(
            {
                "session": days,
                "open": [c - 0.05 for c in closes],
                "high": [c + 0.2 for c in closes],
                "low": [c - 0.2 for c in closes],
                "close": closes,
                "volume": [1000.0] * len(days),
                "adj_factor": [1.0] * len(days),
            }
        )
        return frame.with_columns(
            pl.col("close").rolling_mean(n, min_samples=1).alias(f"ma{n}") for n in rp.AVERAGES
        )

    def _five_bars(self, r: Any, day: date) -> list[dict[str, Any]]:
        start = CAL.session_open(day)
        out: list[dict[str, Any]] = []
        for i in range(rp.slots(CAL, day)):
            o = 20 + 0.01 * i
            out.append(
                {
                    "time": (start + timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "open": o,
                    "high": o + 0.05,
                    "low": o - 0.05,
                    "close": o + 0.01,
                    "volume": 100,
                }
            )
        return out


@pytest.fixture
def store(tmp_path: Path) -> FakeStore:
    engine = open_engine(default_db_url(tmp_path))
    s = FakeStore(engine, TickingClock(), CAL, tmp_path, lambda n: tmp_path)
    s.add_windows([_window()], "candidates_v3", rp.SEED)
    return s


def _id() -> str:
    return _window().id


def _line(
    a: date, b: date, kind: str = "resistance", role: str | None = None, level: float = 15.0
) -> dict[str, Any]:
    return {
        "kind": kind,
        "role": role,
        "start": {"date": a, "price": level, "snapped": True},
        "end": {"date": b, "price": level, "snapped": False},
    }


def test_nothing_after_the_last_revealed_session(store: FakeStore) -> None:
    state = store.state(_id())
    w = _window()
    assert state["revealed"] == 0
    assert state["daily"][-1]["time"] == CAL.previous_session(w.window_start).isoformat()
    assert all(b["revealed_at"] is None for b in state["daily"])
    assert len(state["daily"]) == rp.CONTEXT
    for n in range(1, 6):
        state = store.next(_id())
        assert state["revealed"] == n
        last = date.fromisoformat(state["daily"][-1]["time"])
        assert last == CAL.sessions_in_range(w.window_start, w.window_end)[n - 1]
        assert state["next_session"] == CAL.next_session(last).isoformat()
    stamps = [b["revealed_at"] for b in state["daily"] if b["revealed_at"] is not None]
    assert len(stamps) == 5 and stamps == sorted(stamps)


def test_a_stale_step_reveals_nothing(store: FakeStore) -> None:
    store.next(_id(), revealed=0)
    with pytest.raises(ReplayConflict):
        store.next(_id(), revealed=0)
    assert store.state(_id())["revealed"] == 1


def _open_day(store: FakeStore, level: float, reveal: int = 1) -> date:
    """Reveals `reveal` sessions, draws a flat resistance at `level` on the last one; returns
    it."""
    state = store.state(_id())
    for _ in range(reveal):
        state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    store.add_mark(
        _id(), {"kind": "resistance", "line": _line(CAL.previous_session(last), last, level=level)}
    )
    return last


def test_setup_ready_alone_opens_nothing_in_five_minutes(store: FakeStore) -> None:
    store.next(_id())
    state = store.add_mark(_id(), {"kind": "setup_ready"})
    assert state["marks"][-1]["kind"] == "setup_ready" and state["alerts"] == []
    state = store.next(_id())
    assert state["intraday"] is None and state["revealed"] == 2


def test_a_resistance_arms_an_alert_that_opens_each_day_empty(store: FakeStore) -> None:
    last = _open_day(store, 30.0, reveal=3)
    state = store.state(_id())
    [alert] = state["alerts"]
    assert alert["direction"] == "up" and alert["position"] == 3
    assert alert["level"] == pytest.approx(30.0) and alert["threshold"] == pytest.approx(30.01)
    mark = state["marks"][-1]
    assert mark["kind"] == "resistance" and mark["line"]["start"]["snapped"] is True
    state = store.next(_id())
    intraday = state["intraday"]
    assert intraday["session"] == CAL.next_session(last).isoformat()
    assert intraday["bars"] == [] and intraday["slots"] == 78
    assert intraday["alert_id"] == alert["id"] and intraday["line_level"] == pytest.approx(30.0)
    assert state["revealed"] == 3  # its daily bar is not shown
    with pytest.raises(ReplayRefused):  # no mark but a note while it is open
        store.add_mark(_id(), {"kind": "missed"})
    # never crossed: the whole session, then its daily bar; the alert stays armed
    state = store.advance(_id())
    assert state["intraday"] is None and state["revealed"] == 4
    assert [a["id"] for a in state["alerts"]] == [alert["id"]]
    with store.engine.begin() as conn:
        from noam.api.replays import reveals_table

        shown = conn.execute(reveals_table.select().where(reveals_table.c.kind == "intraday"))
        assert len(shown.all()) == 78
    state = store.next(_id())  # the next day opens in 5 minutes again
    assert state["intraday"]["session"] == CAL.session_offset(last, 2).isoformat()


def test_advance_stops_on_the_crossing_then_asks_for_a_decision(store: FakeStore) -> None:
    _open_day(store, 20.10)  # threshold 20.11: high of the 7th candle (10:00)
    store.next(_id())
    state = store.advance(_id())
    intraday = state["intraday"]
    assert len(intraday["bars"]) == 7 and intraday["awaiting_decision"] is True
    [crossing] = intraday["crossings"]
    assert crossing["direction"] == "up" and crossing["time"] == intraday["bars"][6]["time"]
    assert crossing["threshold"] == pytest.approx(20.11)
    assert state["alerts"] == []  # triggered
    for move in (store.next, store.advance):
        with pytest.raises(ReplayConflict):
            move(_id())
    state = store.decide(_id(), {"kind": "entry"})  # « j'entre ici »
    decision = state["intraday"]["decision"]
    assert decision["time"] == crossing["time"] and decision["price"] == pytest.approx(20.11)
    assert decision["stop"] == pytest.approx(19.95)  # low of the day up to that candle
    state = store.advance(_id())  # closes it: nothing more in 5 minutes, its daily bar
    assert state["intraday"] is None and state["revealed"] == 2
    assert store.next(_id())["intraday"] is None  # no alert armed any more


def test_a_resistance_is_never_crossed_before_0935(store: FakeStore) -> None:
    _open_day(store, 15.0)  # under every candle: the 09:30 one is skipped
    store.next(_id())
    intraday = store.advance(_id())["intraday"]
    assert len(intraday["bars"]) == 2
    assert intraday["crossings"][0]["time"] == intraday["bars"][1]["time"]
    state = store.decide(_id(), {"kind": "no_entry", "reason": "gap_too_large"})
    assert state["intraday"]["decision"]["reason"] == "gap_too_large"


def test_an_oblique_line_is_watched_at_its_value_of_the_day(store: FakeStore) -> None:
    state = store.next(_id())
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    line = _line(CAL.previous_session(last), last, level=20.0)
    line["end"]["price"] = 20.05  # +0.05 a session: 20.10 tomorrow
    state = store.add_mark(_id(), {"kind": "resistance", "line": line})
    assert state["alerts"][0]["level"] == pytest.approx(20.10)


def test_the_low_of_the_consolidation_signals_its_break(store: FakeStore) -> None:
    last = _open_day(store, 30.0)
    low = _line(CAL.previous_session(last), last, "support", "consolidation_low", level=19.97)
    store.add_mark(_id(), {"kind": "support", "line": low})
    wider = _line(CAL.previous_session(last), last, "support", "wider", level=10.0)
    state = store.add_mark(_id(), {"kind": "support", "line": wider})
    assert sorted(a["direction"] for a in state["alerts"]) == ["down", "up"]
    store.next(_id())
    state = store.advance(_id())  # broken at 09:30 already: a support is watched from the open
    intraday = state["intraday"]
    assert len(intraday["bars"]) == 1 and intraday["awaiting_decision"] is False
    assert intraday["crossings"][0]["direction"] == "down"
    assert [a["direction"] for a in state["alerts"]] == ["up"]
    up = state["alerts"][0]["id"]
    state = store.disarm(_id(), up)  # the owner disarms the resistance, the line stays
    assert state["alerts"] == [] and any(m["kind"] == "resistance" for m in state["marks"])
    state = store.advance(_id())  # nothing armed: to the end of the session
    assert state["intraday"] is None and state["revealed"] == 2
    assert store.next(_id())["intraday"] is None


def test_a_new_resistance_replaces_the_old_one_and_its_alert(store: FakeStore) -> None:
    _open_day(store, 30.0)
    store.next(_id())
    store.advance(_id())  # a day without crossing
    state = store.state(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    state = store.add_mark(
        _id(), {"kind": "resistance", "line": _line(CAL.previous_session(last), last, level=25.0)}
    )
    assert [m["kind"] for m in state["marks"]] == ["resistance"]
    [alert] = state["alerts"]
    assert alert["level"] == pytest.approx(25.0)
    state = store.delete_mark(_id(), state["marks"][0]["id"])
    assert state["alerts"] == []
    with store.engine.begin() as conn:
        from noam.api.replays import alerts_table

        ended = [r.ended for r in conn.execute(alerts_table.select().order_by(alerts_table.c.id))]
    assert ended == ["replaced", "deleted"]


def test_bar_by_bar_to_the_end_closes_the_session(store: FakeStore) -> None:
    _open_day(store, 30.0)
    store.next(_id())
    for n in range(1, 79):
        state = store.next(_id())
        assert len(state["intraday"]["bars"]) == n
    state = store.next(_id())
    assert state["intraday"] is None and state["revealed"] == 2


def test_decision_refusals(store: FakeStore) -> None:
    with pytest.raises(ReplayRefused):  # no 5-minute session open
        store.decide(_id(), {"kind": "no_entry"})
    last = _open_day(store, 30.0)
    store.next(_id())
    with pytest.raises(ReplayConflict):  # a stale count of 5-minute candles moves nothing
        store.next(_id(), intraday_revealed=5)
    bars = store.next(_id())["intraday"]["bars"]
    later = CAL.session_open(CAL.next_session(last)) + timedelta(minutes=5)
    for body in (
        {"kind": "entry", "time": later.strftime("%Y-%m-%dT%H:%M:%SZ"), "price": 20.0},
        {"kind": "entry", "time": bars[0]["time"], "price": 25.0},
        {"kind": "entry", "time": bars[0]["time"], "price": 20.0, "stop": 20.5},
        {"kind": "entry"},  # without a crossing, « here » needs a candle and a price
        {"kind": "no_entry", "reason": "bored"},
    ):
        with pytest.raises(ReplayRefused):
            store.decide(_id(), body)


def test_mark_refusals(store: FakeStore) -> None:
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    before = CAL.previous_session(last)
    after = CAL.next_session(last)
    close = state["daily"][-1]["close"]
    refused: list[dict[str, Any]] = [
        {"kind": "resistance"},
        {"kind": "resistance", "line": _line(before, after)},
        {"kind": "resistance", "line": _line(before, last, "support", "wider")},
        {"kind": "setup_ready", "line": _line(before, last)},  # a judgment, without line
        {"kind": "support", "line": _line(before, last, "support")},
        {"kind": "support", "line": _line(before, last, "support", "deep")},
        {"kind": "missed", "session": before},
        {"kind": "anticipation"},
        {"kind": "anticipation", "stop": close},
        {"kind": "consolidation_start", "session": after},
        {"kind": "note", "stop": 1.0},
    ]
    for body in refused:
        with pytest.raises(ReplayRefused):
            store.add_mark(_id(), body)
    assert store.state(_id())["marks"] == []
    with pytest.raises(ReplayConflict):  # nothing open to advance in
        store.advance(_id())


def test_anticipation_and_supports_replace_at_the_same_session(store: FakeStore) -> None:
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    before = CAL.previous_session(last)
    close = state["daily"][-1]["close"]
    store.add_mark(_id(), {"kind": "anticipation", "stop": close - 1})
    state = store.add_mark(_id(), {"kind": "anticipation", "stop": close - 0.5})
    assert [m["stop"] for m in state["marks"]] == [round(close - 0.5, 6)]
    assert state["marks"][0]["entry"] == "next_open"
    store.add_mark(_id(), {"kind": "support", "line": _line(before, last, "support", "wider")})
    state = store.next(_id())  # an anticipation, a wider support: no 5-minute session
    assert state["intraday"] is None and state["revealed"] == 2
    low = _line(before, last, "support", "consolidation_low", level=5.0)
    store.add_mark(_id(), {"kind": "support", "line": low})
    state = store.add_mark(_id(), {"kind": "support", "line": low})
    roles = sorted(m["line"]["role"] for m in state["marks"] if m["kind"] == "support")
    assert roles == ["consolidation_low", "wider"]
    assert len(state["alerts"]) == 1  # the low of the consolidation, the last one drawn


def test_a_deleted_mark_is_kept_and_list_shows_progress(store: FakeStore) -> None:
    store.next(_id())
    state = store.add_mark(_id(), {"kind": "note", "comment": "base propre"})
    state = store.delete_mark(_id(), state["marks"][0]["id"])
    assert state["marks"] == []
    with store.engine.begin() as conn:
        from noam.api.replays import marks_table

        kept = conn.execute(marks_table.select()).all()
    assert len(kept) == 1 and kept[0].ended == "deleted"
    [item] = store.list()
    assert item["status"] == "started" and item["revealed"] == 1 and item["sessions"] == rp.WINDOW


def test_a_trial_is_set_aside_and_replaced(store: FakeStore) -> None:
    store.next(_id())
    row = {"instrument_id": "I2", "ticker": "XYZ", "session": date(2019, 6, 14), "sa_d1": 1.0}
    other = rp.window_of(row, CAL)
    assert store.replace_trials({_id(): other}, "candidates_v3", rp.REPLACEMENT_SEED) == [
        (_id(), other.id)
    ]
    assert store.replace_trials({_id(): other}, "candidates_v3", 1) == []  # done once
    assert [i["id"] for i in store.list()] == [other.id]
    state = store.state(_id())  # kept as it was, read only
    assert state["trial"] is True and state["revealed"] == 1
    with pytest.raises(ReplayRefused):
        store.add_mark(_id(), {"kind": "note", "comment": "x"})
    with pytest.raises(ReplayConflict):
        store.next(_id())


def test_alert_thresholds_pass_the_line_by_one_tick() -> None:
    assert rp.alert_threshold(10.0, "up") == pytest.approx(10.01)
    assert rp.alert_threshold(10.123, "up") == pytest.approx(10.14)
    assert rp.alert_threshold(0.5, "up") == pytest.approx(0.5001)
    assert rp.alert_threshold(10.0, "down") == pytest.approx(9.99)
    bar = {"open": 10.0, "high": 10.01, "low": 9.98}
    assert not rp.crosses(bar, "up", 10.01, 0) and rp.crosses(bar, "up", 10.01, 5)
    assert not rp.crosses(bar, "up", 10.02, 5)
    assert rp.crosses(bar, "down", 9.99, 0)
    assert rp.entry_at({"open": 10.05}, 10.01) == pytest.approx(10.05)


def test_anchors_need_twenty_sessions_out_of_the_funnel() -> None:
    days = CAL.sessions_in_range(date(2019, 1, 2), date(2019, 6, 28))
    present = days[:5] + days[30:35] + days[40:42]  # back after 24, then after 4 sessions
    rows = pl.DataFrame(
        {
            "session": present,
            "instrument_id": ["I1"] * len(present),
            "ticker": ["ABC"] * len(present),
            "sa_d1": [1.0] * len(present),
        }
    )
    found = rp.anchors(rows, CAL).get_column("session").to_list()
    assert found == [days[0], days[30]]


def test_line_level_by_session() -> None:
    a, b = date(2019, 3, 1), date(2019, 3, 8)  # five sessions apart
    assert rp.line_level(CAL, (a, 10.0), (b, 15.0), CAL.next_session(b)) == pytest.approx(16.0)
    assert rp.line_level(CAL, (a, 10.0), (b, 15.0), a) == pytest.approx(10.0)


def _entries(year: int, n: int) -> pl.DataFrame:
    """n stocks entering the funnel in `year`, each for 3 sessions; the odd ones in a good SA."""
    days = CAL.sessions_in_range(date(year, 3, 1), date(year, 9, 30))
    rows: list[dict[str, Any]] = []
    for i in range(n):
        for d in days[i % 60 : i % 60 + 3]:
            rows.append(
                {
                    "session": d,
                    "instrument_id": f"I{year}{i:03d}",
                    "ticker": f"T{i}",
                    "sa_d1": 1.5 if i % 2 else 0.5,
                }
            )
    return pl.DataFrame(rows)


def test_the_draw_is_balanced_once_per_stock_without_split_and_repeatable() -> None:
    frame = pl.concat([_entries(y, 40) for y in (2019, 2020)])
    split = {"I2019001", "I2019003", "I2019005"}

    def draw(seed: int) -> list[rp.Window]:
        return rp.draw_windows(
            frame,
            CAL,
            date(2018, 1, 1),
            date(2022, 12, 31),
            lambda w: w.instrument_id in split,
            seed,
            years=(2019, 2020),
            per_year=6,
        )

    drawn = draw(1)
    assert drawn == draw(1) and drawn != draw(2)
    assert len(drawn) == 12 and len({w.instrument_id for w in drawn}) == 12
    assert not split & {w.instrument_id for w in drawn}
    for year in (2019, 2020):
        mine = [w for w in drawn if w.anchor.year == year]
        assert sum(1 for w in mine if (w.sa or 0) >= 1) == 3
    w = drawn[0]
    window = CAL.sessions_in_range(w.window_start, w.window_end)
    assert len(window) == rp.WINDOW and window.index(w.anchor) == rp.LEAD
    assert len(CAL.sessions_in_range(w.context_start, w.window_start)) == rp.CONTEXT + 1


def test_a_year_short_of_windows_is_an_error() -> None:
    with pytest.raises(rp.ReplayError):
        rp.draw_windows(
            _entries(2019, 4),
            CAL,
            date(2018, 1, 1),
            date(2022, 12, 31),
            lambda w: False,
            years=(2019,),
            per_year=6,
        )


def test_the_time_of_an_entry_is_an_instant(store: FakeStore) -> None:
    last = _open_day(store, 30.0)
    store.next(_id())
    store.next(_id())
    open_ = CAL.session_open(CAL.next_session(last))  # as the application writes it
    state = store.decide(_id(), {"kind": "entry", "time": open_, "price": 20.0})
    assert state["intraday"]["decision"]["time"] == open_.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_id_of_a_replay_tells_nothing_of_its_window() -> None:
    w = _window()
    assert w.id.startswith("r") and len(w.id) == 11
    assert str(w.anchor.year) not in w.id and w.ticker not in w.id


def test_replacements_keep_the_year_and_the_half_of_sa() -> None:
    frame = pl.concat([_entries(y, 40) for y in (2019, 2020)])
    used = {f"I2019{i:03d}" for i in range(0, 40, 2)}  # every low SA stock of 2019 but none
    avoid = {"I2019001": [date(2019, 6, 3)]}

    def draw(seed: int) -> list[rp.Window]:
        return rp.draw_replacements(
            frame,
            CAL,
            date(2018, 1, 1),
            date(2022, 12, 31),
            lambda w: w.instrument_id == "I2019003",
            [(2019, True), (2020, False)],
            used,
            avoid,
            seed,
        )

    drawn = draw(7)
    assert drawn == draw(7)
    good, low = drawn
    assert good.anchor.year == 2019 and (good.sa or 0) >= 1
    assert low.anchor.year == 2020 and (low.sa or 0) < 1
    assert good.instrument_id not in used | {"I2019003"}
    for seed in range(20):  # the stock whose chart to confirm would be shown is never drawn
        assert all(w.instrument_id != "I2019001" for w in draw(seed))
    with pytest.raises(rp.ReplayError):  # no low SA stock left in 2019
        rp.draw_replacements(
            frame,
            CAL,
            date(2018, 1, 1),
            date(2022, 12, 31),
            lambda w: False,
            [(2019, False)],
            used,
            {},
            1,
        )


def test_a_support_alone_opens_nothing_and_its_break_shows_on_the_daily_candle(
    store: FakeStore,
) -> None:
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    low = _line(CAL.previous_session(last), last, "support", "consolidation_low", level=5.0)
    store.add_mark(_id(), {"kind": "support", "line": low})
    state = store.next(_id())  # no resistance armed: the daily candle, no 5 minutes
    assert state["intraday"] is None and state["revealed"] == 2
    assert state["crossings"] == [] and len(state["alerts"]) == 1
    last = date.fromisoformat(state["daily"][-1]["time"])
    level = state["daily"][-1]["high"]  # the next low (rising by 0.10 a session) is under it
    low = _line(CAL.previous_session(last), last, "support", "consolidation_low", level=level)
    store.add_mark(_id(), {"kind": "support", "line": low})
    state = store.next(_id())
    assert state["intraday"] is None and state["revealed"] == 3
    [crossing] = state["crossings"]
    assert crossing["direction"] == "down" and crossing["time"] is None
    assert crossing["threshold"] == pytest.approx(round(level - 0.01, 2))
    assert state["alerts"] == []
    assert store.next(_id())["crossings"] == []  # shown on its session only
