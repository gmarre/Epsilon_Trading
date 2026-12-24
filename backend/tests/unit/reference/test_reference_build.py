from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from fixtures.reference_factory import YEARS, build_reference_fixture
from noam.data.base.daily_compare import xnys_sessions
from noam.data.reference.attribution import attribute, switch_boundaries
from noam.data.reference.build import (
    BuildResult,
    build_reference,
    daily_adj_partition,
    reference_dir,
    universe,
)
from noam.data.reference.classify import is_test_symbol, security_class, spac_name
from noam.data.reference.identity import assign_instruments, smooth_transient
from noam.data.reference.report import render_build_report
from noam.data.reference.snapshots import SNAPSHOT_COLUMNS, load_snapshots
from noam.data.reference.splits import adjustment_faults
from noam.data.reference.successors import same_name

LOG = logging.getLogger("test")


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, BuildResult]:
    root = tmp_path_factory.mktemp("ref")
    build_reference_fixture(root)
    return root, build_reference(root, YEARS, log=LOG)


def members(root: Path, session: date) -> dict[str, str]:
    """ticker -> instrument_id of the universe at a session."""
    return dict(universe(root, session).select("ticker", "instrument_id").iter_rows())


def test_classification_rules() -> None:
    assert [security_class(t) for t in ("CS", "OS", "ADRC", "NYRS", "GDR")] == [
        "common",
        "common",
        "adr",
        "adr",
        "adr",
    ]
    assert [security_class(t) for t in ("ETF", "WARRANT", "PFD", None)] == [
        "other",
        "other",
        "other",
        "unknown",
    ]
    for ticker in ("ATEST.G", "ATEST", "NTEST.G", "ZXZZT", "ZVZZT", "ZXIET", "ZXYZ.A", "CTEST.A"):
        assert is_test_symbol(ticker), ticker
    for ticker in ("IBO", "AAPL", "ZTS", "ATESTX", "TEST"):
        assert not is_test_symbol(ticker), ticker
    assert spac_name("Churchill Capital Corp IV")
    assert spac_name("Diamond Eagle Acquisition Corp. Class A Common Stock")
    assert not spac_name("Lucid Group, Inc. Common Stock")
    assert not spac_name("Apple Inc.")


def test_identity_follows_figi_and_splits_reused_symbols(tmp_path: Path) -> None:
    layout = build_reference_fixture(tmp_path)
    snaps = assign_instruments(load_snapshots(layout))
    ids = snaps.group_by("ticker", "name").agg(pl.col("instrument_id").unique())
    by_name = {name: ids for _, name, ids in ids.iter_rows()}
    assert by_name["Facebook Inc"] == by_name["Meta Platforms"] == ["figi:S3"]
    assert by_name["Re A Corp"] == ["figi:S4"]
    assert by_name["Re B Corp"] == ["figi:S5"]
    assert by_name["Delisted Corp"] == ["cik:0000000002:DEL:2018-01-31"]


def test_symbol_reused_within_a_month_switches_at_the_event_date() -> None:
    def snap(day: date, figi: str) -> dict[str, object]:
        return {
            "snap_date": day,
            "ticker": "X",
            "name": figi,
            "type": "CS",
            "exchange": "XNAS",
            "cik": None,
            "composite_figi": figi,
            "share_class_figi": figi,
        }

    snaps = assign_instruments(
        pl.DataFrame(
            [snap(date(2020, 1, 31), "A"), snap(date(2020, 2, 29), "B")], schema=SNAPSHOT_COLUMNS
        )
    )
    events = pl.DataFrame({"composite_figi": ["B"], "ticker": ["X"], "date": [date(2020, 2, 10)]})
    list_dates = pl.DataFrame(
        schema={
            "ticker": pl.String,
            "share_class_figi": pl.String,
            "cik": pl.String,
            "list_date": pl.Date,
        }
    )
    boundaries = switch_boundaries(snaps, events, list_dates)
    daily = pl.DataFrame({"session": [date(2020, 2, 5), date(2020, 2, 12)], "ticker": ["X", "X"]})
    out = attribute(daily, snaps, boundaries)
    assert out["instrument_id"].to_list() == ["figi:A", "figi:B"]
    assert not out["switch_unknown"].any()
    no_event = attribute(daily, snaps, switch_boundaries(snaps, events.clear(), list_dates))
    assert no_event["instrument_id"].to_list() == ["figi:A", "figi:A"]
    assert no_event["switch_unknown"].all()


