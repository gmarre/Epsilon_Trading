from __future__ import annotations

import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from fixtures.cli_runner import USAGE_ERROR, Cli
from fixtures.fake_sources import FakeHttp, FakeObjectStore
from fixtures.ingest_factory import (
    build_raw_archive,
    csv_gz,
    flatfile_key,
    nyse_sessions,
    snapshot_tree,
)
from noam.core.clock import FixedClock
from noam.data import cli as data_cli

JAN_2024 = nyse_sessions("2024-01-02", "2024-01-31")


def test_verify_ok_prints_report_and_exits_zero(cli: Cli, isolated_settings: Path) -> None:
    build_raw_archive(isolated_settings, JAN_2024)
    result = cli(["data", "verify", "--workers", "1"])
    assert result.exit_code == 0, result.output
    assert "RÉSULTAT : OK" in result.output
    assert "Rapport enregistré :" in result.output
    assert len(list((isolated_settings / "logs").glob("rapport_integrite_*.txt"))) == 1
    assert len(list((isolated_settings / "logs").glob("data_verify_*.log"))) == 1


def test_verify_full_single_dataset(cli: Cli, isolated_settings: Path) -> None:
    build_raw_archive(isolated_settings, JAN_2024)
    result = cli(["data", "verify", "--full", "--dataset", "minute"])
    assert result.exit_code == 0, result.output
    assert "[minute] période" in result.output
    assert "[day]" not in result.output
    assert "gzip contrôlés : 21 ; illisibles : 0" in result.output


def test_verify_problems_exit_one(cli: Cli, isolated_settings: Path) -> None:
    archive = build_raw_archive(isolated_settings, JAN_2024)
    archive.path("day", JAN_2024[0]).unlink()
    result = cli(["data", "verify", "--workers", "1"])
    assert result.exit_code == 1
    assert "manquants : 1" in result.output
    assert "PROBLÈMES À CORRIGER" in result.output


