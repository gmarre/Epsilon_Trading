from __future__ import annotations

import re
from multiprocessing.context import BaseContext
from pathlib import Path

import noam
from noam.data.process_pool import START_METHOD, process_pool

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


def test_every_process_pool_goes_through_the_spawn_helper() -> None:
    offenders = [
        f"{path.relative_to(SOURCE_ROOT)}:{n}"
        for path in sorted(SOURCE_ROOT.rglob("*.py"))
        if path != HELPER
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if POOL_CONSTRUCTORS.search(line)
    ]
    assert offenders == []