def test_universe_keeps_common_and_adr_on_nyse_and_nasdaq(built: tuple[Path, BuildResult]) -> None:
    root, _ = built
    m = members(root, date(2018, 6, 1))
    assert set(m) == {"AAA", "DEL", "FB", "RE", "TSM", "RSX", "DRP"}  # also between trades
    # excluded: SPY (ETF, Arca), FOO (SPAC name + unit), BAR (SIC 6770), UNT (untyped),
    # AMX (NYSE American), ZXZZT (test symbol, never in a snapshot)


def test_transient_type_glitch_and_when_issued_are_excluded(
    built: tuple[Path, BuildResult],
) -> None:
    root, _ = built
    assert "FND" not in members(root, date(2019, 5, 1))  # CS in the snapshot, FUND around it
    assert "WIw" not in members(root, date(2018, 5, 30))


def test_smoothing_keeps_lasting_changes() -> None:
    def row(month: int, kind: str | None) -> dict[str, object]:
        return {"instrument_id": "i", "snap_date": date(2020, month, 1), "type": kind}

    kinds = ["FUND", "CS", "FUND", "FUND", "CS", "CS", None, "CS"]
    frame = pl.DataFrame([row(m, k) for m, k in enumerate(kinds, 1)])
    out = smooth_transient(frame, "type", max_run=1)
    # isolated glitch and isolated gap fixed; the lasting FUND -> CS change is kept
    assert out["type"].to_list() == ["FUND"] * 4 + ["CS"] * 4
    assert out["type_smoothed"].to_list() == [False, True] + [False] * 4 + [True, False]


def test_delisted_in_2019_is_in_2018_and_not_in_2020(built: tuple[Path, BuildResult]) -> None:
    root, _ = built
    assert "DEL" in members(root, date(2018, 3, 15))
    assert "DEL" in members(root, date(2019, 3, 1))  # last session
    assert "DEL" not in members(root, date(2019, 3, 4))
    assert "DEL" not in members(root, date(2020, 6, 1))


def test_ticker_change_keeps_the_instrument(built: tuple[Path, BuildResult]) -> None:
    root, _ = built
    assert members(root, date(2019, 7, 12))["FB"] == "figi:S3"
    july15 = members(root, date(2019, 7, 15))
    assert july15["META"] == "figi:S3"
    assert "FB" not in july15


def test_reused_symbol_is_another_instrument(built: tuple[Path, BuildResult]) -> None:
    root, _ = built
    assert members(root, date(2018, 6, 1))["RE"] == "figi:S4"
    assert members(root, date(2020, 6, 1))["RE"] == "figi:S5"
    assert "RE" not in members(root, date(2019, 6, 3))


def test_splits_are_checked_and_adjusted_series_are_continuous(
    built: tuple[Path, BuildResult],
) -> None:
    root, result = built
    assert result.splits_status == {"validated": 5, "rejected": 1, "unmapped": 1}
    splits = pl.read_parquet(reference_dir(root) / "splits.parquet")
    assert splits.filter(pl.col("ticker") == "TSM")["status"].to_list() == ["rejected"]
    adj = pl.concat([pl.read_parquet(daily_adj_partition(root, y)) for y in YEARS])

    def closes(ticker: str) -> list[tuple[float, float, float]]:
        rows = adj.filter(pl.col("ticker") == ticker).sort("session")
        return list(rows.select("close", "close_raw", "adj_factor").iter_rows())

    assert closes("AAA") == [
        (50, 100, 0.5),
        (50, 100, 0.5),
        (50, 100, 0.5),
        (50, 50, 1),
        (50, 50, 1),
    ]
    assert closes("DEL") == [(10, 1, 10), (10, 1, 10), (10, 10, 1), (10, 10, 1)]
    tsm = adj.filter(pl.col("ticker") == "TSM")
    assert tsm["adj_factor"].unique().to_list() == [1.0]  # rejected split not applied
    volume = adj.filter((pl.col("ticker") == "AAA") & (pl.col("session") == date(2018, 1, 2)))
    assert volume["volume"].item() == 2000.0  # 1000 raw shares = 2000 post-split shares
    assert adjustment_faults(adj, splits).is_empty()


