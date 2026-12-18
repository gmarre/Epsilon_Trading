"""Process pools of the data commands (`--workers`)."""

from __future__ import annotations

import multiprocessing
import os
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager

# Same start method on every OS, as on Windows: fork() in a multi-threaded process
# (Polars, pyarrow and boto3 start threads) may deadlock the child, and Python warns about it.
START_METHOD = "spawn"
# read by Polars when a process imports it: the children inherit it at their start
POLARS_THREADS = "POLARS_MAX_THREADS"


def threads_per_process(workers: int) -> int:
    """The cores shared between the processes: 6 processes of 6 threads on 6 cores would
    fight for them (DEP-01)."""
    return max(1, (os.cpu_count() or 1) // workers)


@contextmanager
def process_pool(workers: int) -> Iterator[ProcessPoolExecutor]:
    """A pool of `workers` processes started with `spawn`.

    Each process runs Polars with POLARS_MAX_THREADS threads: the value of the environment if
    set, else `threads_per_process`. Tasks and their arguments must be picklable and defined
    at module level.
    """
    chosen = os.environ.get(POLARS_THREADS)
    if chosen is None:
        # the processes start while the pool is open, and copy the environment of that moment
        os.environ[POLARS_THREADS] = str(threads_per_process(workers))
    try:
        with ProcessPoolExecutor(
            max_workers=workers, mp_context=multiprocessing.get_context(START_METHOD)
        ) as pool:
            yield pool
    finally:
        if chosen is None:
            os.environ.pop(POLARS_THREADS, None)
