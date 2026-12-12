"""Macro calendar: scheduled FOMC, CPI, PCE and Jackson Hole events, 2016 onward (D31, D54).

The calendar is versioned in the repository (`config/macro_calendar.csv`), one row per
event with the official page it was read from, and copied unchanged into
`DATA_ROOT/events/`. Only events scheduled and known in advance are listed: no
unscheduled meeting, notation vote or cancelled meeting (D54). A release moved by a
government shutdown keeps its actual date, announced before it (column `note`).

Columns: `date` (New York date of the event), `time_et` (`HH:MM`, empty when the source
gives no time), `type`, `source_url`, `note`. A release can fall on a closed day (Good
Friday): `reaction_session` is then the next session, and `eve_session`, the session HR-03
blocks, the last one before it.
"""

from __future__ import annotations

import logging
import re
import shutil
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar, xnys
from noam.data.events.earnings import events_dir
from noam.settings import REPO_ROOT

MACRO_TYPES = ("FOMC", "CPI", "PCE", "JACKSON_HOLE")
MACRO_COLUMNS = ("date", "time_et", "type", "source_url", "note")
MACRO_FILE = "macro_calendar.csv"
TIME_PATTERN = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
# Expected events per full year; fewer is reported (cancelled or merged releases).
EXPECTED_PER_YEAR = {"FOMC": 8, "CPI": 12, "PCE": 12, "JACKSON_HOLE": 1}


class MacroCalendarError(ValueError):
    """The macro calendar file is malformed."""


def repo_macro_calendar() -> Path:
    return REPO_ROOT / "config" / MACRO_FILE


def macro_calendar_path(data_root: Path) -> Path:
    return events_dir(data_root) / MACRO_FILE


def read_macro_calendar(path: Path, calendar: TradingCalendar | None = None) -> pl.DataFrame:
    """Read and validate the calendar; adds `reaction_session` (first session at or after the
    event) and `eve_session` (last session strictly before it, blocked by HR-03)."""
    frame = pl.read_csv(path, infer_schema=False).fill_null("")
    if tuple(frame.columns) != MACRO_COLUMNS:
        raise MacroCalendarError(f"colonnes attendues {MACRO_COLUMNS}, lues {tuple(frame.columns)}")
    errors: list[str] = []
    dates = frame["date"].str.to_date("%Y-%m-%d", strict=False)
    for line, (raw, parsed) in enumerate(zip(frame["date"], dates, strict=True), start=2):
        if parsed is None:
            errors.append(f"ligne {line} : date invalide {raw!r}")
    for line, value in enumerate(frame["time_et"], start=2):
        if value and not TIME_PATTERN.match(value):
            errors.append(f"ligne {line} : heure invalide {value!r}")
    for line, value in enumerate(frame["type"], start=2):
        if value not in MACRO_TYPES:
            errors.append(f"ligne {line} : type inconnu {value!r}")
    for line, value in enumerate(frame["source_url"], start=2):
        if not value.startswith("https://"):
            errors.append(f"ligne {line} : source absente ou non https {value!r}")
    if errors:
        raise MacroCalendarError("\n".join(errors))
    frame = frame.with_columns(dates.alias("date"))
    duplicated = frame.filter(pl.struct("date", "type").is_duplicated())
    if duplicated.height:
        raise MacroCalendarError(f"événements en double : {duplicated.rows()}")
    if not frame["date"].is_sorted():
        raise MacroCalendarError("le fichier doit être trié par date")
    cal = calendar or xnys()
    days: list[date] = frame["date"].to_list()
    reaction = [day if cal.is_session(day) else cal.next_session(day) for day in days]
    # HR-03 blocks the last session strictly before the event, also for a closed day.
    eve = [cal.previous_session(day) for day in days]
    return frame.with_columns(
        pl.Series("reaction_session", reaction, dtype=pl.Date),
        pl.Series("eve_session", eve, dtype=pl.Date),
    )


@dataclass
class MacroResult:
    events: int
    by_type: dict[str, int]
    first: date
    last: date
    closed_days: list[tuple[date, str]]
    short_years: list[tuple[int, str, int]]
    notes: list[tuple[date, str, str]] = field(default_factory=list)


def summarize(frame: pl.DataFrame, years: range) -> MacroResult:
    counts = Counter(zip(frame["date"].dt.year().to_list(), frame["type"].to_list(), strict=True))
    short = [
        (year, kind, counts.get((year, kind), 0))
        for year in years
        for kind, expected in EXPECTED_PER_YEAR.items()
        if counts.get((year, kind), 0) < expected
    ]
    closed = frame.filter(pl.col("date") != pl.col("reaction_session"))
    noted = frame.filter(pl.col("note") != "")
    return MacroResult(
        events=frame.height,
        by_type=dict(Counter(frame["type"].to_list())),
        first=min(frame["date"].to_list()),
        last=max(frame["date"].to_list()),
        closed_days=list(zip(closed["date"].to_list(), closed["type"].to_list(), strict=True)),
        short_years=short,
        notes=list(noted.select("date", "type", "note").iter_rows()),
    )


def build_macro(data_root: Path, *, source: Path | None = None, log: logging.Logger) -> MacroResult:
    """Validate the versioned calendar and copy it unchanged into DATA_ROOT/events/."""
    path = source or repo_macro_calendar()
    frame = read_macro_calendar(path)
    first, last = frame["date"].min(), frame["date"].max()
    assert isinstance(first, date) and isinstance(last, date)
    result = summarize(frame, range(first.year, last.year + 1))
    target = macro_calendar_path(data_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, target)
    log.info("Calendrier macro copié : %s → %s", path, target)
    return result


def render_macro_report(result: MacroResult) -> str:
    lines = [
        f"Calendrier macro : {result.events} événements, {result.first} → {result.last}",
        "  " + ", ".join(f"{kind} {result.by_type.get(kind, 0)}" for kind in MACRO_TYPES),
        "Années incomplètes (événements annulés, regroupés ou à venir) :",
    ]
    lines += [f"  {year} {kind} : {count}" for year, kind, count in result.short_years] or [
        "  aucune"
    ]
    lines.append("Événements un jour de bourse fermée (réaction à la séance suivante) :")
    lines += [f"  {day} {kind}" for day, kind in result.closed_days] or ["  aucun"]
    lines.append("Notes :")
    lines += [f"  {day} {kind} : {note}" for day, kind, note in result.notes] or ["  aucune"]
    return "\n".join(lines)
