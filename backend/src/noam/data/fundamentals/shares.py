"""Shares outstanding from SEC companyfacts, for the point-in-time market cap (D69).

Source: the last `*_companyfacts.zip` archive of `raw/sec/` (downloaded by `noam data
download --source free`), fact `dei:EntityCommonStockSharesOutstanding` (cover page of the
periodic reports). One row per filing of the forms of D69 and D70 (10-Q, 10-K, 20-F, 40-F;
amendments ignored): the count of
the latest date of the filing (`end`, the cover-page date; 173 filings carry an older count
too), available from its filing date (`filed`).

Filings are keyed by CIK and mapped to every instrument that carried this CIK in the
snapshots (`base/reference/instrument_ciks.parquet`). Known limits: the fact is reported
without class dimension, so for a company with several share classes the count may be the
total or one class only; the filing date has no time, so a filing is known from the end of
its filing date (used from the close of that session, hence for decisions of the next one).

`attach_shares` joins the counts to a daily frame: at each session t, the last filing with
`filed <= t`, its count brought to the adjusted space like a volume (count / F at `end`), so
that `close x shares_out` is the market cap of t in raw dollars whatever the splits between
the count and t. A count older than the maximum age of its form (FON-001, D70: 180 days
after a 10-Q, 550 days after an annual report) is unknown: the last filing only is looked at,
an older annual report never stands in for a stale quarterly one.
"""

from __future__ import annotations

import json
import logging
import time
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import reference_dir
from noam.features import library as lib

SHARES_FORMS = ("10-Q", "10-K", "20-F", "40-F")  # D69, D70
# FON-001 max_fundamental_age, in calendar days from the filing date (D70)
MAX_AGE_DAYS: dict[str, int] = {"10-Q": 180, "10-K": 550, "20-F": 550, "40-F": 550}
TAXONOMY, CONCEPT = "dei", "EntityCommonStockSharesOutstanding"

SHARES_COLUMNS: dict[str, Any] = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "end": pl.Date,
    "filed": pl.Date,
    "shares": pl.Float64,
}
TABLE_COLUMNS: dict[str, Any] = {"instrument_id": pl.String} | SHARES_COLUMNS


def fundamentals_dir(data_root: Path) -> Path:
    return data_root / "base" / "fundamentals"


def shares_path(data_root: Path) -> Path:
    return fundamentals_dir(data_root) / "shares_outstanding.parquet"


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        return None


def facts_rows(cik: str, facts: dict[str, Any], forms: Iterable[str]) -> list[dict[str, Any]]:
    """Share counts of one companyfacts document, one per filing of the given forms."""
    wanted = set(forms)
    concept = ((facts.get("facts") or {}).get(TAXONOMY) or {}).get(CONCEPT) or {}
    best: dict[str, dict[str, Any]] = {}
    for unit, items in (concept.get("units") or {}).items():
        if unit != "shares":
            continue
        for item in items:
            end, filed = _date(item.get("end")), _date(item.get("filed"))
            value, accession = item.get("val"), item.get("accn")
            if item.get("form") not in wanted or end is None or filed is None:
                continue
            if not isinstance(value, int | float) or value <= 0 or not accession:
                continue
            row = {
                "cik": cik,
                "accession": str(accession),
                "form": str(item["form"]),
                "end": end,
                "filed": filed,
                "shares": float(value),
            }
            kept = best.get(row["accession"])
            if kept is None or row["end"] > kept["end"]:
                best[row["accession"]] = row
    return list(best.values())


def read_shares(
    archive: Path, ciks: Iterable[str], forms: Iterable[str] = SHARES_FORMS
) -> pl.DataFrame:
    """Share counts of the CIKs in a companyfacts archive (members read in archive order)."""
    forms = tuple(forms)
    rows: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive) as z:
        infos = {info.filename: info for info in z.infolist()}
        wanted = [
            (f"{int(c):010d}", infos[f"CIK{int(c):010d}.json"])
            for c in sorted(set(ciks))
            if f"CIK{int(c):010d}.json" in infos
        ]
        for cik, info in sorted(wanted, key=lambda item: item[1].header_offset):
            rows += facts_rows(cik, json.loads(z.read(info)), forms)
    return pl.DataFrame(rows, schema=SHARES_COLUMNS)


def to_instruments(shares: pl.DataFrame, links: pl.DataFrame) -> pl.DataFrame:
    """One row per (instrument, filing date): the filing with the latest count date wins."""
    return (
        shares.join(links.select("cik", "instrument_id").unique(), on="cik")
        .sort("instrument_id", "filed", "end", "accession")
        .unique(["instrument_id", "filed"], keep="last", maintain_order=True)
        .select(list(TABLE_COLUMNS))
    )


