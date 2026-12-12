from __future__ import annotations

import gzip
import logging
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from fixtures.ingest_factory import (
    build_raw_archive,
    csv_gz,
    nyse_sessions,
    snapshot_tree,
)
from noam.core.clock import FixedClock
from noam.data.ingest.integrity import (
    PresentFile,
    check_gzip,
    run_integrity,
    select_minute_sample,
)
from noam.data.ingest.integrity import nyse_sessions as nyse_sessions_impl
from noam.data.ingest.layout import RawLayout

CLOCK = FixedClock(datetime(2026, 12, 11, 18, 30, tzinfo=UTC))
LOG = logging.getLogger("test.integrity")
START = date(2017, 1, 1)
JAN_2024 = nyse_sessions("2024-01-01", "2024-01-31")  # 21 sessions (Jan 1 and MLK day closed)


def run(layout: RawLayout, **kwargs: object) -> tuple[str, bool]:
    result = run_integrity(layout, start_date=START, clock=CLOCK, log=LOG, **kwargs)  # type: ignore[arg-type]
    return result.text, result.ok


# --- gzip check -----------------------------------------------------------------------------


def test_check_gzip_accepts_valid_file(tmp_path: Path) -> None:
    path = tmp_path / "ok.csv.gz"
    path.write_bytes(csv_gz(3))
    assert check_gzip(path, full=False) is None
    assert check_gzip(path, full=True) is None


