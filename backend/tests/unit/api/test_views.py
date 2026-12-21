"""Market, instrument and data views of the API on a synthetic DATA_ROOT (ADR 0020).

The pass A output is a real one: the engine runs on the small market of the features
tests, then the views only read what it wrote.
"""

from __future__ import annotations

import math
import shutil
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import polars as pl
import pytest
from fastapi.testclient import TestClient

from fixtures.features_factory import bars, sessions, write_market
from noam.api import schemas as s
from noam.api.app import ApiConfig, create_app
from noam.api.data_status import DataViews
from noam.api.market import MarketViews, strategy_view
from noam.core.calendar import xnys
from noam.core.clock import FixedClock
from noam.data.events.macro import repo_macro_calendar
from noam.engine.funnel import compile_plan
from noam.engine.pass_a import run_pass_a
from noam.research.periods import check_run_period
from noam.research.registry import default_db_url
from noam.settings import REPO_ROOT
from noam.strategy.validate import load_strategy

NOAM = "noam_breakout_long"
COUNT = 300
DAYS = sessions(COUNT)
SPLIT = date(2024, 6, 3)  # LEAD: 2:1, prices before it halved by the adjustment
MINUTE_DAYS = (DAYS[-2], DAYS[-1])
START, END = date(2024, 9, 3), date(2024, 12, 31)
CLOCK = FixedClock(datetime(2026, 12, 14, 10, 0, tzinfo=UTC))
REPORT = """Rapport d'intégrité NOAM — 2026-12-12 11:10

[minute] période 2017-01-03 → 2026-12-11
  manquants : 2 2018-03-01, 2018-03-02
  taille différente : 0
  fichiers .part restants : 0

RÉSULTAT : PROBLÈMES À CORRIGER
"""


def _reference(root: Path) -> None:
    ref = root / "base" / "reference"
    names = ["LEAD", *[f"S{i:02d}" for i in range(12)], "ETF"]
    last = {"S11": DAYS[200]}
    pl.DataFrame(
        {
            "instrument_id": names,
            "first_ticker": ["OLD1" if n == "S01" else n for n in names],
            "last_ticker": names,
            "name": [f"{n} Holdings" if n != "LEAD" else "Leader Corp" for n in names],
            "type": ["ETF" if n == "ETF" else "CS" for n in names],
            "cik": ["0000000001"] * len(names),
            "first_session": [DAYS[0]] * len(names),
            "last_session": [last.get(n, DAYS[-1]) for n in names],
            "list_date": [date(2010, 1, 4)] * len(names),
            "sic": ["3674"] * len(names),
            "sic_description": ["Semiconductors"] * len(names),
        }
    ).write_parquet(ref / "instruments.parquet")
    rows: list[dict[str, Any]] = []
    for n in names:
        if n == "S01":
            rows.append(_listing(n, "OLD1", DAYS[0], DAYS[99]))
            rows.append(_listing(n, n, DAYS[100], DAYS[-1]))
        else:
            rows.append(_listing(n, n, DAYS[0], last.get(n, DAYS[-1])))
    pl.DataFrame(rows).write_parquet(ref / "listings.parquet")
    pl.DataFrame(
        {
            "ticker": ["LEAD", "S03"],
            "instrument_id": ["LEAD", None],
            "session": [SPLIT, None],
            "split_from": [1.0, 1.0],
            "split_to": [2.0, 3.0],
            "ratio": [2.0, 3.0],
            "applied": [True, False],
        },
        schema_overrides={"session": pl.Date},
    ).write_parquet(ref / "splits.parquet")
    pl.DataFrame(
        {
            "instrument_id": ["LEAD", "S00"],
            "ticker": ["LEAD", "S00"],
            "session": [date(2024, 11, 20), date(2025, 2, 3)],
            "prev_session": [date(2024, 11, 19), date(2025, 1, 31)],
            "excluded_sessions": [0, 5],
        }
    ).write_parquet(ref / "split_jumps.parquet")


def _listing(iid: str, ticker: str, first: date, last: date) -> dict[str, Any]:
    exchange = "ARCX" if iid == "ETF" else "XNAS"
    return {
        "instrument_id": iid,
        "ticker": ticker,
        "first_session": first,
        "last_session": last,
        "exchange": exchange,
    }


def _split_lead(root: Path) -> None:
    """LEAD traded at twice its adjusted price before the split (F = 0.5)."""
    for path in sorted((root / "base" / "daily_adj").glob("year=*/part.parquet")):
        rows = pl.read_parquet(path)
        factor = (
            pl.when((pl.col("instrument_id") == "LEAD") & (pl.col("session") < SPLIT))
            .then(0.5)
            .otherwise(pl.col("adj_factor"))
        )
        rows.with_columns(factor.alias("adj_factor")).with_columns(
            (pl.col("close") / pl.col("adj_factor")).alias("close_raw")
        ).write_parquet(path)


