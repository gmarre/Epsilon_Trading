"""Process pools of the data commands (`--workers`)."""

from __future__ import annotations

import multiprocessing
from concurrent.futures import ProcessPoolExecutor

# Same start method on every OS, as on Windows: fork() in a multi-threaded process
# (Polars, pyarrow and boto3 start threads) may deadlock the child, and Python warns about it.
START_METHOD = "spawn"


def process_pool(workers: int) -> ProcessPoolExecutor:
    """A pool of `workers` processes started with `spawn`.

    Tasks and their arguments must be picklable and defined at module level.
    """
    return ProcessPoolExecutor(
        max_workers=workers, mp_context=multiprocessing.get_context(START_METHOD)
    )
