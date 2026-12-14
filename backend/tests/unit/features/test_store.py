"""Feature store: buckets and per-year percentiles give the same values as a single frame."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest

from fixtures.features_factory import frame, write_market
from noam.core.calendar import xnys
from noam.features import report, scans
from noam.features.evaluate import evaluate
from noam.features.expr import compile_expression
from noam.features.store import FeatureStore, Inputs, bucket_of, store_key


@pytest.fixture(scope="module")
def market(tmp_path_factory: pytest.TempPathFactory) -> tuple[Inputs, pl.DataFrame, Path]:
    root = tmp_path_factory.mktemp("data")
    rows = write_market(root)  # two yearly partitions, 2024 and 2025
    return report.inputs(root), rows, root


def test_store_matches_a_single_frame(market: tuple[Inputs, pl.DataFrame, Path]) -> None:
    inputs, rows, root = market
    programs = scans.programs()
    store = FeatureStore(root / "features", inputs, programs)
    logs: list[str] = []
    store.build(xnys(), log=logs.append)
    assert store.is_built()
    stored = store.results().collect().sort("instrument_id", "session")
    expected = evaluate(
        frame(rows.filter(pl.col("instrument_id") != "ETF")),
        programs,
        {"SPY": pl.read_parquet(inputs.proxies)},
    ).sort("instrument_id", "session")
    assert stored.height == expected.height  # the ETF never enters the universe: left out
    for name in programs:
        assert stored[name].to_list() == expected[name].to_list(), name
    assert stored.filter(pl.col("SC-W04")).height > 0
    # A second build reuses the cache.
    again: list[str] = []
    FeatureStore(root / "features", inputs, programs).build(xnys(), log=again.append)
    assert again == [f"Features déjà calculées ({store.key}) : cache réutilisé."]


def test_store_frame_carries_the_percentiles(market: tuple[Inputs, pl.DataFrame, Path]) -> None:
    inputs, _, root = market
    programs = scans.programs()
    store = FeatureStore(root / "features", inputs, programs)
    store.build(xnys(), log=lambda _: None)
    lead = store.frame(["LEAD"])
    assert lead.get_column("instrument_id").unique().to_list() == ["LEAD"]
    single = evaluate(lead, {"r": programs[scans.RANK_BY]}, store.references())
    full = store.results(["session", "instrument_id", scans.RANK_BY]).collect()
    expected = full.filter(pl.col("instrument_id") == "LEAD").sort("session")[scans.RANK_BY]
    assert single["r"].to_list() == expected.to_list()


def test_key_changes_with_the_rules(market: tuple[Inputs, pl.DataFrame, Path]) -> None:
    inputs, _, root = market
    programs = scans.programs()
    fewer = {k: v for k, v in programs.items() if k != "SC-W06"}
    assert FeatureStore(root, inputs, programs).key != FeatureStore(root, inputs, fewer).key


def test_the_vix_file_enters_the_key_only_when_a_program_reads_it(
    market: tuple[Inputs, pl.DataFrame, Path], tmp_path: Path
) -> None:
    inputs, _, _ = market
    vix = tmp_path / "vix.parquet"
    pl.DataFrame({"session": [], "close": []}).write_parquet(vix)
    with_vix = Inputs(inputs.daily, inputs.universe, inputs.proxies, vix)
    without = Inputs(inputs.daily, inputs.universe, inputs.proxies, None)
    programs = scans.programs()
    assert store_key(with_vix, programs) == store_key(without, programs)
    reads = {**programs, "calm": compile_expression("VIX.C < 20 AND C > 5")}
    assert store_key(with_vix, reads) != store_key(without, reads)


def test_bucket_is_stable() -> None:
    assert bucket_of("FIGI:BBG000B9XRY4") == bucket_of("FIGI:BBG000B9XRY4")
    assert 0 <= bucket_of("x") < 32


def test_store_reads_the_shares_only_for_mkt_cap(
    market: tuple[Inputs, pl.DataFrame, Path], tmp_path: Path
) -> None:
    from dataclasses import replace

    from noam.data.fundamentals.shares import shares_path

    inputs, rows, root = market
    lead = rows.filter(pl.col("instrument_id") == "LEAD").sort("session")
    filed = lead["session"][10]
    path = shares_path(tmp_path)
    path.parent.mkdir(parents=True)
    pl.DataFrame(
        {
            "instrument_id": ["LEAD"],
            "form": ["10-K"],
            "end": [filed],
            "filed": [filed],
            "shares": [1e6],
        }
    ).write_parquet(path)
    with_shares = replace(inputs, shares=path)
    plain = {"c": compile_expression("C > 0")}
    cap = {"cap": compile_expression("MKT_CAP")}
    # the shares file enters the key of MKT_CAP programs only
    assert store_key(with_shares, plain) == store_key(inputs, plain)
    assert store_key(with_shares, cap) != store_key(inputs, cap)
    store = FeatureStore(root / "features_cap", with_shares, cap)
    store.build(xnys(), log=lambda _: None)
    got = (
        store.results(["session", "instrument_id", "cap"])
        .filter(pl.col("instrument_id") == "LEAD")
        .collect()
        .sort("session")
    )
    assert got["cap"][:10].is_null().all()
    assert got["cap"][10] == pytest.approx(lead["close"][10] * 1e6)