def _minute(root: Path) -> None:
    for day in MINUTE_DAYS:
        open_ns = int(datetime(day.year, day.month, day.day, 14, 30, tzinfo=UTC).timestamp())
        ts = [datetime.fromtimestamp(open_ns + 60 * i, UTC) for i in range(390)]
        price = [50.0 + 0.01 * i for i in range(390)]
        frame = pl.DataFrame(
            {
                "ticker": ["LEAD"] * 390,
                "ts": ts,
                "open": price,
                # the bad tick of 14:35 on the last session (corrected below)
                "high": [
                    99.0 if day == MINUTE_DAYS[-1] and i == 5 else p + 0.05
                    for i, p in enumerate(price)
                ],
                "low": [p - 0.05 for p in price],
                "close": price,
                "volume": [1000.0] * 390,
                "transactions": [10] * 390,
                "is_close_bar": [False] * 389 + [True],
            },
            schema_overrides={"ts": pl.Datetime("ns", "UTC")},
        )
        part = root / "base" / "minute" / f"date={day.isoformat()}" / "part.parquet"
        part.parent.mkdir(parents=True, exist_ok=True)
        frame.write_parquet(part)
    day = MINUTE_DAYS[-1]
    bad = datetime(day.year, day.month, day.day, 14, 35, tzinfo=UTC)
    corrections = root / "base" / "quality" / "minute_corrections" / f"year={day.year}"
    corrections.mkdir(parents=True, exist_ok=True)
    pl.DataFrame(
        {
            "session": [day, day],
            "ticker": ["LEAD", "LEAD"],
            "ts": [bad, bad.replace(minute=40)],
            "instrument_id": ["LEAD", "LEAD"],
            "field": ["high", "bar"],
            "raw": [99.0, 50.1],
            "corrected": [50.1, None],
            "rule": ["bad_tick", "incident:x1"],
            "threshold": [0.05, None],
        },
        schema_overrides={"ts": pl.Datetime("ns", "UTC"), "corrected": pl.Float64},
    ).write_parquet(corrections / "part.parquet")


def _events(root: Path) -> None:
    events = root / "events"
    events.mkdir(parents=True, exist_ok=True)
    shutil.copy(repo_macro_calendar(), events / "macro_calendar.csv")
    pl.DataFrame(
        {
            "instrument_id": ["LEAD", "LEAD", "S00"],
            "session": [date(2024, 8, 1), date(2025, 1, 30), date(2024, 10, 30)],
            "form": ["8-K", "8-K", "10-Q"],
            "timing": ["after_close", "after_close", "before_open"],
        }
    ).write_parquet(events / "earnings_v2.parquet")
    logs = root / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "rapport_integrite_20261212_111051.txt").write_text(REPORT, encoding="utf-8")


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    """(DATA_ROOT, strategies root) with a pass A output of the reference strategy."""
    base = tmp_path_factory.mktemp("views")
    root, strategies = base / "data", base / "strategies"
    shutil.copytree(REPO_ROOT / "strategies" / NOAM, strategies / NOAM)
    write_market(root, COUNT)
    market = root / "base" / "market"
    proxies = [
        bars(name, [level * math.exp(drift * i) for i in range(COUNT)])
        .with_columns(pl.lit(name).alias("ticker"))
        .drop("in_universe")
        for name, level, drift in (("SPY", 400.0, 0.0005), ("QQQ", 300, 0.0006), ("IWM", 200, 0))
    ]
    pl.concat(proxies).write_parquet(market / "proxies.parquet")
    proxies[0].select(
        "session",
        pl.lit(15.0).alias("open"),
        pl.lit(16.0).alias("high"),
        pl.lit(14.0).alias("low"),
        pl.lit(15.0).alias("close"),
    ).write_parquet(market / "vix.parquet")
    _split_lead(root)
    _reference(root)
    _minute(root)
    _events(root)
    loaded = load_strategy(strategies / NOAM)
    assert loaded.strategy is not None, loaded.issues
    use = check_run_period(loaded.strategy.research.periods, START, END)
    calendar = xnys()
    run_pass_a(
        root, loaded, compile_plan(loaded.strategy), calendar, START, END, use, log=lambda _: None
    )
    return root, strategies


@pytest.fixture
def client(world: tuple[Path, Path]) -> Iterator[TestClient]:
    root, strategies = world
    config = ApiConfig(
        data_root=root, db_url=default_db_url(root), strategies_root=strategies, clock=CLOCK
    )
    with TestClient(create_app(config)) as c:
        yield c