def test_adjustment_faults_flag_a_ratio_change_without_split() -> None:
    d = [date(2018, 1, 2), date(2018, 1, 3), date(2018, 1, 4)]
    adj = pl.DataFrame(
        {
            "instrument_id": ["X"] * 3 + ["Y"] * 3,
            "session": d + d,
            "close": [10.0, 10.0, 20.0, 5.0, 5.0, 5.0],
            "close_raw": [10.0, 10.0, 10.0, 10.0, 10.0, 5.0],
            "adj_factor": [1.0, 1.0, 2.0, 0.5, 0.5, 1.0],
        }
    )
    splits = pl.DataFrame(
        {
            "instrument_id": ["Y", "X"],
            "session": [d[2], d[1]],
            "applied": [True, True],
        }
    )
    faults = adjustment_faults(adj, splits)
    assert faults.select("instrument_id", "session", "kind").rows() == [
        ("X", d[1], "split_without_change"),
        ("X", d[2], "change_without_split"),
    ]


def test_report_counts_spac_exclusions_per_year(built: tuple[Path, BuildResult]) -> None:
    _, result = built
    by_year = {s.year: s for s in result.years}
    assert by_year[2018].excluded["spac"] == 2  # FOO and BAR
    assert by_year[2020].excluded["spac"] == 1  # BAR
    assert by_year[2018].excluded["test"] == 0  # ZXZZT never attributed
    assert by_year[2018].unattributed_rows == 1  # ZXZZT
    assert by_year[2018].members_max == 7
    assert by_year[2018].excluded["when_issued"] == 1  # WIw
    assert result.smoothed == {"type": 2, "exchange": 0}  # FND, two snapshots


def test_split_like_rise_excludes_the_instrument_for_252_sessions(
    built: tuple[Path, BuildResult],
) -> None:
    root, result = built
    jumps = pl.read_parquet(reference_dir(root) / "split_jumps.parquet").sort("ticker")
    assert jumps.select("ticker", "session", "k", "direction", "in_universe").rows() == [
        ("DRP", date(2019, 4, 1), 1 / 3, "down", True),
        ("RSX", date(2019, 4, 1), 4.0, "up", True),
    ]
    # AAA (2:1) and DEL (1:10) jump at a split ratio too, but their splits are validated;
    # their volume does not move either.
    sessions = xnys_sessions(date(2019, 4, 1), date(2020, 12, 31))
    last_out = sessions[252]
    assert "RSX" in members(root, date(2019, 3, 29))
    assert "RSX" not in members(root, date(2019, 4, 1))
    assert "RSX" not in members(root, last_out)
    assert "RSX" in members(root, sessions[253])
    assert "DRP" in members(root, date(2019, 4, 1))  # falls are only reported
    rise = jumps.filter(pl.col("ticker") == "RSX")
    assert rise["excluded_sessions"].item() == 253  # jump session + 252
    by_year = {s.year: s for s in result.years}
    assert by_year[2019].excluded["saut_split"] == 1
    report = render_build_report(result)
    assert "RSX      2019-04-01 x4.000 (ratio 4), volume x0.25 ; 253 séances exclues" in report
    assert "DRP      2019-04-01 x0.333 (ratio 1/3), volume x3.00" in report


def test_rebuild_is_skipped_when_inputs_are_unchanged(built: tuple[Path, BuildResult]) -> None:
    root, _ = built
    again = build_reference(root, YEARS, log=LOG)
    assert again.skipped


def test_exchanges_parameter_can_add_nyse_american(tmp_path: Path) -> None:
    build_reference_fixture(tmp_path)
    build_reference(tmp_path, YEARS, exchanges=("XNYS", "XNAS", "XASE"), log=LOG)
    assert "AMX" in members(tmp_path, date(2018, 6, 1))


def test_names_are_compared_on_their_first_distinctive_word() -> None:
    assert same_name("Xerox Corp", "Xerox Holdings Corporation Common Stock")
    assert same_name("Exxon Mobil Corporation", "ExxonMobil Holdings Corporation")
    assert same_name("Delel Us Holdings", "Delek US Holdings, Inc.")  # provider typo
    assert same_name("Broadcom Limited Ordinary Shares", "Broadcom Inc. Common Stock")
    assert not same_name("Owens Illinois Inc.", "O-I Glass, Inc.")
    assert not same_name("Avidity Biosciences, Inc.", "Atrium Therapeutics, Inc.")
    assert not same_name(None, "Atrium Therapeutics, Inc.")


