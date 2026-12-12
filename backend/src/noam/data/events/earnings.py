"""Earnings announcements from SEC EDGAR submissions: 8-K filings with item 2.02 (D31).

Each filing is placed on the XNYS calendar from its acceptance time (`acceptanceDateTime`,
UTC; checked on AAPL, which files at 16:30 New York time):

- `before_open`: accepted before the open of its New York date, or on a closed day (then
  the session is the next one);
- `during_session`: between the open and the close;
- `after_close`: at or after the close; prices react on the next session;
- `unknown`: no acceptance time; treated as before the open of the filing date (D31).

`session` is the session of the announcement and `reaction_session` the first session
whose prices can reflect it. Amendments (8-K/A) are not announcements and are skipped.

Filings are keyed by CIK and mapped to every instrument that carried this CIK in the
snapshots (`base/reference/instrument_ciks.parquet`), within the trading life of the
instrument. Known limits: the actual date can differ from the date announced beforehand
(CR-06, accepted by D31); foreign private issuers (most ADRs) file 6-K reports without
items and have no earnings here.
"""

from __future__ import annotations

import json
import logging
import time
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import NEW_YORK, TradingCalendar, xnys
from noam.data.base.minute import write_partition
from noam.data.base.schemas import EARNINGS_SCHEMA, EVENTS_SCHEMA_VERSION, META_PREFIX
from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import reference_dir
from noam.data.reference.classify import security_class_expr

EARNINGS_ITEM = "2.02"
EARNINGS_FORMS = ("8-K",)
TIMINGS = ("before_open", "during_session", "after_close", "unknown")

FILING_COLUMNS = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filing_date": pl.Date,
    "accepted_at": pl.Datetime("us", "UTC"),
}


def events_dir(data_root: Path) -> Path:
    return data_root / "events"


def earnings_path(data_root: Path) -> Path:
    return events_dir(data_root) / "earnings.parquet"


def _parse_accepted(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _page_rows(cik: str, page: dict[str, Any], since: date) -> list[dict[str, Any]]:
    forms = page.get("form") or []
    rows: list[dict[str, Any]] = []
    for i, form in enumerate(forms):
        items = str((page.get("items") or [""] * len(forms))[i] or "").split(",")
        if form not in EARNINGS_FORMS or EARNINGS_ITEM not in items:
            continue
        filed = date.fromisoformat(page["filingDate"][i])
        if filed < since:
            continue
        accepted = (page.get("acceptanceDateTime") or [None] * len(forms))[i]
        rows.append(
            {
                "cik": cik,
                "accession": (page.get("accessionNumber") or [None] * len(forms))[i],
                "form": form,
                "filing_date": filed,
                "accepted_at": _parse_accepted(accepted),
            }
        )
    return rows


def read_filings(archive: Path, ciks: Iterable[str], since: date) -> pl.DataFrame:
    """8-K item 2.02 filings since `since` for the CIKs (recent page and older pages).

    Members are read in archive order: a large saving on a USB hard disk.
    """
    rows: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive) as z:
        infos = {info.filename: info for info in z.infolist()}
        wanted = [
            (f"{int(c):010d}", infos[f"CIK{int(c):010d}.json"])
            for c in sorted(set(ciks))
            if f"CIK{int(c):010d}.json" in infos
        ]
        extra: list[tuple[str, zipfile.ZipInfo]] = []
        for cik, info in sorted(wanted, key=lambda item: item[1].header_offset):
            data = json.loads(z.read(info))
            filings = data.get("filings") or {}
            rows += _page_rows(cik, filings.get("recent") or {}, since)
            for page in filings.get("files") or []:
                name = page.get("name")
                if name in infos and str(page.get("filingTo", "9999")) >= since.isoformat():
                    extra.append((cik, infos[name]))
        for cik, info in sorted(extra, key=lambda item: item[1].header_offset):
            rows += _page_rows(cik, json.loads(z.read(info)), since)
    return pl.DataFrame(rows, schema=FILING_COLUMNS).unique("accession", keep="first")


