from __future__ import annotations

import logging
from datetime import date
from pathlib import Path

import polars as pl
import pytest

from noam.data.events.macro import (
    MACRO_TYPES,
    MacroCalendarError,
    build_macro,
    macro_calendar_path,
    read_macro_calendar,
    render_macro_report,
    repo_macro_calendar,
    summarize,
)

LOG = logging.getLogger("test")
HEADER = "date,time_et,type,source_url,note\n"
FED = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"

# Ten events drawn at random (seed 2026) and checked against their source page.
CHECKED = [
    ("2017-11-01", "14:00", "FOMC"),
    ("2021-01-13", "08:30", "CPI"),
    ("2023-11-14", "08:30", "CPI"),
    ("2024-01-11", "08:30", "CPI"),
    ("2026-03-13", "08:30", "PCE"),
    ("2017-08-11", "08:30", "CPI"),
    ("2019-07-11", "08:30", "CPI"),
    ("2025-05-30", "08:30", "PCE"),
    ("2025-09-17", "14:00", "FOMC"),
    ("2024-09-11", "08:30", "CPI"),
]


def _write(tmp_path: Path, body: str, header: str = HEADER) -> Path:
    path = tmp_path / "macro_calendar.csv"
    path.write_text(header + body, encoding="utf-8", newline="\n")
    return path


def test_reads_and_places_closed_days_on_the_next_session(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        f"2020-04-10,08:30,CPI,{FED},Vendredi saint\n"
        f"2020-04-29,14:00,FOMC,{FED},\n"
        f"2020-08-27,,JACKSON_HOLE,{FED},\n",
    )
    frame = read_macro_calendar(path)
    assert frame["reaction_session"].to_list() == [
        date(2020, 4, 13),
        date(2020, 4, 29),
        date(2020, 8, 27),
    ]
    assert frame["time_et"].to_list() == ["08:30", "14:00", ""]
    assert frame["eve_session"].to_list() == [
        date(2020, 4, 9),
        date(2020, 4, 28),
        date(2020, 8, 26),
    ]
    result = summarize(frame, range(2020, 2021))
    assert result.closed_days == [(date(2020, 4, 10), "CPI")]
    assert (2020, "FOMC", 1) in result.short_years and (2020, "PCE", 0) in result.short_years
    assert "2020-04-10 CPI" in render_macro_report(result)


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (f"2020-13-01,08:30,CPI,{FED},\n", "date invalide"),
        (f"2020-04-29,2pm,FOMC,{FED},\n", "heure invalide"),
        (f"2020-04-29,14:00,ECB,{FED},\n", "type inconnu"),
        ("2020-04-29,14:00,FOMC,,\n", "source absente"),
        (f"2020-04-29,14:00,FOMC,{FED},\n2020-04-29,14:00,FOMC,{FED},\n", "en double"),
        (f"2020-04-29,14:00,FOMC,{FED},\n2020-04-10,08:30,CPI,{FED},\n", "trié"),
    ],
)
def test_rejects_malformed_rows(tmp_path: Path, body: str, message: str) -> None:
    with pytest.raises(MacroCalendarError, match=message):
        read_macro_calendar(_write(tmp_path, body))


def test_rejects_unexpected_columns(tmp_path: Path) -> None:
    with pytest.raises(MacroCalendarError, match="colonnes"):
        read_macro_calendar(
            _write(tmp_path, f"2020-04-29,14:00,FOMC,{FED}\n", "date,time,type,url\n")
        )


def test_build_copies_the_file_unchanged(tmp_path: Path) -> None:
    source = _write(tmp_path, f"2020-04-29,14:00,FOMC,{FED},\n")
    result = build_macro(tmp_path / "data", source=source, log=LOG)
    assert macro_calendar_path(tmp_path / "data").read_bytes() == source.read_bytes()
    assert result.events == 1


def test_repository_calendar_is_valid_and_complete() -> None:
    frame = read_macro_calendar(repo_macro_calendar())
    assert set(frame["type"].unique().to_list()) == set(MACRO_TYPES)
    years = frame.group_by(pl.col("date").dt.year().alias("year")).len()
    assert years["year"].sort().to_list() == list(range(2016, 2027))
    counts = dict(frame.group_by("type").len().iter_rows())
    assert counts == {"FOMC": 87, "CPI": 131, "PCE": 130, "JACKSON_HOLE": 11}
    assert frame.filter(pl.col("source_url") == "").height == 0


def test_repository_calendar_contains_the_checked_events() -> None:
    frame = read_macro_calendar(repo_macro_calendar())
    rows = {
        (d.isoformat(), t, k) for d, t, k in frame.select("date", "time_et", "type").iter_rows()
    }
    assert set(CHECKED) <= rows


def test_repository_calendar_has_only_scheduled_fomc_meetings() -> None:
    fomc = read_macro_calendar(repo_macro_calendar()).filter(pl.col("type") == "FOMC")
    days = set(fomc["date"].to_list())
    # D54: unscheduled meetings, notation votes and the cancelled March 2020 meeting are out.
    for excluded in ("2019-10-04", "2020-03-03", "2020-03-15", "2020-03-18", "2025-08-22"):
        assert date.fromisoformat(excluded) not in days
    assert date(2020, 1, 29) in days and date(2026, 12, 9) in days
    assert set(fomc["time_et"].to_list()) == {"14:00"}
