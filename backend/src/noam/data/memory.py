"""Peak memory of the current process, for the logs of the long builds."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path


class _Counters(ctypes.Structure):
    _fields_ = [  # PROCESS_MEMORY_COUNTERS (psapi.h)
        ("cb", ctypes.c_ulong),
        ("page_fault_count", ctypes.c_ulong),
        ("peak_working_set", ctypes.c_size_t),
        ("working_set", ctypes.c_size_t),
        ("quota_peak_paged_pool", ctypes.c_size_t),
        ("quota_paged_pool", ctypes.c_size_t),
        ("quota_peak_non_paged_pool", ctypes.c_size_t),
        ("quota_non_paged_pool", ctypes.c_size_t),
        ("pagefile_usage", ctypes.c_size_t),
        ("peak_pagefile_usage", ctypes.c_size_t),
    ]


def peak_memory() -> tuple[int, int] | None:
    """(peak resident bytes, peak committed bytes) of this process, None if unknown.

    Committed memory beyond the RAM goes to the page file (on C: under Windows).
    """
    if sys.platform == "win32":
        windll = getattr(ctypes, "windll")  # noqa: B009 - Windows only
        counters = _Counters()
        counters.cb = ctypes.sizeof(counters)
        get_process = windll.kernel32.GetCurrentProcess
        get_process.restype = ctypes.c_void_p  # pseudo-handle -1: 64 bits on x64
        get_info = windll.psapi.GetProcessMemoryInfo
        get_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Counters), ctypes.c_ulong]
        get_info.restype = ctypes.c_int
        if not get_info(get_process(), ctypes.byref(counters), counters.cb):
            return None
        return int(counters.peak_working_set), int(counters.peak_pagefile_usage)
    import resource

    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    resident = peak if sys.platform == "darwin" else peak * 1024
    return resident, resident


def describe_peak_memory() -> str:
    peak = peak_memory()
    if peak is None:
        return "pic mémoire inconnu"
    resident, committed = peak
    return f"pic mémoire : {resident / 2**30:.1f} Go en RAM, {committed / 2**30:.1f} Go engagés"


def current_memory() -> int | None:
    """Resident bytes of this process now (Linux only), None elsewhere."""
    try:
        pages = int(Path("/proc/self/statm").read_text("ascii").split()[1])
    except (OSError, ValueError, IndexError):
        return None
    import os

    return pages * os.sysconf("SC_PAGE_SIZE")


def release_free_memory() -> None:
    """Gives back to the system the memory Python has freed (glibc keeps it otherwise, and the
    allocator of Polars cannot use it). Does nothing outside glibc."""
    if sys.platform != "linux":
        return
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except (OSError, AttributeError):
        return


def describe_memory() -> str:
    """The peak and, on Linux, the resident memory now."""
    now = current_memory()
    peak = describe_peak_memory()
    return peak if now is None else f"{peak} ; maintenant {now / 2**30:.1f} Go"