def test_check_gzip_rejects_unexpected_header(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv.gz"
    path.write_bytes(csv_gz(3, header="ticker,price"))
    err = check_gzip(path, full=True)
    assert err is not None and err.startswith("en-tête inattendu")


@pytest.mark.parametrize("full", [False, True])
def test_check_gzip_rejects_file_without_data(tmp_path: Path, full: bool) -> None:
    path = tmp_path / "empty.csv.gz"
    path.write_bytes(csv_gz(0))
    assert check_gzip(path, full=full) == "aucune ligne de données"


def test_check_gzip_detects_truncation_only_in_full_mode(tmp_path: Path) -> None:
    payload = gzip.compress(
        (
            "\n".join(
                ["ticker,volume,open,close,high,low,window_start,transactions"]
                + [f"T{i},1,1,1,1,1,{i},1" for i in range(20000)]
            )
        ).encode()
    )
    path = tmp_path / "truncated.csv.gz"
    path.write_bytes(payload[: len(payload) // 2])
    assert check_gzip(path, full=False) is None  # header and first row are readable
    err = check_gzip(path, full=True)
    assert err is not None and err.startswith("gzip illisible ou tronqué")


def test_check_gzip_rejects_non_gzip(tmp_path: Path) -> None:
    path = tmp_path / "plain.csv.gz"
    path.write_bytes(b"ticker,volume\n")
    err = check_gzip(path, full=False)
    assert err is not None and err.startswith("gzip illisible ou tronqué")


def test_check_gzip_rejects_invalid_utf8_in_full_mode(tmp_path: Path) -> None:
    header = b"ticker,volume,open,close,high,low,window_start,transactions\n"
    path = tmp_path / "latin1.csv.gz"
    path.write_bytes(gzip.compress(header + b"\xe9t\xe9,1,1,1,1,1,1,1\n"))
    err = check_gzip(path, full=True)
    assert err is not None and "illisible" in err


# --- minute sampling ------------------------------------------------------------------------


def test_minute_sample_takes_middle_file_and_small_files_per_month(tmp_path: Path) -> None:
    files = [PresentFile(date(2024, 1, d), tmp_path / f"{d}", 1000) for d in range(2, 12)]
    files[2] = PresentFile(files[2].session, files[2].path, 100)  # < 50 % of median: suspect
    files += [PresentFile(date(2024, 2, d), tmp_path / f"f{d}", 1000) for d in range(1, 4)]
    sample = select_minute_sample(files)
    assert [p.session for p in sample] == [date(2024, 1, 4), date(2024, 1, 7), date(2024, 2, 2)]


# --- full report ----------------------------------------------------------------------------


def test_report_ok_matches_kit_format(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024)
    text, ok = run(archive.layout)
    local = CLOCK.now().astimezone()
    vol_day = sum(o.size for o in archive.objects["day"])
    assert ok
    assert text.splitlines() == [
        f"Rapport d'intégrité NOAM — {local:%Y-%m-%d %H:%M}",
        f"DATA_ROOT = {tmp_path}",
        "",
        "[day] période 2024-01-02 → 2024-01-31",
        f"  fichiers chez Massive : 21 ; présents et complets : 21 ({vol_day / 1e9:,.2f} Go)",
        "  manquants : 0 ",
        "  taille différente : 0 ",
        "  fichiers .part restants : 0",
        "  gzip contrôlés : 21 ; illisibles : 0 ",
        "  séances NYSE sans fichier chez Massive : 0 ",
        "",
        "[minute] période 2024-01-02 → 2024-01-31",
        f"  fichiers chez Massive : 21 ; présents et complets : 21 ({vol_day / 1e9:,.2f} Go)",
        "  manquants : 0 ",
        "  taille différente : 0 ",
        "  fichiers .part restants : 0",
        "  gzip contrôlés : 1 ; illisibles : 0 ",
        "  séances NYSE sans fichier chez Massive : 0 ",
        "",
        "[référentiel] 4 fichiers, 2 instantanés mensuels",
        "[CBOE] 1 fichier(s)",
        "[SEC] 3 fichier(s)",
        "",
        "RÉSULTAT : OK",
    ]


def test_full_mode_checks_every_minute_file(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024)
    text, ok = run(archive.layout, full=True)
    assert ok
    assert text.count("gzip contrôlés : 21 ; illisibles : 0") == 2


def test_parallel_workers_give_same_report(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024)
    serial, _ = run(archive.layout, full=True, workers=1, write_report=False)
    parallel, _ = run(archive.layout, full=True, workers=2, write_report=False)
    assert serial == parallel


def test_report_written_to_logs_and_raw_untouched(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024)
    before = snapshot_tree(archive.layout.raw)
    result = run_integrity(archive.layout, start_date=START, full=True, clock=CLOCK, log=LOG)
    assert snapshot_tree(archive.layout.raw) == before
    assert result.report_path is not None
    assert result.report_path.parent == tmp_path / "logs"
    assert result.report_path.name.startswith("rapport_integrite_")
    assert result.report_path.read_text(encoding="utf-8") == result.text


def test_detects_missing_mismatch_part_and_unreadable(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024, datasets=("day",))
    s = JAN_2024
    archive.path("day", s[0]).unlink()  # missing
    archive.path("day", s[1]).write_bytes(csv_gz(50))  # size mismatch
    corrupt = archive.path("day", s[2])
    corrupt.write_bytes(b"x" * corrupt.stat().st_size)  # same size, not gzip
    (archive.path("day", s[3]).parent / "2024-01-05.csv.gz.part").write_bytes(b"")
    text, ok = run(archive.layout, datasets=("day",))
    assert not ok
    assert f"  manquants : 1 ({s[0]})" in text
    assert f"  taille différente : 1 ({s[1]})" in text
    assert "  fichiers .part restants : 1" in text
    assert f"  gzip contrôlés : 19 ; illisibles : 1 ({s[2]})" in text
    assert f"    {s[2]} : gzip illisible ou tronqué" in text
    assert text.endswith(
        "RÉSULTAT : PROBLÈMES À CORRIGER (relance noam data download ; "
        "--repair pour remplacer les fichiers de taille différente)"
    )


def test_reports_nyse_sessions_absent_from_listing(tmp_path: Path) -> None:
    sessions = [d for d in JAN_2024 if d != date(2024, 1, 10)]
    archive = build_raw_archive(tmp_path, sessions, datasets=("day",))
    text, ok = run(archive.layout, datasets=("day",))
    assert ok  # information only, as in the kit
    assert "  séances NYSE sans fichier chez Massive : 1 (2024-01-10)" in text


def test_extract_lists_five_dates_then_ellipsis(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024, datasets=("day",))
    for session in JAN_2024[:7]:
        archive.path("day", session).unlink()
    text, _ = run(archive.layout, datasets=("day",))
    first5 = ", ".join(d.isoformat() for d in JAN_2024[:5])
    assert f"  manquants : 7 ({first5}, …)" in text


def test_listing_filtered_by_start_date(tmp_path: Path) -> None:
    archive = build_raw_archive(tmp_path, JAN_2024, datasets=("day",))
    result = run_integrity(
        archive.layout,
        start_date=date(2024, 1, 16),
        datasets=("day",),
        clock=CLOCK,
        log=LOG,
        write_report=False,
    )
    assert "[day] période 2024-01-16 → 2024-01-31" in result.text
    assert "fichiers chez Massive : 12 ;" in result.text


def test_missing_listing_is_reported(tmp_path: Path) -> None:
    layout = RawLayout(tmp_path)
    text, ok = run(layout, datasets=("minute",), write_report=False)
    assert not ok
    assert "[minute] pas de listing S3 : lance d'abord noam data download" in text
    assert "[référentiel] 0 fichiers, 0 instantanés mensuels" in text


def test_nyse_sessions_accepts_non_session_bounds_and_known_closures() -> None:
    sessions = nyse_sessions_impl(date(2018, 12, 1), date(2018, 12, 9))  # Saturday → Sunday
    assert sessions is not None
    assert date(2018, 12, 5) not in sessions  # Bush national day of mourning
    assert date(2018, 12, 4) in sessions
    jan_2025 = nyse_sessions_impl(date(2025, 1, 1), date(2025, 1, 12))
    assert jan_2025 is not None
    assert date(2025, 1, 9) not in jan_2025  # Carter national day of mourning


def test_nyse_session_count_matches_kit_period() -> None:
    sessions = nyse_sessions_impl(date(2017, 1, 3), date(2026, 12, 4))
    assert sessions is not None
    assert len(sessions) == 2495
