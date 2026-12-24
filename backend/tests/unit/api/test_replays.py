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


def _line(a: date, b: date, kind: str = "resistance", role: str | None = None) -> dict[str, Any]:
    return {
        "kind": kind,
        "role": role,
        "start": {"date": a, "price": 15.0, "snapped": True},
        "end": {"date": b, "price": 15.0, "snapped": False},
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


def test_setup_ready_opens_the_next_session_empty_then_bar_by_bar(store: FakeStore) -> None:
    store.next(_id())
    store.next(_id())
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    first = date.fromisoformat(state["daily"][0]["time"])
    state = store.add_mark(_id(), {"kind": "setup_ready", "line": _line(first, last)})
    mark = state["marks"][-1]
    assert mark["kind"] == "setup_ready" and mark["position"] == 3
    assert mark["line"]["start"]["snapped"] is True
    state = store.next(_id())
    intraday = state["intraday"]
    assert intraday["session"] == CAL.next_session(last).isoformat()
    assert intraday["bars"] == [] and intraday["slots"] == 78
    assert intraday["line_level"] == pytest.approx(15.0)
    assert state["revealed"] == 3  # its daily bar is not shown
    with pytest.raises(ReplayRefused):  # no mark but a note while it is open
        store.add_mark(_id(), {"kind": "missed"})
    for n in range(1, 4):
        state = store.next(_id())
        assert len(state["intraday"]["bars"]) == n
    bars = state["intraday"]["bars"]
    state = store.decide(_id(), {"kind": "entry", "time": bars[1]["time"], "price": 20.01})
    decision = state["intraday"]["decision"]
    assert decision["stop"] == round(min(b["low"] for b in bars[:2]), 2)
    assert decision["revealed"] == 3
    state = store.next(_id())  # closes it, nothing more in 5 minutes, its daily bar revealed
    assert state["intraday"] is None and state["revealed"] == 4
    with pytest.raises(ReplayConflict):  # the setup mark has its 5-minute session
        store.delete_mark(_id(), mark["id"])


def test_the_end_of_an_undecided_session_is_a_conflict(store: FakeStore) -> None:
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    store.add_mark(_id(), {"kind": "setup_ready", "line": _line(CAL.previous_session(last), last)})
    store.next(_id())
    for _ in range(78):
        store.next(_id())
    with pytest.raises(ReplayConflict):
        store.next(_id())
    state = store.decide(_id(), {"kind": "no_entry", "reason": "low_rvol"})
    assert state["intraday"]["decision"]["reason"] == "low_rvol"
    assert store.next(_id())["intraday"] is None


def test_decision_refusals(store: FakeStore) -> None:
    with pytest.raises(ReplayRefused):  # no 5-minute session open
        store.decide(_id(), {"kind": "no_entry"})
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    store.add_mark(_id(), {"kind": "setup_ready", "line": _line(CAL.previous_session(last), last)})
    store.next(_id())
    bars = store.next(_id())["intraday"]["bars"]
    later = CAL.session_open(CAL.next_session(last)) + timedelta(minutes=5)
    for body in (
        {"kind": "entry", "time": later.strftime("%Y-%m-%dT%H:%M:%SZ"), "price": 20.0},
        {"kind": "entry", "time": bars[0]["time"], "price": 25.0},
        {"kind": "entry", "time": bars[0]["time"], "price": 20.0, "stop": 20.5},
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
        {"kind": "setup_ready"},
        {"kind": "setup_ready", "line": _line(before, after)},
        {"kind": "setup_ready", "line": _line(before, last, "support", "wider")},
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


def test_anticipation_and_supports_replace_at_the_same_session(store: FakeStore) -> None:
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    before = CAL.previous_session(last)
    close = state["daily"][-1]["close"]
    store.add_mark(_id(), {"kind": "anticipation", "stop": close - 1})
    state = store.add_mark(_id(), {"kind": "anticipation", "stop": close - 0.5})
    assert [m["stop"] for m in state["marks"]] == [round(close - 0.5, 6)]
    assert state["marks"][0]["entry"] == "next_open"
    low = _line(before, last, "support", "consolidation_low")
    store.add_mark(_id(), {"kind": "support", "line": low})
    store.add_mark(_id(), {"kind": "support", "line": _line(before, last, "support", "wider")})
    state = store.add_mark(_id(), {"kind": "support", "line": low})
    roles = sorted(m["line"]["role"] for m in state["marks"] if m["kind"] == "support")
    assert roles == ["consolidation_low", "wider"]
    state = store.next(_id())  # an anticipation opens no 5-minute session
    assert state["intraday"] is None and state["revealed"] == 2
    later = date.fromisoformat(state["daily"][-1]["time"])
    state = store.add_mark(
        _id(), {"kind": "support", "line": _line(before, later, "support", "wider")}
    )
    assert sum(1 for m in state["marks"] if m["kind"] == "support") == 3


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
    state = store.next(_id())
    last = date.fromisoformat(state["daily"][-1]["time"])
    store.add_mark(_id(), {"kind": "setup_ready", "line": _line(CAL.previous_session(last), last)})
    store.next(_id())
    store.next(_id())
    open_ = CAL.session_open(CAL.next_session(last))  # as the application writes it
    state = store.decide(_id(), {"kind": "entry", "time": open_, "price": 20.0})
    assert state["intraday"]["decision"]["time"] == open_.strftime("%Y-%m-%dT%H:%M:%SZ")


def test_the_id_of_a_replay_tells_nothing_of_its_window() -> None:
    w = _window()
    assert w.id.startswith("r") and len(w.id) == 11
    assert str(w.anchor.year) not in w.id and w.ticker not in w.id
