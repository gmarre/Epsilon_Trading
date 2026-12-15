from __future__ import annotations

import json
from pathlib import Path

import pytest

from fixtures.cli_runner import USAGE_ERROR, Cli
from noam import __version__

SUBCOMMANDS = (
    "data",
    "features",
    "strategy",
    "funnel",
    "signals",
    "portfolio",
    "reference",
    "backtest",
    "verdict",
    "runs",
    "serve",
    "worker",
    "openapi",
)
GROUPS = ("data", "features", "strategy", "runs")


def test_help_lists_every_subcommand(cli: Cli) -> None:
    result = cli(["--help"])
    assert result.exit_code == 0, result.output
    for name in SUBCOMMANDS:
        assert name in result.output


def test_no_arguments_shows_help(cli: Cli) -> None:
    result = cli([])
    assert result.exit_code == USAGE_ERROR  # no_args_is_help exits like a usage error
    assert "Usage" in result.output
    assert "funnel" in result.output


def test_version(cli: Cli) -> None:
    result = cli(["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


@pytest.mark.parametrize("name", SUBCOMMANDS)
def test_subcommand_help(cli: Cli, name: str) -> None:
    result = cli([name, "--help"])
    assert result.exit_code == 0, result.output


def test_backtest_needs_a_strategy_and_a_period(cli: Cli) -> None:
    result = cli(["backtest"])
    assert result.exit_code == USAGE_ERROR
    assert "--strategy" in result.output


@pytest.mark.parametrize("name", GROUPS)
def test_group_without_command_shows_help(cli: Cli, name: str) -> None:
    result = cli([name])
    assert result.exit_code == USAGE_ERROR
    assert "Usage" in result.output


@pytest.mark.parametrize(
    "args",
    [["--help"], ["data", "--help"], ["data", "verify", "--help"], ["funnel", "--help"]],
)
def test_help_option_is_in_french(cli: Cli, args: list[str]) -> None:
    result = cli(args)
    assert result.exit_code == 0, result.output
    assert "Affiche ce message et quitte." in result.output
    assert "Show this message and exit" not in result.output


def test_openapi_is_exported_without_data_root(cli: Cli, tmp_path: Path) -> None:
    out = tmp_path / "openapi.json"
    result = cli(["openapi", "-o", str(out)])
    assert result.exit_code == 0, result.output
    document = json.loads(out.read_text(encoding="utf-8"))
    assert "/runs" in document["paths"] and "/strategies/{strategy_id}" in document["paths"]
