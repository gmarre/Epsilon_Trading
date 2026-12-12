"""Run logs: console + file in DATA_ROOT/logs, as the S1 kit did."""

from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from noam.core.clock import Clock

LOG_FORMAT = "%(asctime)s %(levelname)-7s %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


def human_size(n_bytes: float) -> str:
    """Size in GB, kit format: '46.74 Go'."""
    return f"{n_bytes / 1e9:,.2f} Go"


def human_duration(seconds: float) -> str:
    """Duration, kit format: '1h02m03s' or '2m03s'."""
    total = int(max(0.0, seconds))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}h{minutes:02d}m{secs:02d}s" if hours else f"{minutes}m{secs:02d}s"


@contextmanager
def run_logger(
    name: str, logs_dir: Path | None, clock: Clock, *, console: bool = True
) -> Iterator[logging.Logger]:
    """Logger writing to stdout and, if `logs_dir` is given, to `<logs_dir>/<name>_<ts>.log`.

    Handlers are closed on exit (Windows cannot delete an open log file).
    """
    stamp = clock.now().astimezone().strftime("%Y%m%d_%H%M%S")
    logger = logging.getLogger(f"noam.ingest.{name}.{stamp}.{id(clock)}")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    formatter = logging.Formatter(LOG_FORMAT, DATE_FORMAT)
    handlers: list[logging.Handler] = []
    if console:
        handlers.append(logging.StreamHandler(sys.stdout))
    if logs_dir is not None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(logs_dir / f"{name}_{stamp}.log", encoding="utf-8"))
    for handler in handlers:
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    try:
        yield logger
    finally:
        for handler in handlers:
            logger.removeHandler(handler)
            handler.close()
