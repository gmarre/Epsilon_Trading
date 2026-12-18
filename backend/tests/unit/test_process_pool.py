from __future__ import annotations

import os
import re
from multiprocessing.context import BaseContext
from pathlib import Path

import pytest

import noam
from noam.data.process_pool import POLARS_THREADS, START_METHOD, process_pool, threads_per_process

SOURCE_ROOT = Path(noam.__file__).parent
HELPER = SOURCE_ROOT / "data" / "process_pool.py"
POOL_CONSTRUCTORS = re.compile(
    r"\b(ProcessPoolExecutor\(|multiprocessing\.(Pool|Process|get_context)\b|os\.fork\b)"
)


def _square(x: int) -> int:
    return x * x


def test_process_pool_spawns_its_workers() -> None:
    assert START_METHOD == "spawn"
    with process_pool(2) as pool:
        context: BaseContext = getattr(pool, "_mp_context")  # noqa: B009
        assert context.get_start_method() == "spawn"
        assert sorted(pool.map(_square, range(4))) == [0, 1, 4, 9]


def _polars_threads(_: int) -> tuple[str | None, int]:
    import polars as pl

    return os.environ.get(POLARS_THREADS), pl.thread_pool_size()


def test_each_process_shares_the_cores_unless_polars_threads_is_set(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(POLARS_THREADS, raising=False)
    with process_pool(2) as pool:
        seen = set(pool.map(_polars_threads, range(2)))
    expected = threads_per_process(2)
    assert seen == {(str(expected), expected)}
    assert POLARS_THREADS not in os.environ  # the parent's environment is left as it was
    monkeypatch.setenv(POLARS_THREADS, "1")
    with process_pool(2) as pool:
        assert set(pool.map(_polars_threads, range(2))) == {("1", 1)}


def test_every_process_pool_goes_through_the_spawn_helper() -> None:
    offenders = [
        f"{path.relative_to(SOURCE_ROOT)}:{n}"
        for path in sorted(SOURCE_ROOT.rglob("*.py"))
        if path != HELPER
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if POOL_CONSTRUCTORS.search(line)
    ]
    assert offenders == []
