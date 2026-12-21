"""Earnings announcements from SEC EDGAR submissions: 8-K filings with item 2.02 (D31).

Each filing is placed on the XNYS calendar from its acceptance time (`acceptanceDateTime`,
UTC; checked on AAPL, which files at 16:30 New York time):

- `before_open`: accepted before the open of its New York date, or on a closed day (then
  the session is the next one);
- `during_session`: between the open and the close;
- `after_close`: at or after the close; prices react on the next session;
- `unknown`: no acceptance time; treated as before the open of the filing date (D31).

`session` is the session of the announcement and `reaction_session` the first session
whose prices can reflect it. Amendments (8-K/A, 10-Q/A) are not announcements and are
skipped.

Approximate dates (`proxy`, earnings_proxy): a 10-Q or 10-K with no 8-K 2.02 of the same
CIK within 75 days before or 5 days after it stands for the announcement of a company that
publishes its results without an 8-K 2.02. The guards widen their window around it.

Foreign private issuers (6-K: D58 and owner decision of 2026-12-13): a 6-K whose primary
document (or exhibit 99.1), downloaded by `noam data download --source sec-6k` (and
`sec-6k-exhibits`), announces results (`events.sixk`) is an announcement of source
`6k_exhibit`, stored at the session of the 6-K itself. The 6-K often comes after the press
release (one session late for 12 of the 40 announcements of the 2024 test ADRs): the
guards use `guard_dates`, which moves it `sixk_shift_sessions` sessions earlier (HR-04 and
HR-05 in config/hard_rules.yaml) and then treats it as an exact date.

Filings are keyed by CIK and mapped to the instruments through the corrected links of D85
(`base/reference/instrument_ciks_v2.parquet`), within the trading life of the instrument and
the window of the link (a former company's announcements stop at the change of company).
Known limits: the actual date can differ from the date announced beforehand
(CR-06, accepted by D31); 6-K reports have no items and are only read where downloaded.
"""

from __future__ import annotations

import json
import logging
import time
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import NEW_YORK, TradingCalendar, xnys
from noam.data.base.minute import write_partition
from noam.data.base.schemas import EARNINGS_SCHEMA, EVENTS_SCHEMA_VERSION, META_PREFIX
from noam.data.events.sixk import CLUSTER_DAYS, SIXK_FORMS, SixKScan, sixk_announcements
from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import reference_dir
from noam.data.reference.classify import security_class_expr
from noam.data.reference.links import read_links_v2, within_window

EARNINGS_ITEM = "2.02"
EARNINGS_FORMS = ("8-K",)
PERIODIC_FORMS = ("10-Q", "10-K")
# A 10-Q / 10-K is an approximate date (earnings_proxy) when the CIK has no 8-K 2.02 within
# [filing - PROXY_LOOKBACK, filing + PROXY_LOOKAHEAD] (gap measured on the real base: ADR 0010).
PROXY_LOOKBACK = timedelta(days=75)
PROXY_LOOKAHEAD = timedelta(days=5)
SOURCE_8K = "8k_202"
SOURCE_PROXY = "10q_proxy"
SOURCE_6K = "6k_exhibit"
SOURCES = (SOURCE_8K, SOURCE_PROXY, SOURCE_6K)
SOURCE_RANK = {SOURCE_8K: 0, SOURCE_6K: 1, SOURCE_PROXY: 2}  # kept first at the same session
TIMINGS = ("before_open", "during_session", "after_close", "unknown")

FILING_COLUMNS = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filing_date": pl.Date,
    "accepted_at": pl.Datetime("us", "UTC"),
    "source": pl.String,
}


def events_dir(data_root: Path) -> Path:
    return data_root / "events"


V1_NAME = "earnings.parquet"  # before the corrected links of D85 (kept)
V2_NAME = "earnings_v2.parquet"


def earnings_path(data_root: Path) -> Path:
    return events_dir(data_root) / V2_NAME


def sixk_flags_path(data_root: Path) -> Path:
    """Cache of the 6-K classification (regenerable)."""
    return events_dir(data_root) / "sixk_flags.parquet"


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
        if form in EARNINGS_FORMS and EARNINGS_ITEM in items:
            source = SOURCE_8K
        elif form in PERIODIC_FORMS:
            source = SOURCE_PROXY
        elif form in SIXK_FORMS:
            source = SOURCE_6K  # kept only if its primary document announces results
        else:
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
                "source": source,
            }
        )
    return rows


