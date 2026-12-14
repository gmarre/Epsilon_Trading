"""Shared pytest configuration.

The `cli` fixture runs the `noam` CLI with a stable output (no colors, fixed width).

Tests marked `@pytest.mark.data` read the real data tree under DATA_ROOT. They are
skipped when DATA_ROOT is not configured or not mounted (CI, other machines).

Tests marked `@pytest.mark.perf` (speed limits of the USB disk, D47) are deselected unless
the `-m` expression names them: `pytest -m perf` (D73).
"""

from __future__ import annotations

import pytest
import typer.rich_utils
from pydantic import ValidationError

from fixtures.cli_runner import TERMINAL_WIDTH, Cli, invoke
from noam.settings import Settings


@pytest.fixture
def cli(monkeypatch: pytest.MonkeyPatch) -> Cli:
    """Run the `noam` CLI without colors, at a fixed width (see fixtures/cli_runner.py)."""
    # Typer reads GITHUB_ACTIONS, FORCE_COLOR, PY_COLORS and TERMINAL_WIDTH at import time:
    # the environment given to the runner is not enough to turn them off.
    monkeypatch.setattr(typer.rich_utils, "FORCE_TERMINAL", False)
    monkeypatch.setattr(typer.rich_utils, "COLOR_SYSTEM", None)
    monkeypatch.setattr(typer.rich_utils, "MAX_WIDTH", TERMINAL_WIDTH)
    return invoke


def _data_root_available() -> bool:
    try:
        settings = Settings()  # pyright: ignore[reportCallIssue]
    except ValidationError:
        return False
    # Only checks that the root exists; never lists or reads its content.
    return settings.data_root.is_dir()


def _deselect_perf(config: pytest.Config, items: list[pytest.Item]) -> None:
    if "perf" in (config.getoption("markexpr") or ""):
        return
    perf = [item for item in items if item.get_closest_marker("perf") is not None]
    if perf:
        config.hook.pytest_deselected(items=perf)
        items[:] = [item for item in items if item.get_closest_marker("perf") is None]


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    _deselect_perf(config, items)
    data_items = [item for item in items if item.get_closest_marker("data") is not None]
    if not data_items or _data_root_available():
        return
    skip = pytest.mark.skip(reason="DATA_ROOT not configured or not available")
    for item in data_items:
        item.add_marker(skip)
