"""One heavy command at a time on a machine (DEPLOIEMENT_VPS, DEP-07).

A pass A of the current strategy peaks at 8.5 GB of RAM on a 12 GB VPS: two heavy commands at
once (a backtest of the API worker and a command line, two workers) would exhaust it. Every
heavy command takes the same lock first, `DATA_ROOT/tmp/heavy.lock`, from the command line or
from the worker: the second one waits for the first, or refuses with the name of the one that
runs (`wait=False`).

The lock is an OS file lock (`flock` on Linux, `msvcrt.locking` on Windows): the system frees it
when the process ends, even on a crash. `heavy.json` next to it names the holder (command, pid,
start) for the messages; it is written once the lock is held and removed before it is freed.
A process that already holds the lock takes it again without waiting (nested calls).
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any, cast

from noam.core.clock import Clock, SystemClock

LOCK_FILE = "heavy.lock"
HOLDER_FILE = "heavy.json"

_held: dict[Path, int] = {}  # lock path -> depth, in this process


class HeavyBusy(Exception):
    """Another heavy command holds the lock and the caller asked not to wait."""


def lock_path(data_root: Path) -> Path:
    return data_root / "tmp" / LOCK_FILE


def holder(data_root: Path) -> dict[str, Any] | None:
    """What the holder wrote about itself; None if nothing readable."""
    try:
        value: Any = json.loads((data_root / "tmp" / HOLDER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict):
        return None
    return {str(k): v for k, v in cast(dict[Any, Any], value).items()}


def describe(data_root: Path) -> str:
    """The sentence of the messages: which heavy command runs."""
    h = holder(data_root)
    if h is None:
        return "une autre commande lourde tourne"
    return (
        f"une autre commande lourde tourne : {h.get('what', '?')} "
        f"(pid {h.get('pid', '?')}, depuis {h.get('started_at', '?')})"
    )


def _try_lock(f: IO[bytes]) -> bool:
    if sys.platform == "win32":
        import msvcrt

        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True
    import fcntl

    try:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def _unlock(f: IO[bytes]) -> None:
    if sys.platform == "win32":
        import msvcrt

        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(f.fileno(), fcntl.LOCK_UN)


@contextmanager
def heavy_lock(
    data_root: Path,
    what: str,
    *,
    wait: bool = True,
    on_wait: Callable[[str], None] | None = None,
    check: Callable[[], None] | None = None,
    poll: float = 1.0,
    clock: Clock | None = None,
) -> Generator[None]:
    """Hold the heavy-command lock of `data_root` for the block.

    Busy: with `wait`, `on_wait` gets the message once, then `check` is called at each `poll`
    (it may raise, e.g. to cancel a job); without `wait`, HeavyBusy is raised at once.
    """
    path = lock_path(data_root).resolve()
    if _held.get(path, 0) > 0:
        _held[path] += 1
        try:
            yield
        finally:
            _held[path] -= 1
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    info = path.with_name(HOLDER_FILE)
    with path.open("a+b") as f:
        told = False
        while not _try_lock(f):
            if not wait:
                raise HeavyBusy(f"{describe(data_root)} ; relancez quand elle sera finie.")
            if not told and on_wait is not None:
                on_wait(f"{describe(data_root)} : attente de sa fin…")
                told = True
            if check is not None:
                check()
            time.sleep(poll)
        try:
            started = (clock or SystemClock()).now().isoformat(timespec="seconds")
            info.write_text(
                json.dumps({"what": what, "pid": os.getpid(), "started_at": started}),
                encoding="utf-8",
            )
            _held[path] = 1
            yield
        finally:
            _held.pop(path, None)
            info.unlink(missing_ok=True)
            _unlock(f)
