"""6-K reports of foreign private issuers as a source of earnings dates (D52, option B).

Scope set by the owner: issuers that file 6-K and whose instrument passes NOAM's technical
filters at least once in the period (C > AVGC20 > AVGC50 > AVGC200 and ADR20 > 4, on a
session where it is in the universe). The plan lists their 6-K filings from
LOOKBACK days before the first year (unknown-date window of HR-04); with `window`, only those
filed within `window` days of a session where an instrument of the same CIK passes the filters
(scope chosen by the owner, D58: about a third of the filings).

Classification (`is_earnings_text`): the primary document of a 6-K is a cover page followed
by the list or the text of its exhibits. The cover and the signature boilerplate are removed,
and the first BODY_CHARS characters of what remains are searched for an earnings
announcement ("Announces December Quarter 2023 Results", "Earnings Release", "Financial
report for the period", "Q3 2024 Revenue"...), unless the words just before the match say
otherwise (voting results, forward-looking statements, dividend, approved...). Rules set on
the 2024 6-K of 10 ADR (TSM, BABA, ASML, NVO, SHOP, SAP, SONY, TM, INFY, PDD), ADR 0012.
A flagged 6-K within CLUSTER_DAYS of the previous flagged 6-K of the same CIK is a follow-up
(financial statements, transcripts) and is not a new announcement.
"""

from __future__ import annotations

import gzip
import html
import json
import logging
import re
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.ingest.layout import RawLayout
from noam.data.ingest.sec_6k import sixk_dir, sixk_file
from noam.data.reference.build import daily_adj_partition, reference_dir, universe_partition

SIXK_FORMS = ("6-K",)
LOOKBACK = timedelta(days=100)


FORM_COLUMNS = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "filing_date": pl.Date,
    "accepted_at": pl.String,
    "document": pl.String,
    "description": pl.String,
    "size": pl.Int64,
}


def _page_rows(
    cik: str, page: dict[str, Any], forms: Sequence[str], since: date
) -> list[dict[str, Any]]:
    names = page.get("form") or []
    n = len(names)

    def col(key: str) -> list[Any]:
        return page.get(key) or [None] * n

    rows: list[dict[str, Any]] = []
    for i, form in enumerate(names):
        if form not in forms:
            continue
        filed = date.fromisoformat(col("filingDate")[i])
        if filed < since:
            continue
        rows.append(
            {
                "cik": cik,
                "accession": col("accessionNumber")[i],
                "form": form,
                "filing_date": filed,
                "accepted_at": col("acceptanceDateTime")[i],
                "document": col("primaryDocument")[i],
                "description": col("primaryDocDescription")[i],
                "size": col("size")[i],
            }
        )
    return rows


def read_forms(
    archive: Path, ciks: Iterable[str], forms: Sequence[str], since: date
) -> pl.DataFrame:
    """Filings of the given forms since `since` (all pages), members read in archive order."""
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
            filings = json.loads(z.read(info)).get("filings") or {}
            rows += _page_rows(cik, filings.get("recent") or {}, forms, since)
            for page in filings.get("files") or []:
                name = page.get("name")
                if name in infos and str(page.get("filingTo", "9999")) >= since.isoformat():
                    extra.append((cik, infos[name]))
        for cik, info in sorted(extra, key=lambda item: item[1].header_offset):
            rows += _page_rows(cik, json.loads(z.read(info)), forms, since)
    return pl.DataFrame(rows, schema=FORM_COLUMNS).unique("accession", keep="first")


def technical_filter() -> pl.Expr:
    """C > AVGC20 > AVGC50 > AVGC200 and ADR20 > 4 (columns close, ma20, ma50, ma200, adr20)."""
    return (
        (pl.col("close") > pl.col("ma20"))
        & (pl.col("ma20") > pl.col("ma50"))
        & (pl.col("ma50") > pl.col("ma200"))
        & (pl.col("adr20") > 4)
    ).fill_null(False)


