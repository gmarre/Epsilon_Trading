from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from fixtures.ingest_factory import build_raw_archive, nyse_sessions
from noam.cli import app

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
