from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from fixtures.fake_sources import FakeObjectStore
from fixtures.ingest_factory import (
    build_raw_archive,
    csv_gz,
    flatfile_key,
    nyse_sessions,
    snapshot_tree,
)
from noam.cli import app
from noam.data import cli as data_cli

runner = CliRunner()
JAN_2024 = nyse_sessions("2024-01-02", "2024-01-31")


def test_verify_ok_prints_report_and_exits_zero(isolated_settings: Path) -> None:
    build_raw_archive(isolated_settings, JAN_2024)
    result = runner.invoke(app, ["data", "verify", "--workers", "1"])
    assert result.exit_code == 0, result.output
    assert "RÉSULTAT : OK" in result.output
    assert "Rapport enregistré :" in result.output
    assert len(list((isolated_settings / "logs").glob("rapport_integrite_*.txt"))) == 1
    assert len(list((isolated_settings / "logs").glob("data_verify_*.log"))) == 1


def test_verify_full_single_dataset(isolated_settings: Path) -> None:
    build_raw_archive(isolated_settings, JAN_2024)
    result = runner.invoke(app, ["data", "verify", "--full", "--dataset", "minute"])
    assert result.exit_code == 0, result.output
    assert "[minute] période" in result.output
    assert "[day]" not in result.output
    assert "gzip contrôlés : 21 ; illisibles : 0" in result.output


def test_verify_problems_exit_one(isolated_settings: Path) -> None:
    archive = build_raw_archive(isolated_settings, JAN_2024)
    archive.path("day", JAN_2024[0]).unlink()
    result = runner.invoke(app, ["data", "verify", "--workers", "1"])
    assert result.exit_code == 1
    assert "manquants : 1" in result.output
    assert "PROBLÈMES À CORRIGER" in result.output


def test_verify_missing_data_root_is_a_clean_error(
    isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DATA_ROOT", str(isolated_settings / "absent"))
    result = runner.invoke(app, ["data", "verify"])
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


def test_download_requires_source(isolated_settings: Path) -> None:
    result = runner.invoke(app, ["data", "download"])
    assert result.exit_code != 0
    assert "--source" in result.output


def test_download_simulation_writes_nothing(
    isolated_settings: Path, fake_store: FakeObjectStore
) -> None:
    build_raw_archive(isolated_settings, JAN_2024[:10], with_side_sources=False)
    before = snapshot_tree(isolated_settings)
    result = runner.invoke(
        app, ["data", "download", "--source", "flatfiles", "--dataset", "day", "--simulation"]
    )
    assert result.exit_code == 0, result.output
    assert "21 fichiers, 10 déjà présents, 11 à télécharger" in result.output
    assert "Simulation : aucun fichier téléchargé" in result.output
    assert fake_store.downloads == []
    assert snapshot_tree(isolated_settings) == before  # not even a log file


def test_download_real_run_then_verify_ok(
    isolated_settings: Path, fake_store: FakeObjectStore
) -> None:
    result = runner.invoke(app, ["data", "download", "--source", "flatfiles"])
    assert result.exit_code == 0, result.output
    assert len(fake_store.downloads) == 2 * len(JAN_2024)
    verify = runner.invoke(app, ["data", "verify", "--workers", "1"])
    assert verify.exit_code == 0, verify.output
    # side sources are absent in this archive but they do not fail the check (as in the kit)
    assert "RÉSULTAT : OK" in verify.output


def test_download_missing_keys_is_a_clean_error(isolated_settings: Path) -> None:
    result = runner.invoke(app, ["data", "download", "--source", "flatfiles", "--simulation"])
    assert result.exit_code == 1
    assert (
        "clés manquantes dans .env : MASSIVE_S3_ACCESS_KEY, MASSIVE_S3_SECRET_KEY" in result.output
    )
    assert "Traceback" not in result.output


def test_download_access_denied_is_a_clean_error(
    isolated_settings: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = FakeObjectStore({}, deny_all=True)
    monkeypatch.setattr(data_cli, "object_store_factory", lambda _settings: store)
    result = runner.invoke(app, ["data", "download", "--source", "flatfiles", "--simulation"])
    assert result.exit_code == 1
    assert "accès refusé par Massive" in result.output
    assert "Traceback" not in result.output


def test_download_rejects_bad_dates(isolated_settings: Path, fake_store: FakeObjectStore) -> None:
    result = runner.invoke(
        app, ["data", "download", "--source", "flatfiles", "--start", "2024-13-01"]
    )
    assert result.exit_code == 1
    assert "--start doit être une date AAAA-MM-JJ" in result.output


def test_download_all_simulation_touches_no_network_for_reference_and_free(
    isolated_settings: Path, fake_store: FakeObjectStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_http(_settings: object) -> object:
        raise AssertionError("no HTTP client may be built in simulation")

    for name in ("massive_http_factory", "sec_http_factory", "cboe_http_factory"):
        monkeypatch.setattr(data_cli, name, no_http)
    result = runner.invoke(app, ["data", "download", "--source", "all", "--simulation"])
    assert result.exit_code == 0, result.output
    assert "Référentiel Massive :" in result.output
    assert "Sources gratuites : 4 fichiers prévus" in result.output
    assert list(isolated_settings.iterdir()) == []


def test_download_free_without_sec_user_agent_is_a_clean_error(isolated_settings: Path) -> None:
    result = runner.invoke(app, ["data", "download", "--source", "free"])
    assert result.exit_code == 1
    assert "SEC_USER_AGENT doit contenir ton nom et ton e-mail" in result.output
    assert "Traceback" not in result.output