def with_indicators(daily: pl.DataFrame) -> pl.DataFrame:
    """Moving averages and ADR20 per instrument (split-adjusted prices of daily_adj)."""
    by = "instrument_id"
    return daily.sort(by, "session").with_columns(
        ma20=pl.col("close").rolling_mean(20).over(by),
        ma50=pl.col("close").rolling_mean(50).over(by),
        ma200=pl.col("close").rolling_mean(200).over(by),
        adr20=(100 * (pl.col("high") / pl.col("low") - 1)).rolling_mean(20).over(by),
    )


def technical_passers(data_root: Path, years: Sequence[int]) -> pl.DataFrame:
    """(session, instrument_id) pairs of the universe passing the technical filters."""
    columns = ["session", "instrument_id", "high", "low", "close"]
    parts: list[pl.DataFrame] = []
    previous: pl.DataFrame | None = None
    for year in years:
        path = daily_adj_partition(data_root, year)
        if not path.is_file():
            continue
        current = pl.read_parquet(path, columns=columns)
        both = current if previous is None else pl.concat([previous, current])
        passing = with_indicators(both).filter(
            (pl.col("session").dt.year() == year) & technical_filter()
        )
        members = pl.read_parquet(
            universe_partition(data_root, year), columns=["session", "instrument_id"]
        )
        parts.append(
            passing.join(members, on=["session", "instrument_id"], how="semi").select(
                "session", "instrument_id"
            )
        )
        previous = current
    if not parts:
        return pl.DataFrame(schema={"session": pl.Date, "instrument_id": pl.String})
    return pl.concat(parts)


def near_passing(filings: pl.DataFrame, passing: pl.DataFrame, window: timedelta) -> pl.DataFrame:
    """Filings within `window` of a passing session of the same CIK (passing: cik, session)."""
    sessions = passing.select("cik", near=pl.col("session")).unique().sort("cik", "near")
    nearest = filings.sort("cik", "filing_date").join_asof(
        sessions,
        left_on="filing_date",
        right_on="near",
        by="cik",
        strategy="nearest",
        check_sortedness=False,
    )
    keep = ((pl.col("near") - pl.col("filing_date")).abs() <= window).fill_null(False)
    return nearest.filter(keep).select(filings.columns)


def sixk_plan(
    data_root: Path,
    years: Sequence[int],
    *,
    log: logging.Logger,
    window: timedelta | None = LOOKBACK,
) -> pl.DataFrame:
    """6-K filings (cik, accession, filing_date, document, size) of the issuers in scope."""
    passing = technical_passers(data_root, years)
    passers = passing["instrument_id"].unique()
    links = pl.read_parquet(reference_dir(data_root) / "instrument_ciks.parquet").filter(
        pl.col("instrument_id").is_in(passers.to_list())
    )
    archives = sorted(RawLayout(data_root).sec_dir.glob("*_submissions.zip"))
    if not archives:
        raise FileNotFoundError("aucune archive *_submissions.zip dans raw/sec")
    since = date(min(years), 1, 1) - LOOKBACK
    filings = read_forms(archives[-1], links["cik"].unique().to_list(), SIXK_FORMS, since)
    log.info(
        "6-K : %d instruments passent les filtres au moins une fois, %d CIK, "
        "%d émetteurs à 6-K, %d dépôts depuis le %s.",
        passers.len(),
        links["cik"].n_unique(),
        filings["cik"].n_unique(),
        filings.height,
        since,
    )
    if window is None:
        return filings
    near = near_passing(
        filings, passing.join(links.select("instrument_id", "cik"), on="instrument_id"), window
    )
    log.info(
        "6-K : %d dépôts à %d jours ou moins d'une séance qui passe les filtres.",
        near.height,
        window.days,
    )
    return near


# --- Earnings classification of 6-K primary documents -------------------------------------