def place_on_calendar(filings: pl.DataFrame, calendar: TradingCalendar) -> pl.DataFrame:
    """Add session, reaction_session and timing (rules in the module docstring)."""
    sessions: list[date] = []
    reactions: list[date] = []
    timings: list[str] = []
    for accepted, filed in filings.select("accepted_at", "filing_date").iter_rows():
        if accepted is None:
            day = filed if calendar.is_session(filed) else calendar.next_session(filed)
            sessions.append(day)
            reactions.append(day)
            timings.append("unknown")
            continue
        local = accepted.astimezone(NEW_YORK).date()
        if not calendar.is_session(local):
            day = calendar.next_session(local)
            sessions.append(day)
            reactions.append(day)
            timings.append("before_open")
        elif accepted < calendar.session_open(local):
            sessions.append(local)
            reactions.append(local)
            timings.append("before_open")
        elif accepted < calendar.session_close(local):
            sessions.append(local)
            reactions.append(local)
            timings.append("during_session")
        else:
            sessions.append(local)
            reactions.append(calendar.next_session(local))
            timings.append("after_close")
    return filings.with_columns(
        session=pl.Series(sessions, dtype=pl.Date),
        reaction_session=pl.Series(reactions, dtype=pl.Date),
        timing=pl.Series(timings, dtype=pl.String),
    )


@dataclass
class EarningsResult:
    archive: str
    ciks: int
    filings: int
    rows: int
    per_year: list[tuple[int, int, int, int]] = field(default_factory=list)
    # (year, announcements, instruments with one, universe instruments)
    timing: dict[str, int] = field(default_factory=dict)
    seconds: float = 0.0


def build_earnings(data_root: Path, years: Sequence[int], *, log: logging.Logger) -> EarningsResult:
    started = time.monotonic()
    layout = RawLayout(data_root)
    ref = reference_dir(data_root)
    archives = sorted(layout.sec_dir.glob("*_submissions.zip"))
    if not archives:
        raise FileNotFoundError(f"aucune archive *_submissions.zip dans {layout.sec_dir}")
    if not (ref / "instrument_ciks.parquet").is_file():
        raise FileNotFoundError(
            "base/reference incomplet : lancer d'abord noam data build-reference"
        )
    instruments = pl.read_parquet(ref / "instruments.parquet").filter(
        security_class_expr("type").is_in(["common", "adr"])
    )
    links = pl.read_parquet(ref / "instrument_ciks.parquet").join(
        instruments.select("instrument_id", "first_session", "last_session"), on="instrument_id"
    )
    since = date(min(years), 1, 1)
    ciks = links["cik"].unique().to_list()
    log.info("Lecture de %s pour %d CIK…", archives[-1].name, len(ciks))
    filings = place_on_calendar(read_filings(archives[-1], ciks, since), xnys())
    earnings = (
        filings.join(
            links.select("cik", "instrument_id", "first_session", "last_session"), on="cik"
        )
        .filter(pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")))
        .sort("instrument_id", "session", "accepted_at", nulls_last=True)
        .unique(["instrument_id", "session"], keep="first", maintain_order=True)
        .select(EARNINGS_SCHEMA.names)
    )
    table = earnings.to_arrow().cast(EARNINGS_SCHEMA)
    meta = {
        f"{META_PREFIX}schema_version": str(EVENTS_SCHEMA_VERSION),
        f"{META_PREFIX}source": archives[-1].name,
    }
    write_partition(
        table, earnings_path(data_root), meta, row_group_size=200_000, dictionary_columns=()
    )

    per_year: list[tuple[int, int, int, int]] = []
    for year in years:
        universe_path = ref / "universe" / f"year={year}" / "part.parquet"
        members = (
            pl.read_parquet(universe_path, columns=["instrument_id"])["instrument_id"].unique()
            if universe_path.is_file()
            else pl.Series([], dtype=pl.String)
        )
        in_year = earnings.filter(pl.col("session").dt.year() == year)
        covered = in_year.filter(pl.col("instrument_id").is_in(members.to_list()))
        per_year.append((year, in_year.height, covered["instrument_id"].n_unique(), members.len()))
    result = EarningsResult(
        archive=archives[-1].name,
        ciks=len(ciks),
        filings=filings.height,
        rows=earnings.height,
        per_year=per_year,
        timing=dict(earnings.group_by("timing").len().iter_rows()),
        seconds=time.monotonic() - started,
    )
    return result


def render_earnings_report(result: EarningsResult) -> str:
    lines = [
        f"Earnings (8-K item {EARNINGS_ITEM}, {result.archive}) : {result.filings:,} dépôts "
        f"pour {result.ciks:,} CIK, {result.rows:,} annonces par instrument",
        "Moment : " + ", ".join(f"{k} {result.timing.get(k, 0):,}" for k in TIMINGS),
        f"{'Année':<6} {'Annonces':>9} {"Titres de l'univers avec annonce":>33} {'Univers':>8} "
        f"{'Couverture':>10}",
    ]
    for year, count, covered, members in result.per_year:
        share = covered / members if members else 0.0
        lines.append(f"{year:<6} {count:>9,} {covered:>33,} {members:>8,} {share:>10.0%}")
    return "\n".join(lines)