def test_verify_missing_data_root_is_a_clean_error(
    cli: Cli, isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_ROOT", str(isolated_settings / "absent"))
    result = cli(["data", "verify"])
    assert result.exit_code == 1
    assert "DATA_ROOT introuvable" in result.output
    assert "Traceback" not in result.output
    assert not (isolated_settings / "absent").exists()


# --- download -------------------------------------------------------------------------------


@pytest.fixture
def fake_store(monkeypatch: pytest.MonkeyPatch) -> FakeObjectStore:
    store = FakeObjectStore(
        {flatfile_key(ds, d): csv_gz(3) for ds in ("day", "minute") for d in JAN_2024}
    )
    monkeypatch.setattr(data_cli, "object_store_factory", lambda _settings: store)
    return store


def test_download_requires_source(cli: Cli, isolated_settings: Path) -> None:
    result = cli(["data", "download"])
    assert result.exit_code == USAGE_ERROR, result.output
    assert "Missing option '--source'" in result.output


def test_download_simulation_writes_nothing(
    cli: Cli, isolated_settings: Path, fake_store: FakeObjectStore
) -> None:
    build_raw_archive(isolated_settings, JAN_2024[:10], with_side_sources=False)
    before = snapshot_tree(isolated_settings)
    result = cli(["data", "download", "--source", "flatfiles", "--dataset", "day", "--simulation"])
    assert result.exit_code == 0, result.output
    assert "21 fichiers, 10 déjà présents, 11 à télécharger" in result.output
    assert "Simulation : aucun fichier téléchargé" in result.output
    assert fake_store.downloads == []
    assert snapshot_tree(isolated_settings) == before  # not even a log file


def test_download_real_run_then_verify_ok(
    cli: Cli, isolated_settings: Path, fake_store: FakeObjectStore
) -> None:
    result = cli(["data", "download", "--source", "flatfiles"])
    assert result.exit_code == 0, result.output
    assert len(fake_store.downloads) == 2 * len(JAN_2024)
    verify = cli(["data", "verify", "--workers", "1"])
    assert verify.exit_code == 0, verify.output
    # side sources are absent in this archive but they do not fail the check (as in the kit)
    assert "RÉSULTAT : OK" in verify.output


def test_download_missing_keys_is_a_clean_error(cli: Cli, isolated_settings: Path) -> None:
    result = cli(["data", "download", "--source", "flatfiles", "--simulation"])
    assert result.exit_code == 1
    assert (
        "clés manquantes dans .env : MASSIVE_S3_ACCESS_KEY, MASSIVE_S3_SECRET_KEY" in result.output
    )
    assert "Traceback" not in result.output


def test_download_access_denied_is_a_clean_error(
    cli: Cli, isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeObjectStore({}, deny_all=True)
    monkeypatch.setattr(data_cli, "object_store_factory", lambda _settings: store)
    result = cli(["data", "download", "--source", "flatfiles", "--simulation"])
    assert result.exit_code == 1
    assert "accès refusé par Massive" in result.output
    assert "Traceback" not in result.output


def test_download_rejects_bad_dates(
    cli: Cli, isolated_settings: Path, fake_store: FakeObjectStore
) -> None:
    result = cli(["data", "download", "--source", "flatfiles", "--start", "2024-13-01"])
    assert result.exit_code == 1
    assert "--start doit être une date AAAA-MM-JJ" in result.output


def test_download_all_simulation_touches_no_network_for_reference_and_free(
    cli: Cli, isolated_settings: Path, fake_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_http(_settings: object) -> object:
        raise AssertionError("no HTTP client may be built in simulation")

    for name in ("massive_http_factory", "sec_http_factory", "cboe_http_factory"):
        monkeypatch.setattr(data_cli, name, no_http)
    result = cli(["data", "download", "--source", "all", "--simulation"])
    assert result.exit_code == 0, result.output
    assert "Référentiel Massive :" in result.output
    assert "Sources gratuites : 4 fichiers prévus" in result.output
    assert list(isolated_settings.iterdir()) == []


def test_download_free_without_sec_user_agent_is_a_clean_error(
    cli: Cli, isolated_settings: Path
) -> None:
    result = cli(["data", "download", "--source", "free"])
    assert result.exit_code == 1
    assert "SEC_USER_AGENT doit contenir ton nom et ton e-mail" in result.output
    assert "Traceback" not in result.output


# --- check ----------------------------------------------------------------------------------

CHECK_CLOCK = FixedClock(datetime(2026, 12, 12, 9, 0, tzinfo=UTC))


def _check_objects() -> dict[str, bytes]:
    sessions = [date(2017, 2, 1), date(2017, 2, 2), date(2026, 11, 2), date(2026, 11, 3)]
    return {flatfile_key(ds, d): csv_gz(3) for ds in ("day", "minute") for d in sessions}


def _patch_sources(monkeypatch: pytest.MonkeyPatch, store: FakeObjectStore, http: FakeHttp) -> None:
    monkeypatch.setattr(data_cli, "object_store_factory", lambda _s: store)
    for name in ("massive_http_factory", "sec_http_factory", "cboe_http_factory"):
        monkeypatch.setattr(data_cli, name, lambda _s: http)
    monkeypatch.setattr(data_cli, "clock_factory", lambda: CHECK_CLOCK)
    # the free-space check must not depend on the disk holding the test's tmp directory
    usage = shutil._ntuple_diskusage(500 * 10**9, 100 * 10**9, 400 * 10**9)  # pyright: ignore[reportPrivateUsage]
    monkeypatch.setattr(shutil, "disk_usage", lambda _path: usage)


def test_check_all_ok(cli: Cli, isolated_settings: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    http = FakeHttp(json_handler=lambda _url, _params: {"results": [{"x": 1}]})
    _patch_sources(monkeypatch, FakeObjectStore(_check_objects()), http)
    result = cli(["data", "check"])
    assert result.exit_code == 0, result.output
    assert "[ÉCHEC]" not in result.output
    assert "années daily : 2017 → 2026" in result.output
    assert "day récent (2026-11) accessible" in result.output
    assert "minute ancien (2017-02) accessible" in result.output
    assert "Téléchargement d'un fichier daily" in result.output
    assert "TOUT EST PRÊT" in result.output
    assert not (isolated_settings / ".test_ecriture").exists()


def test_check_massive_cancelled_is_clear_without_traceback(
    cli: Cli, isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeObjectStore(_check_objects(), deny_all=True)
    api = "https://api.massive.com"
    massive = FakeHttp(
        statuses={f"{api}/v3/reference/tickers": 403, f"{api}/stocks/v1/splits": 403}
    )
    _patch_sources(monkeypatch, store, massive)
    result = cli(["data", "check"])
    assert result.exit_code == 1
    assert "Traceback" not in result.output
    assert "[ÉCHEC] Accès S3 — accès refusé par Massive : abonnement résilié" in result.output
    assert "[ÉCHEC] Splits — HTTP 403 — accès refusé par Massive" in result.output
    assert "Massive refuse l'accès. Si l'abonnement a été résilié" in result.output
    assert "[OK] CBOE VIX" in result.output


def test_check_missing_keys_reported_per_section(
    cli: Cli, isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(data_cli, "clock_factory", lambda: CHECK_CLOCK)
    monkeypatch.setattr(data_cli, "cboe_http_factory", lambda _s: FakeHttp())
    result = cli(["data", "check"])
    assert result.exit_code == 1
    assert "Traceback" not in result.output
    assert "[ÉCHEC] Accès S3 — clés manquantes dans .env" in result.output
    assert "[ÉCHEC] Client API — clé manquante dans .env : MASSIVE_API_KEY" in result.output
    assert "[ÉCHEC] SEC EDGAR — SEC_USER_AGENT doit contenir" in result.output