# --- market ----------------------------------------------------------------------------------


def test_the_sessions_are_those_of_the_pass_a_output(client: TestClient) -> None:
    body = client.get("/market/sessions").json()
    s.MarketSessions.model_validate(body)
    assert body["strategy"]["id"] == NOAM
    assert body["strategy_current"] is True
    assert body["items"][0] == START.isoformat()
    assert body["items"][-1] == END.isoformat()
    assert client.get("/market/sessions", params={"strategy_id": "nope"}).status_code == 404


def test_a_session_shows_the_funnel_read_from_the_log(
    client: TestClient, world: tuple[Path, Path]
) -> None:
    day = END
    body = client.get(f"/market/sessions/{day.isoformat()}").json()
    s.MarketSession.model_validate(body)
    keys = [step["key"] for step in body["steps"]]
    assert keys == [
        "universe",
        "scans",
        "tendance",
        "momentum",
        "base",
        "impulsion",
        "consolidation",
        "tradable",
        "classement",
        "actionable",
    ]
    out = next((world[0] / "runs" / "funnel" / NOAM).iterdir())
    counts = (
        pl.read_parquet(out / "sessions.parquet")
        .filter(pl.col("session") == day)
        .row(0, named=True)
    )
    assert [step["count"] for step in body["steps"]] == [counts[k] for k in keys]
    assert body["steps"][0]["count"] == 13  # LEAD and S00 to S11; the ETF is not a member
    for step in body["steps"]:
        for gone in step["eliminated"]:
            assert gone["failed"], gone  # each eliminated stock says why
    regime = body["regime"]
    assert regime["kind"] == "situational_awareness"
    assert regime["vix"] == 15.0
    assert regime["vix_max"] == 20.0
    assert regime["conditions"] == 3
    assert regime["indices"] == ["SPY", "QQQ", "IWM"]
    assert regime["next_macro"]["rule"] == "HR-03"
    labels = [c["label"] for c in body["scan_contributions"]]
    assert labels[:2] == ["sc_w01", "sc_w02"]
    assert client.get("/market/sessions/2024-01-02").status_code == 404


def test_the_criteria_of_a_stock_carry_their_values(world: tuple[Path, Path]) -> None:
    """EXE-007: each criterion of an ACTIONNABLE stock is explained on its row of D-1."""
    root, strategies = world
    views = MarketViews(root, strategies)
    view, output = views.resolve(NOAM)
    explained = views._explain(view, output, ["LEAD"], END)  # pyright: ignore[reportPrivateUsage]
    values, results = explained["LEAD"]
    assert values["adr20"] is not None and values["adr20"] > 0
    assert values["ext50"] is not None
    assert set(results) == set(view.criteria)
    adr = results["MOM-003"]
    assert adr.status in {"VRAI", "FAUX"}
    assert dict(adr.pieces[0].values)["ADR20"] == pytest.approx(values["adr20"], rel=1e-3)


def test_sensitivity_counts_the_near_misses(client: TestClient, world: tuple[Path, Path]) -> None:
    body = client.get(f"/strategies/{NOAM}/sensitivity").json()
    s.FunnelSensitivity.model_validate(body)
    view = strategy_view(world[1], NOAM)
    assert {i["id"] for i in body["items"]} >= set(view.criteria)
    assert sum(i["sole_failure"] for i in body["items"]) == pytest.approx(
        1.0 if body["near_misses"] else 0.0, abs=1e-3
    )
    for item in body["items"]:
        assert item["actionable_median_relaxed"] >= body["actionable_median"]
        assert item["actionable_median_relaxed"] <= 300  # size of the ranking
    assert client.get("/strategies/nope/sensitivity").status_code == 404


# --- instruments -----------------------------------------------------------------------------


def test_search_by_symbol_old_symbol_or_name(client: TestClient) -> None:
    found = client.get("/instruments", params={"q": "s0"}).json()
    s.InstrumentList.model_validate(found)
    assert [i["symbol"] for i in found["items"]][:2] == ["S00", "S01"]
    old = client.get("/instruments", params={"q": "OLD1"}).json()["items"]
    assert [i["id"] for i in old] == ["S01"]
    named = client.get("/instruments", params={"q": "leader"}).json()["items"]
    assert [i["id"] for i in named] == ["LEAD"]
    delisted = client.get("/instruments", params={"q": "S11"}).json()["items"][0]
    assert delisted["delisted_at"] == DAYS[200].isoformat()