def attach_shares(
    frame: pl.DataFrame, shares: pl.DataFrame, max_age: dict[str, int] | None = None
) -> pl.DataFrame:
    """Add `lib.SHARES` to a daily frame (instrument_id, session, adj_factor): the count of
    the last filing with `filed <= session`, divided by F at the session of its count date
    (the first session of the instrument when the count is older); null without filing, or
    when the filing is older than the maximum age of its form (unknown form: no limit)."""
    ages = MAX_AGE_DAYS if max_age is None else max_age
    if lib.SHARES in frame.columns:
        frame = frame.drop(lib.SHARES)
    factors = frame.select(lib.GROUP, lib.SESSION, lib.FACTOR).sort(lib.SESSION)
    first = (
        factors.sort(lib.GROUP, lib.SESSION)
        .group_by(lib.GROUP, maintain_order=True)
        .agg(pl.col(lib.FACTOR).first().alias("__first"))
    )
    counts = (
        shares.select(lib.GROUP, "form", "end", "filed", "shares")
        .filter(pl.col(lib.GROUP).is_in(frame.get_column(lib.GROUP).unique().to_list()))
        .sort("end")
        .join_asof(
            factors,
            left_on="end",
            right_on=lib.SESSION,
            by=lib.GROUP,
            strategy="backward",
            check_sortedness=False,  # both sides sorted on the key above
        )
        .join(first, on=lib.GROUP, how="left")
        .with_columns((pl.col("shares") / pl.coalesce(lib.FACTOR, "__first")).alias(lib.SHARES))
        .filter(pl.col(lib.SHARES).is_not_null())
        .sort("filed", "end")
        .select(
            lib.GROUP,
            "filed",
            lib.SHARES,
            pl.col("form").replace_strict(ages, default=None, return_dtype=pl.Int64).alias("__age"),
        )
    )
    too_old = (pl.col(lib.SESSION) - pl.col("filed")).dt.total_days() > pl.col("__age")
    order = frame.columns
    return (
        frame.with_row_index("__row")
        .sort(lib.SESSION)
        .join_asof(
            counts,
            left_on=lib.SESSION,
            right_on="filed",
            by=lib.GROUP,
            strategy="backward",
            check_sortedness=False,
        )
        .sort("__row")
        .with_columns(
            pl.when(too_old.fill_null(False))
            .then(None)
            .otherwise(pl.col(lib.SHARES))
            .alias(lib.SHARES)
        )
        .select(*order, lib.SHARES)
    )


@dataclass
class SharesResult:
    archive: str
    ciks: int
    ciks_with_shares: int
    filings: int
    rows: int
    instruments: int
    forms: dict[str, int] = field(default_factory=dict[str, int])
    seconds: float = 0.0


def build_shares(data_root: Path, *, log: logging.Logger) -> SharesResult:
    started = time.monotonic()
    layout = RawLayout(data_root)
    archives = sorted(layout.sec_dir.glob("*_companyfacts.zip"))
    if not archives:
        raise FileNotFoundError(f"aucune archive *_companyfacts.zip dans {layout.sec_dir}")
    links_path = reference_dir(data_root) / "instrument_ciks.parquet"
    if not links_path.is_file():
        raise FileNotFoundError(
            "base/reference incomplet : lancer d'abord noam data build-reference"
        )
    links = pl.read_parquet(links_path).filter(pl.col("cik").is_not_null())
    ciks = links["cik"].unique().to_list()
    log.info("Lecture de %s pour %d CIK…", archives[-1].name, len(ciks))
    shares = read_shares(archives[-1], ciks)
    table = to_instruments(shares, links)
    out = shares_path(data_root)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    table.write_parquet(tmp)
    tmp.replace(out)
    return SharesResult(
        archive=archives[-1].name,
        ciks=len(ciks),
        ciks_with_shares=shares["cik"].n_unique(),
        filings=shares.height,
        rows=table.height,
        instruments=table["instrument_id"].n_unique(),
        forms=dict(shares.group_by("form").len().sort("form").iter_rows()),
        seconds=time.monotonic() - started,
    )


def render_shares_report(result: SharesResult) -> str:
    forms = ", ".join(f"{k} {v}" for k, v in result.forms.items())
    return "\n".join(
        [
            f"Nombre d'actions (dei:{CONCEPT}, {result.archive}) :",
            f"  CIK lus : {result.ciks}, dont {result.ciks_with_shares} avec un nombre d'actions",
            f"  dépôts : {result.filings} ({forms})",
            f"  lignes (instrument, date de dépôt) : {result.rows}, "
            f"{result.instruments} instruments",
            f"  durée : {result.seconds:.0f} s",
        ]
    )
