"""One heavy command at a time on a machine (DEP-07): a second process waits or refuses."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from fixtures.heavy_holder import held_elsewhere
from noam.core.heavy_lock import HeavyBusy, heavy_lock, holder


def _what(root: Path) -> object:
    h = holder(root)
    return None if h is None else h.get("what")


def test_a_second_command_refuses_and_names_the_one_that_runs(tmp_path: Path) -> None:
    root = tmp_path / "data"
    with (
        held_elsewhere(root, "noam backtest"),
        pytest.raises(HeavyBusy) as busy,
        heavy_lock(root, "noam funnel", wait=False),
    ):
        pass
    assert "noam backtest" in str(busy.value) and "pid" in str(busy.value)
    # freed with its process: the next command runs, and names itself while it runs
    with heavy_lock(root, "noam funnel", wait=False):
        assert _what(root) == "noam funnel"
    assert holder(root) is None


def test_a_second_command_waits_for_the_first_with_a_clear_message(tmp_path: Path) -> None:
    root = tmp_path / "data"
    messages: list[str] = []
    with held_elsewhere(root, "noam signals") as release:
        threading.Timer(0.3, release.touch).start()
        began = time.monotonic()
        with heavy_lock(root, "noam verdict 2", on_wait=messages.append, poll=0.02):
            waited = time.monotonic() - began
            assert _what(root) == "noam verdict 2"
    assert waited >= 0.25
    assert len(messages) == 1 and "noam signals" in messages[0] and "attente" in messages[0]


def test_a_wait_can_be_stopped_by_its_check(tmp_path: Path) -> None:
    root = tmp_path / "data"

    def cancelled() -> None:
        raise KeyboardInterrupt

    with (
        held_elsewhere(root),
        pytest.raises(KeyboardInterrupt),
        heavy_lock(root, "job", check=cancelled, poll=0.01),
    ):
        pytest.fail("the block must not run while another process holds the lock")


def test_the_holding_process_takes_the_lock_again_without_waiting(tmp_path: Path) -> None:
    root = tmp_path / "data"
    with heavy_lock(root, "noam backtest"), heavy_lock(root, "inner", wait=False):
        assert _what(root) == "noam backtest"
    assert holder(root) is None


def test_a_command_line_waits_and_says_which_command_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from noam.cli_support import heavy
    from noam.settings import get_settings

    root = tmp_path / "data"
    monkeypatch.setenv("DATA_ROOT", str(root))
    get_settings.cache_clear()

    @heavy("noam funnel")
    def funnel() -> object:
        return _what(root)

    try:
        with held_elsewhere(root, "worker de l'API, run #7") as release:
            threading.Timer(0.3, release.touch).start()
            assert funnel() == "noam funnel"
    finally:
        get_settings.cache_clear()
    err = capsys.readouterr().err
    assert "worker de l'API, run #7" in err and "attente" in err


def test_a_command_line_never_creates_a_missing_data_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from noam.cli_support import heavy
    from noam.settings import get_settings

    absent = tmp_path / "absent"
    monkeypatch.setenv("DATA_ROOT", str(absent))
    get_settings.cache_clear()

    @heavy("noam data verify")
    def verify() -> str:
        return "ran"

    try:
        assert verify() == "ran"
    finally:
        get_settings.cache_clear()
    assert not absent.exists()
