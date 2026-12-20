"""Paths kept in the data (run registry, manifests): relative to DATA_ROOT, with `/`.

The same DATA_ROOT is read on Windows and on Linux (DEPLOIEMENT_VPS, DEP-01): a path written
as `N:\\...\\NOAM_DATA\\runs\\2` on one machine must still lead to `runs/2` on the other. New
values are written relative; values written before, absolute and in the separators of their
machine, are read back from their first DATA_ROOT folder (`runs`, `features`...).
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

# first-level folders of DATA_ROOT (ARCHITECTURE §2.1)
DATA_FOLDERS = frozenset(
    {"raw", "base", "features", "events", "runs", "dataset", "review", "db", "logs", "tmp"}
)
_SEPARATORS = re.compile(r"[\\/]+")
_DRIVE = re.compile(r"^[A-Za-z]:$")


def stored_path(data_root: Path, path: Path) -> str:
    """`path` as kept in the data: relative to DATA_ROOT with `/`, or absolute if outside."""
    try:
        return PurePosixPath(*path.relative_to(data_root).parts).as_posix()
    except ValueError:
        return path.as_posix()


def data_path(data_root: Path, text: str) -> Path:
    """The path of this machine for a value of `stored_path`, old absolute values included.

    An absolute value from another machine is cut at its first DATA_ROOT folder; one outside
    DATA_ROOT is returned as is, unless one of its folders bears a DATA_ROOT folder name (such
    as `/tmp/...`): it is then read as a value of another machine.
    """
    parts = [p for p in _SEPARATORS.split(text) if p]
    absolute = text.startswith(("/", "\\")) or bool(parts and _DRIVE.match(parts[0]))
    if not absolute:
        return data_root.joinpath(*parts)
    native = Path(text)
    if native.is_absolute() and native.is_relative_to(data_root):
        return native
    for i, part in enumerate(parts):
        if part in DATA_FOLDERS:
            return data_root.joinpath(*parts[i:])
    return native
