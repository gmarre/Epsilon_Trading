from __future__ import annotations

import pytest
from typer.testing import CliRunner

from noam import __version__
from noam.cli import app

runner = CliRunner()

SUBCOMMANDS = ("data", "features", "strategy", "funnel", "backtest", "runs", "serve", "worker")
GROUPS = ("data", "features", "strategy", "runs")
STUBS = ("funnel", "backtest", "serve", "worker")


def test_help_lists_every_subcommand() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0, result.output
    for name in SUBCOMMANDS:
        assert name in result.output


def test_no_arguments_shows_help() -> None:
    result = runner.invoke(app, [])
    assert "Usage" in result.output
    assert "funnel" in result.output


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


@pytest.mark.parametrize("name", SUBCOMMANDS)
def test_subcommand_help(name: str) -> None:
    result = runner.invoke(app, [name, "--help"])
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("name", STUBS)
def test_stub_commands_fail_explicitly(name: str) -> None:
    result = runner.invoke(app, [name])
    assert result.exit_code == 1
    assert "Pas encore implémenté" in result.output


@pytest.mark.parametrize("name", GROUPS)
def test_group_without_command_shows_help(name: str) -> None:
    result = runner.invoke(app, [name])
    assert "Usage" in result.output


@pytest.mark.parametrize(
    "args",
    [["--help"], ["data", "--help"], ["data", "verify", "--help"], ["funnel", "--help"]],
)
def test_help_option_is_in_french(args: list[str]) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    assert "Affiche ce message et quitte." in result.output
    assert "Show this message and exit" not in result.output
