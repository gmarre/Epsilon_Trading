"""6-K reports of foreign private issuers as a source of earnings dates (D52, option B).

Scope set by the owner: issuers that file 6-K and whose instrument passes NOAM's technical
filters at least once in the period (C > AVGC20 > AVGC50 > AVGC200 and ADR20 > 4, on a
session where it is in the universe). The plan lists their 6-K filings from
LOOKBACK days before the first year (unknown-date window of HR-04); with `window`, only those
filed within `window` days of a session where an instrument of the same CIK passes the filters
(scope chosen by the owner, D58: about a third of the filings).
"""

from __future__ import annotations

import json
import logging
import zipfile
from collections.abc import Iterable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.ingest.layout import RawLayout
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
