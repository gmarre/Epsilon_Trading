"""Another process that holds the lock of the heavy commands (`noam.core.heavy_lock`).

The lock is per process (a process takes its own lock again without waiting): a real second
process is needed to see the wait and the refusal.
"""

from __future__ import annotations

import subprocess
import sys
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

_SCRIPT = """
import sys, time
from pathlib import Path
from noam.core.heavy_lock import heavy_lock
root, what = Path(sys.argv[1]), sys.argv[2]
ready, release, hold = Path(sys.argv[3]), Path(sys.argv[4]), float(sys.argv[5])
with heavy_lock(root, what):
    ready.touch()
    end = time.monotonic() + hold
    while not release.exists() and time.monotonic() < end:
        time.sleep(0.01)
"""


@contextmanager
def held_elsewhere(
    data_root: Path, what: str = "commande de test", *, hold: float = 30.0
) -> Generator[Path]:
    """Hold the lock in a child process; touch the yielded file to release it (or after
    `hold` seconds). Waits for the child to hold the lock before yielding."""
    flags = data_root.parent / f"holder_{time.monotonic_ns()}"
    flags.mkdir(parents=True)
    ready, release = flags / "ready", flags / "release"
    child = subprocess.Popen(
        [sys.executable, "-c", _SCRIPT, str(data_root), what, str(ready), str(release), str(hold)]
    )
    try:
        deadline = time.monotonic() + 30
        while not ready.exists():
            if child.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("the holder process did not take the lock")
            time.sleep(0.01)
        yield release
    finally:
        release.touch()
        child.wait(timeout=30)
