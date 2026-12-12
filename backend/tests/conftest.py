"""Shared pytest configuration.

Tests marked `@pytest.mark.data` read the real data tree under DATA_ROOT. They are
skipped when DATA_ROOT is not configured or not mounted (CI, other machines).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from noam.settings import Settings


def _data_root_available() -> bool:
    try:
        settings = Settings()  # pyright: ignore[reportCallIssue]
    except ValidationError:
        return False
    # Only checks that the root exists; never lists or reads its content.
    return settings.data_root.is_dir()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    data_items = [item for item in items if item.get_closest_marker("data") is not None]
    if not data_items or _data_root_available():
        return
    skip = pytest.mark.skip(reason="DATA_ROOT not configured or not available")
    for item in data_items:
        item.add_marker(skip)
