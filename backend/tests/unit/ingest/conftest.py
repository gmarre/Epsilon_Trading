from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from noam.settings import Settings, get_settings

INGEST_ENV = (
    "DATA_ROOT",
    "DATA_START_DATE",
    "MASSIVE_API_KEY",
    "MASSIVE_S3_ACCESS_KEY",
    "MASSIVE_S3_SECRET_KEY",
    "MASSIVE_S3_ENDPOINT",
    "MASSIVE_S3_BUCKET",
    "MASSIVE_API_BASE",
    "SEC_USER_AGENT",
)


@pytest.fixture
def isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[Path]:
    """Settings read only from the test environment (never the developer's .env).

    DATA_ROOT points to tmp_path; returns it.
    """
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for name in INGEST_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATA_ROOT", str(tmp_path))
    get_settings.cache_clear()
    yield tmp_path
    get_settings.cache_clear()
