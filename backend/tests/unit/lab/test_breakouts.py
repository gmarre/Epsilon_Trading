"""Inventory of the breakouts (ADR 0108): classification, draw and the owner's confirmation."""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from noam.api.breakout_checks import SHOWN_SESSIONS, BreakoutCheckStore, CheckNotFound
from noam.core.calendar import xnys
from noam.features.store import bucket_of
from noam.lab import breakouts as bk
from noam.research.registry import default_db_url, open_engine

CAL = xnys()


class TickingClock:
    def __init__(self) -> None:
        self.at = datetime(2026, 12, 24, 9, 0, tzinfo=UTC)

    def now(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


def _store(root: Path, iid: str, closes: list[float], first: date, spike: int = -1) -> Path:
    """A feature store of one stock: open = close of the day before, volume constant but the
    session `spike` (x3), adjusted by a factor of 2 (a later split: nothing may change)."""
    days = CAL.sessions_in_range(first, CAL.session_offset(first, len(closes) - 1))
    opens = [closes[0], *closes[:-1]]
    vols = [1000.0] * len(closes)
    vols[spike] *= 3
    frame = pl.DataFrame(
        {
            "session": days,
            "instrument_id": [iid] * len(days),
            "ticker": ["ABC"] * len(days),
            "open": [2 * o for o in opens],
            "high": [2 * max(o, c) * 1.01 for o, c in zip(opens, closes, strict=True)],
            "low": [2 * min(o, c) * 0.99 for o, c in zip(opens, closes, strict=True)],
            "close": [2 * c for c in closes],
            "volume": [v / 2 for v in vols],
            "adj_factor": [2.0] * len(days),
        }
    )
    folder = root / "store"
    (folder / "buckets").mkdir(parents=True, exist_ok=True)
    frame.write_parquet(folder / "buckets" / f"bucket={bucket_of(iid):02d}.parquet")
    return folder


def _row(d: date, **values: object) -> dict[str, object]:
    base: dict[str, object] = {
        "session": d,
        "instrument_id": "I1",
        "ticker": "ABC",
        "noam_strict": True,
        "adr20": 2.0,
        "close_d1": 10.0,
        "pivot_body5": 10.0,
        "body5_to_imp": 0.4,
        "range5_to_imp": 0.5,
        "sa_0930": 1.0,
        "sa_0935": 1.0,
    }
    return base | values


def _bars(**values: object) -> dict[str, object]:
    base: dict[str, object] = {
        "high_d": 10.5,
        "close_d": 10.3,
        "pivot5_check": 10.0,
        "low_body5": 9.5,
        "rvol_d": 2.5,
    }
    return base | values


def _classified(**values: object) -> dict[str, object]:
    row = _row(date(2019, 3, 15)) | _bars()
    row |= values
    return bk.classify(pl.DataFrame([row])).row(0, named=True)


def test_definitions_are_nested_and_read_k_adr_volume_and_tightening() -> None:
    # pivot 10, ADR 2 % -> 1 ADR = 0.2: a close of 10.3 is 1.5 ADR above
    r = _classified()
    assert (r["def_A"], r["def_B"], r["def_C"], r["counter"]) == (True, True, True, None)
    r = _classified(rvol_d=1.6)
    assert (r["def_A"], r["def_B"], r["def_C"]) == (True, True, False)
    r = _classified(close_d=10.07)  # 0.35 ADR
    assert (r["def_A"], r["def_B"], r["def_C"]) == (True, False, False)
    r = _classified(body5_to_imp=0.9)  # no tightening
    assert (r["def_A"], r["counter"]) == (False, None)


def test_counter_examples_by_kind() -> None:
    assert _classified(close_d=9.9, high_d=10.1)["counter"] == "rejected"
    assert _classified(close_d=9.9, high_d=9.95)["counter"] == "short"
    assert _classified(close_d=9.4, high_d=10.1)["counter"] == "below"
    far = _classified(close_d=9.9, high_d=9.95, close_d1=9.0)  # pivot 5 ADR above D-1
    assert far["counter"] is None


def test_day_bars_read_the_bar_of_d_at_its_scale_and_nothing_later(tmp_path: Path) -> None:
    closes = [10.0] * 60 + [10.2, 10.1, 10.0, 9.9, 10.0, 10.5]
    first = date(2019, 1, 2)
    store = _store(tmp_path, "I1", closes, first, spike=len(closes) - 1)
    d = CAL.session_offset(first, len(closes) - 1)
    bars = bk.day_bars(store, ["I1"], first, d).filter(pl.col("session") == d).row(0, named=True)
    assert bars["close_d"] == pytest.approx(10.5)  # at the scale of D, not adjusted
    assert bars["pivot5_check"] == pytest.approx(10.2)  # highest body of the 5 before D
    assert bars["low_body5"] == pytest.approx(9.9)
    assert bars["rvol_d"] == pytest.approx(3.0)
    # the bars after D change nothing up to D
    longer = _store(tmp_path / "x", "I1", [*closes, 50.0, 1.0], first, spike=len(closes) - 1)
    again = bk.day_bars(longer, ["I1"], first, CAL.session_offset(d, 2))
    assert again.filter(pl.col("session") <= d).equals(bk.day_bars(store, ["I1"], first, d))


def _inventory(n_per: int) -> pl.DataFrame:
    """Rows of every stratum over five years, two stocks each, a month apart."""
    rows: list[dict[str, object]] = []
    kinds = {
        "C": {},
        "B": {"rvol_d": 1.6},
        "A": {"close_d": 10.07},
        "counter_rejected": {"close_d": 9.9, "high_d": 10.1},
        "counter_short": {"close_d": 9.9, "high_d": 9.95},
        "counter_below": {"close_d": 9.4},
    }
    i = 0
    for kind, values in kinds.items():
        for year in range(2018, 2023):
            for k in range(n_per):
                i += 1
                d = CAL.session_offset(CAL.next_session(date(year, 1, 1)), 30 * (k % 8))
                rows.append(_row(d, instrument_id=f"{kind}{k}") | _bars() | values)
    return bk.classify(pl.DataFrame(rows))


def test_draw_quotas_years_gaps_and_excluded_spans() -> None:
    rows = _inventory(n_per=30)
    excluded = [("C0", date(2017, 1, 1), date(2023, 1, 1))]
    s = bk.draw_sample(rows, CAL, excluded)
    strata = ("A", "B", "C", "counter_rejected", "counter_short", "counter_below")
    assert dict(s.group_by("stratum").len().iter_rows()) == dict.fromkeys(strata, 50)
    assert set(s.group_by("year").len()["len"].to_list()) == {60}
    assert "C0" not in s["instrument_id"].to_list()
    assert max(s.group_by("instrument_id").len()["len"].to_list()) <= bk.MAX_PER_STOCK
    for _, part in s.group_by("instrument_id"):
        days = sorted(part["session"].to_list())
        for a, b in itertools.pairwise(days):
            assert len(CAL.sessions_in_range(a, b)) > bk.MIN_GAP_SESSIONS + 1
    assert s["shown"].to_list() == list(range(300))
    assert s.select("instrument_id", "session").equals(
        bk.draw_sample(rows, CAL, excluded).select("instrument_id", "session")
    )


def test_a_short_stratum_is_filled_from_other_years() -> None:
    rows = _inventory(n_per=30).filter(
        ~((pl.col("year") == 2022) & pl.col("def_C"))  # no C in 2022
    )
    s = bk.draw_sample(rows, CAL)
    assert s.filter(pl.col("stratum") == "C").height == 50


def test_the_check_shows_bars_up_to_d_hides_the_stratum_and_keeps_answers(
    tmp_path: Path,
) -> None:
    closes = [10.0 + 0.01 * i for i in range(120)]
    first = date(2019, 1, 2)
    store = _store(tmp_path, "I1", closes, first)
    d = CAL.session_offset(first, 100)
    sample = pl.DataFrame(
        [{"session": d, "instrument_id": "I1", "ticker": "ABC", "stratum": "C", "shown": 0}]
    )
    engine = open_engine(default_db_url(tmp_path))
    checks = BreakoutCheckStore(engine, TickingClock(), CAL, lambda n: store)
    assert checks.add_sample(sample, "candidates_v3", bk.SEED) == 1
    assert checks.add_sample(sample, "candidates_v3", bk.SEED) == 0
    [item] = checks.list()
    assert set(item) == {"id", "ticker", "session", "verdict"}  # never the stratum
    state = checks.state(item["id"])
    assert len(state["bars"]) == SHOWN_SESSIONS
    assert state["bars"][-1]["time"] == d.isoformat()
    assert state["bars"][-1]["close"] == pytest.approx(closes[100])  # at the scale of D
    assert state["consolidation_last"] == CAL.previous_session(d)
    assert "stratum" not in state
    checks.set_verdict(item["id"], "yes", " nette ")
    state = checks.set_verdict(item["id"], "unsure", None)
    assert (state["verdict"], state["note"]) == ("unsure", None)
    with engine.begin() as conn:
        rows = conn.exec_driver_sql(
            "select verdict, note, ended_at is not null from breakout_verdicts order by id"
        ).all()
    assert [tuple(r) for r in rows] == [("yes", "nette", 1), ("unsure", None, 0)]
    with pytest.raises(CheckNotFound):
        checks.state("c0000000000")