# Bump when the classification rules change: the cache of results is then rebuilt.
RULES_VERSION = "3"
FLAG_COLUMNS = {
    "cik": pl.String,
    "accession": pl.String,
    "earnings": pl.Boolean,
    "rules": pl.String,
}
BODY_CHARS = 1500
CLUSTER_DAYS = timedelta(days=14)
_COVER_SCAN = 6000
_NEG_BEFORE_CHARS = 100
_NEG_AFTER_CHARS = 60

_TAGS = re.compile(r"(?s)<[^>]+>")
_SCRIPTS = re.compile(r"(?is)<(script|style)[^>]*>.*?</\1>")
_SPACES = re.compile(r"\s+")
_COVER_END = re.compile(
    r"(?i)form 40-f|101\(b\)\(7\)|12g3-2\(b\)|82-\s*_*\s*\.?|filing on edgar\.?"
)
_SIGNATURE = re.compile(
    r"(?is)signatures?\s+pursuant to the requirements of the securities exchange act"
    r".{0,300}?(duly authorized|authorised)\.?"
)
_S8 = re.compile(
    r"(?i)(,?\s*(and )?(the )?registration statements? on form [a-z]-\d+"
    r"\s*\(file nos?\.?\s*[\d\-, and]+\))+"
)
_PERIOD = (
    r"(quarter|q[1-4]|[1-4]q|half[- ]year|interim|six months|nine months|three months|"
    r"fiscal year|full[- ]year|first half|second half|year[- ]end(ed)?|annual)"
)
_EARNINGS = re.compile(
    "|".join(
        f"(?:{p})"
        for p in (
            rf"\b(results|earnings)\b.{{0,80}}\b{_PERIOD}",
            rf"\b{_PERIOD}\b.{{0,80}}\b(results|earnings)\b",
            r"financial report for the (period|quarter|three|six|nine|first|second|third|"
            r"fourth|fiscal|year|half)",
            r"earnings release",
            r"results of operations and financial condition",
            r"quarterly statement",
            r"quarterly financial statements",
            r"financial results",
            r"\b(q[1-4]|[1-4]q|quarter)\b.{0,30}\b(revenue|net sales|net income|eps|"
            r"earnings per share)\b",
            r"management['\u2019]s discussion and analysis for the (first|second|third|fourth|"
            r"quarter|three|six|nine|period|year)",
            r"(announces|reports|reported).{0,60}\b(revenue|net sales|net income|profit|eps)\b",
        )
    ),
    re.IGNORECASE | re.DOTALL,
)
_SUBJECTS = (
    r"meeting|voting|\bvote|\bpoll|\bagm\b|\begm\b|tender|clinical|trial|\bstudy|differ|subsidiar"
)
_NEG_BEFORE = re.compile(
    rf"(?i){_SUBJECTS}|forward[- ]looking|future|impact|following the announcement|"
    r"after the announcement|dividend|forecast|revision|expected|anticipat|outlook|"
    r"communicated|approv|to announce|to report|to release|will (announce|report|release)|"
    r"invitation|notification|notice of|date of|announces? (the )?(date|timing)"
)
_NEG_AFTER = re.compile(rf"(?i)^.{{0,40}}?({_SUBJECTS})")


def document_text(raw: bytes) -> str:
    """Plain text of an HTML (or text) document: tags removed, entities decoded, one space."""
    text = _SCRIPTS.sub(" ", raw.decode("utf-8", errors="replace"))
    text = html.unescape(_TAGS.sub(" ", text)).replace("\xa0", " ")
    return _SPACES.sub(" ", text).strip()


def body(text: str, chars: int = BODY_CHARS) -> str:
    """The first `chars` characters after the cover page, without signature and S-8 lists."""
    ends = [m.end() for m in _COVER_END.finditer(text[:_COVER_SCAN])]
    rest = text[max(ends) if ends else 0 :]
    return _S8.sub(" ", _SIGNATURE.sub(" ", rest))[:chars]