def read_filings(archive: Path, ciks: Iterable[str], since: date) -> pl.DataFrame:
    """8-K item 2.02, 10-Q, 10-K and 6-K filings since `since` for the CIKs (all pages).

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


def select_announcements(filings: pl.DataFrame) -> pl.DataFrame:
    """8-K 2.02 filings, plus the 10-Q / 10-K filings with no 8-K 2.02 of the same CIK
    within [filing - PROXY_LOOKBACK, filing + PROXY_LOOKAHEAD] (approximate dates)."""
    eight = filings.filter(pl.col("source") == SOURCE_8K)
    periodic = filings.filter(pl.col("source") == SOURCE_PROXY).sort("filing_date")
    dates = eight.select("cik", pl.col("filing_date").alias("near")).sort("near")
    before = periodic.join_asof(
        dates,
        left_on="filing_date",
        right_on="near",
        by="cik",
        strategy="backward",
        check_sortedness=False,
    ).rename({"near": "before"})
    around = before.join_asof(
        dates,
        left_on="filing_date",
        right_on="near",
        by="cik",
        strategy="forward",
        check_sortedness=False,
    ).rename({"near": "after"})
    covered = ((pl.col("filing_date") - pl.col("before")) <= PROXY_LOOKBACK).fill_null(False) | (
        (pl.col("after") - pl.col("filing_date")) <= PROXY_LOOKAHEAD
    ).fill_null(False)
    proxies = around.filter(~covered).select(filings.columns)
    return pl.concat([eight, proxies])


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
    sources: dict[str, int] = field(default_factory=dict)
    sixk: SixKScan = field(default_factory=SixKScan)
    seconds: float = 0.0


def build_earnings(data_root: Path, years: Sequence[int], *, log: logging.Logger) -> EarningsResult:
    started = time.monotonic()
    layout = RawLayout(data_root)
    ref = reference_dir(data_root)
    archives = sorted(layout.sec_dir.glob("*_submissions.zip"))
    if not archives:
        raise FileNotFoundError(f"aucune archive *_submissions.zip dans {layout.sec_dir}")
    instruments = pl.read_parquet(ref / "instruments.parquet").filter(
        security_class_expr("type").is_in(["common", "adr"])
    )
    links = read_links_v2(ref).join(
        instruments.select("instrument_id", "first_session", "last_session"), on="instrument_id"
    )
    since = date(min(years), 1, 1)
    ciks = links["cik"].unique().to_list()
    log.info("Lecture de %s pour %d CIK…", archives[-1].name, len(ciks))
    raw_filings = read_filings(archives[-1], ciks, since)
    sixk, scan = sixk_announcements(
        layout, raw_filings.filter(pl.col("source") == SOURCE_6K), sixk_flags_path(data_root)
    )
    log.info(
        "6-K : %d documents sur %d dépôts (%d lus, les autres en cache), %d annonces.",
        scan.documents,
        scan.filings,
        scan.classified,
        scan.announcements,
    )
    filings = place_on_calendar(pl.concat([select_announcements(raw_filings), sixk]), xnys())
    earnings = (
        filings.join(
            links.select(
                "cik", "instrument_id", "first_session", "last_session", "valid_from", "valid_to"
            ),
            on="cik",
        )
        .filter(pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")))
        .filter(within_window("session"))
        .with_columns(proxy=pl.col("source") == SOURCE_PROXY)
        # One row per (instrument, session): an 8-K 2.02 wins over a 6-K, a 6-K over an
        # approximate date.
        .with_columns(rank=pl.col("source").replace_strict(SOURCE_RANK, return_dtype=pl.Int8))
        .sort("instrument_id", "session", "rank", "accepted_at", nulls_last=True)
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
        sources=dict(earnings.group_by("source").len().iter_rows()),
        sixk=scan,
        seconds=time.monotonic() - started,
    )
    return result


def render_earnings_report(result: EarningsResult) -> str:
    lines = [
        f"Earnings (8-K item {EARNINGS_ITEM} et repli 10-Q/10-K, {result.archive}) : "
        f"{result.filings:,} dépôts "
        f"pour {result.ciks:,} CIK, {result.rows:,} annonces par instrument",
        "Moment : " + ", ".join(f"{k} {result.timing.get(k, 0):,}" for k in TIMINGS),
        "Source : "
        + ", ".join(f"{k} {result.sources.get(k, 0):,}" for k in SOURCES)
        + f" (dates approchées, earnings_proxy : 10-Q/10-K sans 8-K 2.02 à -{PROXY_LOOKBACK.days}"
        f"/+{PROXY_LOOKAHEAD.days} jours ; 6-K : date du dépôt, avancée par les garde-fous)",
        f"6-K : {result.sixk.documents:,} documents (raw/sec/6k) sur {result.sixk.filings:,} "
        f"dépôts, {result.sixk.flagged:,} classés résultats, {result.sixk.announcements:,} "
        f"annonces après retrait des suites à {CLUSTER_DAYS.days} jours",
        f"{'Année':<6} {'Annonces':>9} {"Titres de l'univers avec annonce":>33} {'Univers':>8} "
        f"{'Couverture':>10}",
    ]
    for year, count, covered, members in result.per_year:
        share = covered / members if members else 0.0
        lines.append(f"{year:<6} {count:>9,} {covered:>33,} {members:>8,} {share:>10.0%}")
    return "\n".join(lines)


def guard_dates(
    earnings: pl.DataFrame, *, sixk_shift_sessions: int, calendar: TradingCalendar
) -> pl.DataFrame:
    """Announcement dates as the guards see them (HR-04, HR-05; owner decision of 2026-12-13).

    A `6k_exhibit` row is moved `sixk_shift_sessions` sessions earlier than the reaction
    session of its 6-K and treated as an exact date announced before that session opens
    (`session` = `reaction_session` = the moved session, timing `before_open`): HR-04 then
    blocks the days before it and HR-05 exits at the close of the session before. Other rows
    are unchanged. `shifted` gives the number of sessions moved.
    """
    if sixk_shift_sessions < 0:
        raise ValueError("sixk_shift_sessions must be >= 0")

    def back(day: date) -> date:
        for _ in range(sixk_shift_sessions):
            day = calendar.previous_session(day)
        return day

    is_6k = pl.col("source") == SOURCE_6K
    moved = earnings["reaction_session"].map_elements(back, return_dtype=pl.Date)
    return (
        earnings.with_columns(moved=moved)
        .with_columns(
            session=pl.when(is_6k).then(pl.col("moved")).otherwise(pl.col("session")),
            reaction_session=pl.when(is_6k)
            .then(pl.col("moved"))
            .otherwise(pl.col("reaction_session")),
            timing=pl.when(is_6k).then(pl.lit("before_open")).otherwise(pl.col("timing")),
            shifted=pl.when(is_6k).then(sixk_shift_sessions).otherwise(0).cast(pl.Int32),
        )
        .drop("moved")
    )
