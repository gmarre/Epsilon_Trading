"""One synthetic DATA_ROOT and one dataset for the tests of the laboratory."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from fixtures.lab_factory import build, write_lab_root, write_lab_strategy
from noam.lab.dataset import Dataset
from noam.settings import Settings, get_settings
from noam.strategy.validate import load_strategy


@pytest.fixture(scope="package")
def data_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("noam_data")
    write_lab_root(root)
    return root


@pytest.fixture(scope="package")
def folder(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("strategies") / "breakout_lab"
    write_lab_strategy(out)
    return out


@pytest.fixture(scope="package")
def built(data_root: Path, folder: Path) -> Dataset:
    return build(data_root, load_strategy(folder))


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, data_root: Path) -> Iterator[Path]:
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    monkeypatch.setenv("DATA_ROOT", str(data_root))
    get_settings.cache_clear()
    yield data_root
    get_settings.cache_clear()
