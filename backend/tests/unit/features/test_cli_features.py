"""`noam features` commands on a synthetic DATA_ROOT."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from fixtures.cli_runner import Cli
from fixtures.features_factory import write_market
from noam.settings import Settings, get_settings

DAY = "2025-02-28"  # a Friday


@pytest.fixture(scope="module")
def data_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("noam_data")
    write_market(root)
    return root


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, data_root: Path) -> Iterator[Path]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATA_ROOT", str(data_root))
    get_settings.cache_clear()
    yield data_root
    get_settings.cache_clear()


def test_check_reports_errors_and_canonical_form(cli: Cli) -> None:
    ok = cli(["features", "check", "c > avgc20 and rank_pct(mom) >= 90"])
    assert ok.exit_code == 0
    assert "OK (condition, espace daily) : (C > AVGC20) AND (rank_pct(MOM) >= 90)" in ok.output
    bad = cli(["features", "check", "C > AVGC5O"])
    assert bad.exit_code == 1
    assert "Vouliez-vous dire « AVGC50 » ?" in bad.output
    leak = cli(["features", "check", "VWAP > C"])
    assert "interdit dans un étage daily" in leak.output
    assert cli(["features", "check", "VWAP > C", "--space", "intraday"]).exit_code == 0


def test_stats_explain_and_parity(cli: Cli, settings: Path, tmp_path: Path) -> None:
    result = cli(["features", "stats", "--from", "2025-01-02"])
    assert result.exit_code == 0, result.output
    assert "## SCN-002 (fins de semaine)" in result.output
    assert "# Cascade de l'entonnoir" in result.output
    assert "Critère le plus éliminatoire" in result.output
    assert list((settings / "features").glob("*/cascade/stats.md"))

    explained = cli(["features", "explain", "--ticker", "lead", "--date", DAY])
    assert explained.exit_code == 0, explained.output
    text = explained.output
    assert text.startswith(f"LEAD — LEAD — séance du {DAY}")
    assert "Univers MAR-001 : oui" in text
    assert "SC-W04 MOM 1-3-6 top 10 % — VRAI" in text
    assert "## Filtres obligatoires pour ACTIONNABLE" in text
    assert "## Statut" in text

    export = tmp_path / "tc2000.csv"
    export.write_text("Symbol,Name\nLEAD,Lead\nS01,One\nZZZZ,Unknown\n", encoding="utf-8")
    report = cli(["features", "parity", "--scan", "SC-W04", "--date", DAY, "--export", str(export)])
    assert report.exit_code == 0, report.output
    assert "Parité SC-W04 au 2025-02-28" in report.output
    assert "en commun          : 1" in report.output
    assert "Symboles TC2000 inconnus : ZZZZ" in report.output


def test_explain_errors(cli: Cli, settings: Path) -> None:
    assert (
        "n'est pas une séance"
        in cli(["features", "explain", "--ticker", "LEAD", "--date", "2025-03-01"]).output
    )
    missing = cli(["features", "explain", "--ticker", "NOPE", "--date", DAY])
    assert missing.exit_code == 1