def test_successor_securities_are_linked_unless_a_clue_says_otherwise(
    built: tuple[Path, BuildResult],
) -> None:
    root, _ = built
    decisions = pl.read_parquet(reference_dir(root) / "successors.parquet")
    by_ticker = dict(decisions.select("ticker", "decision").iter_rows())
    assert by_ticker == {
        "SUC": "linked_continuous",
        "RVS": "linked_split",
        "BKR": "bankruptcy_filing",
        "JMP": "price_jump",
        "NWC": "name_change",
        "ADX": "type_change",
        "KNT": "linked_continuous",
    }
    before, after = date(2019, 9, 27), date(2019, 9, 30)
    for ticker, linked in (("SUC", True), ("RVS", True), ("BKR", False), ("JMP", False)):
        same = members(root, before)[ticker] == members(root, after)[ticker]
        assert same is linked, ticker
    assert members(root, date(2020, 6, 1))["SUC"] == "figi:SSUCA"


def test_reverse_split_of_a_linked_successor_is_validated_and_adjusted(
    built: tuple[Path, BuildResult],
) -> None:
    root, _ = built
    splits = pl.read_parquet(reference_dir(root) / "splits.parquet")
    rvs = splits.filter(pl.col("ticker") == "RVS").row(0, named=True)
    assert (rvs["status"], rvs["instrument_id"]) == ("validated", "figi:SRVSA")
    adj = pl.concat([pl.read_parquet(daily_adj_partition(root, y)) for y in YEARS])
    closes = adj.filter(pl.col("ticker") == "RVS").sort("session")["close"].to_list()
    assert closes == [10.0, 10.0, 10.0, 10.0]


def test_split_dated_a_few_sessions_off_is_applied_where_the_price_jumps(
    built: tuple[Path, BuildResult],
) -> None:
    root, result = built
    splits = pl.read_parquet(reference_dir(root) / "splits.parquet")
    shifted = {
        r["ticker"]: (r["status"], r["offset"], r["session"])
        for r in splits.filter(pl.col("ticker").is_in(["OFS", "HEX"])).iter_rows(named=True)
    }
    assert shifted == {
        "OFS": ("validated", 2, date(2019, 2, 5)),  # near: within 2 sessions
        "HEX": ("validated", 11, date(2019, 3, 18)),  # far: strict and unique jump
    }
    assert result.shifted_splits is not None and result.shifted_splits.height == 2
    adj = pl.concat([pl.read_parquet(daily_adj_partition(root, y)) for y in YEARS])
    for ticker, level in (("OFS", 50.0), ("HEX", 80.0)):
        closes = adj.filter(pl.col("ticker") == ticker)["close"].unique().to_list()
        assert closes == [pytest.approx(level)], ticker


def test_linked_successor_keeps_the_cik_of_each_issuer(built: tuple[Path, BuildResult]) -> None:
    root, _ = built
    ciks = pl.read_parquet(reference_dir(root) / "instrument_ciks.parquet")
    knight = ciks.filter(pl.col("instrument_id") == "figi:SKNTA")
    assert knight["cik"].to_list() == ["0000000023", "0000000024"]
    assert knight["last_snapshot"].to_list() == [date(2019, 8, 31), date(2020, 12, 31)]


def test_daily_adj_has_one_row_per_instrument_and_session(
    built: tuple[Path, BuildResult],
) -> None:
    root, result = built
    adj = pl.concat([pl.read_parquet(daily_adj_partition(root, y)) for y in YEARS])
    assert adj.select("instrument_id", "session").is_unique().all()
    assert sum(y.daily_adj_rows for y in result.years) == adj.height


def test_two_builds_write_the_same_rows(built: tuple[Path, BuildResult], tmp_path: Path) -> None:
    root, _ = built
    build_reference_fixture(tmp_path)
    build_reference(tmp_path, YEARS, log=LOG)
    for part in ("daily_adj", "reference/universe"):
        for year in YEARS:
            name = f"{part}/year={year}/part.parquet"
            a = pl.read_parquet(root / "base" / name)
            b = pl.read_parquet(tmp_path / "base" / name)
            assert a.equals(b), name
    for name in ("instruments", "split_jumps", "listings"):
        a = pl.read_parquet(root / "base" / "reference" / f"{name}.parquet")
        b = pl.read_parquet(tmp_path / "base" / "reference" / f"{name}.parquet")
        assert a.sort(a.columns).equals(b.sort(b.columns)), name