def is_earnings_text(text: str) -> bool:
    """True when the 6-K text announces periodic results (rules in the module docstring)."""
    part = body(text)
    for match in _EARNINGS.finditer(part):
        before = part[max(0, match.start() - _NEG_BEFORE_CHARS) : match.end()]
        after = part[match.end() : match.end() + _NEG_AFTER_CHARS]
        if not _NEG_BEFORE.search(before) and not _NEG_AFTER.search(after):
            return True
    return False


def first_of_clusters(flagged: pl.DataFrame, gap: timedelta = CLUSTER_DAYS) -> pl.DataFrame:
    """Flagged 6-K (cik, filing_date, accepted_at...) that do not follow another flagged 6-K
    of the same CIK by `gap` or less: only past filings are used."""
    ordered = flagged.sort("cik", "filing_date", "accepted_at", nulls_last=True)
    previous = pl.col("filing_date").shift(1).over("cik")
    keep = previous.is_null() | ((pl.col("filing_date") - previous) > gap)
    return ordered.filter(keep)


@dataclass
class SixKScan:
    filings: int = 0  # 6-K filings of the CIKs in the archive
    documents: int = 0  # of which the primary document is on disk (raw/sec/6k)
    classified: int = 0  # documents read and classified in this run (others from the cache)
    flagged: int = 0  # classified as an earnings announcement
    announcements: int = 0  # after removal of follow-ups


def stored_documents(layout: RawLayout) -> pl.DataFrame:
    """(cik, accession) of the 6-K primary documents in raw/sec/6k (one listing per CIK)."""
    rows: list[tuple[str, str]] = []
    root = sixk_dir(layout)
    if root.is_dir():
        for folder in sorted(root.iterdir()):
            if folder.is_dir():
                rows += [
                    (folder.name, entry.name.removesuffix(".gz"))
                    for entry in sorted(folder.iterdir())
                    if entry.name.endswith(".gz")
                ]
    return pl.DataFrame(rows, schema={"cik": pl.String, "accession": pl.String}, orient="row")


def classify_documents(layout: RawLayout, cache: Path) -> tuple[pl.DataFrame, int]:
    """Classification (cik, accession, earnings) of every stored 6-K document.

    Results are kept in `cache` (regenerable, outside raw/) with RULES_VERSION: only the
    documents missing from it, or classified under other rules, are read. Returns the table
    and the number of documents read in this run.
    """
    stored = stored_documents(layout)
    known = pl.DataFrame(schema=FLAG_COLUMNS)
    if cache.is_file():
        known = pl.read_parquet(cache).filter(pl.col("rules") == RULES_VERSION)
    todo = stored.join(known, on=["cik", "accession"], how="anti")
    flags = [
        is_earnings_text(
            document_text(gzip.decompress(sixk_file(layout, cik, accession).read_bytes()))
        )
        for cik, accession in todo.iter_rows()
    ]
    new = todo.with_columns(
        earnings=pl.Series(flags, dtype=pl.Boolean), rules=pl.lit(RULES_VERSION)
    )
    table = (
        pl.concat([known.join(stored, on=["cik", "accession"], how="semi"), new])
        .select(FLAG_COLUMNS.keys())
        .sort("cik", "accession")
    )
    if todo.height or not cache.is_file():
        cache.parent.mkdir(parents=True, exist_ok=True)
        partial = cache.with_name(cache.name + ".tmp")
        table.write_parquet(partial)
        partial.replace(cache)
    return table, todo.height


def sixk_announcements(
    layout: RawLayout, filings: pl.DataFrame, cache: Path
) -> tuple[pl.DataFrame, SixKScan]:
    """6-K filings of `filings` (cik, accession, filing_date, accepted_at...) whose primary
    document is on disk and announces results, follow-ups removed."""
    flags, classified = classify_documents(layout, cache)
    on_disk = filings.join(flags, on=["cik", "accession"], how="inner")
    flagged = on_disk.filter("earnings").select(filings.columns)
    announcements = first_of_clusters(flagged)
    scan = SixKScan(
        filings=filings.height,
        documents=on_disk.height,
        classified=classified,
        flagged=flagged.height,
        announcements=announcements.height,
    )
    return announcements, scan