def test_the_card_of_an_instrument(client: TestClient) -> None:
    body = client.get("/instruments/LEAD").json()
    s.InstrumentDetail.model_validate(body)
    assert body["name"] == "Leader Corp"
    assert body["listed_before_data"] is True
    assert body["delisted_at"] is None
    assert body["sic"] == "3674 · Semiconductors"
    assert body["splits"] == [{"date": SPLIT.isoformat(), "ratio": "2:1", "factor": 2.0}]
    assert [e["date"] for e in body["earnings"]] == ["2024-08-01", "2025-01-30"]
    assert len(body["corrections"]) == 1  # the dropped bar has no corrected value
    fix = body["corrections"][0]
    assert (fix["field"], fix["raw"], fix["corrected"]) == ("high", 99.0, 50.1)
    assert fix["reason"] == "bad tick minute (D63)"
    assert body["dvol20"] is not None and body["dvol20"] > 0
    levels = {p["level"] for p in body["funnel"]}
    assert "universe" in levels
    assert body["funnel"][0]["from"] >= START.isoformat()
    s01 = client.get("/instruments/S01").json()
    assert [t["symbol"] for t in s01["tickers"]] == ["OLD1", "S01"]
    assert client.get("/instruments/NOPE").status_code == 404


def test_daily_bars_at_the_session_scale_or_adjusted(client: TestClient) -> None:
    session = client.get("/instruments/LEAD/bars", params={"tf": "1d"}).json()
    adjusted = client.get(
        "/instruments/LEAD/bars", params={"tf": "1d", "prices": "adjusted"}
    ).json()
    s.BarSeries.model_validate(session)
    assert len(session["bars"]) == COUNT
    first_s, first_a = session["bars"][0], adjusted["bars"][0]
    assert first_s["time"] == DAYS[0].isoformat()
    assert first_s["close"] == pytest.approx(2 * first_a["close"])  # before the 2:1 split
    assert first_s["volume"] == pytest.approx(first_a["volume"] / 2, rel=1e-6)
    assert session["bars"][-1]["close"] == pytest.approx(adjusted["bars"][-1]["close"])
    marked = [b["time"] for b in session["bars"] if b["corrected"]]
    assert marked == [MINUTE_DAYS[-1].isoformat()]


def test_intraday_bars_by_window_with_the_corrections_marked(client: TestClient) -> None:
    url = "/instruments/LEAD/bars"
    one = client.get(url, params={"tf": "1m"}).json()
    # the last session, without the closing auction bar and the bar dropped by D63
    assert len(one["bars"]) == 388
    assert one["bars"][0]["time"].startswith(MINUTE_DAYS[-1].isoformat())
    bad = next(b for b in one["bars"] if b["time"].endswith("T14:35:00Z"))
    assert bad["corrected"] is True
    assert bad["high"] == 50.1
    assert all(not b["time"].endswith("T14:40:00Z") for b in one["bars"])  # dropped bar
    # one raw scale only: the value before the correction is in the card (99.0)
    assert client.get(url, params={"tf": "1m", "prices": "raw"}).status_code == 422
    five = client.get(
        url, params={"tf": "5m", "from": MINUTE_DAYS[0].isoformat(), "sessions": 2}
    ).json()
    s.BarSeries.model_validate(five)
    assert len(five["bars"]) == 2 * 78
    assert sum(b["corrected"] for b in five["bars"]) == 1
    assert five["bars"][0]["volume"] == 5000


# --- data ------------------------------------------------------------------------------------


def test_the_state_of_data_root(client: TestClient) -> None:
    body = client.get("/data/status").json()
    s.DataStatus.model_validate(body)
    assert body["coverage"]["sessions"] == 2
    assert body["minute"]["bars"] == 2 * 390
    assert body["instruments"] == {"count": 14, "delisted_included": True}
    assert body["earnings"]["forms"] == ["10-Q", "8-K"]
    assert body["macro"]["count"] > 300
    assert body["integrity"]["ok"] is False
    assert body["integrity"]["problems"] == ["[minute] manquants : 2 2018-03-01, 2018-03-02"]
    year = body["quality"][0]
    assert year["year"] == MINUTE_DAYS[0].year
    assert year["bad_ticks_fixed"] == 2
    assert year["jumps_excluded"] == 1


def test_verify_writes_a_report_and_reads_it(world: tuple[Path, Path], tmp_path: Path) -> None:
    views = DataViews(world[0], CLOCK)

    class Result:
        ok = True
        text = "RÉSULTAT : OK"
        report_path = tmp_path / "rapport_integrite_20261214_110000.txt"

    def runner(*_: Any, **__: Any) -> Result:
        Result.report_path.write_text("[minute]\n  manquants : 0\n\nRÉSULTAT : OK", "utf-8")
        return Result()

    report = views.verify(runner)
    assert report["ok"] is True
    assert report["problems"] == []
    assert report["report"] == Result.report_path.name
