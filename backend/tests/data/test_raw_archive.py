"""Checks on the real raw archive under DATA_ROOT (skipped when it is not mounted, or when
the raw bars are not on this machine)."""

from __future__ import annotations

import logging
import re

import pytest

from noam.core.clock import SystemClock
from noam.data.ingest.integrity import run_integrity
from noam.data.ingest.layout import RawLayout
from noam.settings import get_settings

pytestmark = pytest.mark.data

MIN_SESSIONS = 2495  # 2017-01-03 → 2026-12-04, kit S1 report of 2026-12-11; grows with updates


def test_raw_archive_quick_integrity() -> None:
    settings = get_settings()
    layout = RawLayout(settings.data_root)
    if not layout.dataset_dir("day").is_dir():
        # the VPS keeps raw/ in the object storage only (DEPLOIEMENT_VPS, principle 2); it may
        # hold a copy of raw/massive/reference for `noam data build-reference`, not the bars
        pytest.skip("the raw bars are not on this machine")
    result = run_integrity(
        layout,
        start_date=settings.data_start_date,
        workers=4,
        clock=SystemClock(),
        log=logging.getLogger("test.data.integrity"),
        write_report=False,
    )
    assert result.ok, result.text
    listed = [int(n) for n in re.findall(r"fichiers chez Massive : (\d+) ;", result.text)]
    assert len(listed) == 2
    assert all(n >= MIN_SESSIONS for n in listed)
    assert result.text.count("séances NYSE sans fichier chez Massive : 0 ") == 2
