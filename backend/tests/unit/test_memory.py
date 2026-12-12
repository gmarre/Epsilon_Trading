from __future__ import annotations

from noam.data.memory import describe_peak_memory, peak_memory


def test_peak_memory_is_measured() -> None:
    block = bytearray(50 * 2**20)  # 50 MiB touched by the allocation
    peak = peak_memory()
    assert peak is not None
    resident, committed = peak
    assert resident >= len(block) and committed > 0
    assert describe_peak_memory().startswith("pic mémoire : ")
