"""Checks on the real raw archive under DATA_ROOT (skipped when it is not mounted)."""

from __future__ import annotations

import logging

import pytest

from noam.core.clock import SystemClock
from noam.data.ingest.integrity import run_integrity
from noam.data.ingest.layout import RawLayout
from noam.settings import get_settings

pytestmark = pytest.mark.data

EXPECTED_SESSIONS = 2495  # 2017-01-03 → 2026-12-04, kit S1 report of 2026-12-11


def test_raw_archive_quick_integrity() -> None:
    settings = get_settings()
    result = run_integrity(
        RawLayout(settings.data_root),
        start_date=settings.data_start_date,
        workers=4,
        clock=SystemClock(),
        log=logging.getLogger("test.data.integrity"),
        write_report=False,
    )
    assert result.ok, result.text
    assert result.text.count(f"fichiers chez Massive : {EXPECTED_SESSIONS} ;") == 2
    assert result.text.count("séances NYSE sans fichier chez Massive : 0 ") == 2
