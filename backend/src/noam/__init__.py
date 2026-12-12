"""NOAM: funnel-based backtesting and automation platform for US equities."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("noam")
except PackageNotFoundError:  # pragma: no cover - source tree without install
    __version__ = "0.0.0"

__all__ = ["__version__"]
