"""Readers of the raw reference sources (Massive API runs, kit files, SEC submissions)."""

from __future__ import annotations

import gzip
import json
import zipfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.ingest.layout import RawLayout
from noam.data.ingest.reference_api import COMPLETE_MARKER


def _rows(path: Path) -> list[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return [json.loads(line) for line in f]


def api_run(layout: RawLayout) -> Path | None:
    """The latest complete reference API directory, if any."""
    done = [p for p in sorted(layout.reference_dir.glob("api_*")) if (p / COMPLETE_MARKER).exists()]
    return done[-1] if done else None


def latest_splits(layout: RawLayout) -> tuple[Path, list[dict[str, Any]]]:
    run = api_run(layout)
    path = (
        run / "splits.jsonl.gz"
        if run is not None and (run / "splits.jsonl.gz").exists()
        else sorted(layout.reference_dir.glob("splits_*.jsonl.gz"))[-1]
    )
    return path, _rows(path)


DETAIL_SCHEMA = {
    "ticker": pl.String,
    "asked_date": pl.String,
    "status": pl.Int32,
    "name": pl.String,
    "cik": pl.String,
    "composite_figi": pl.String,
    "share_class_figi": pl.String,
    "list_date": pl.String,
    "sic_code": pl.String,
    "sic_description": pl.String,
    "shares_outstanding": pl.Float64,
}


def load_details(layout: RawLayout) -> pl.DataFrame:
    run = api_run(layout)
    records: list[dict[str, Any]] = []
    for part in sorted(run.glob("details/part-*.jsonl.gz")) if run else []:
        for row in _rows(part):
            res = row.get("results") or {}
            records.append(
                {
                    "ticker": str(row["key"]).split("|")[0],
                    "asked_date": row["params"].get("date"),
                    "status": row["status"],
                    "name": res.get("name"),
                    "cik": res.get("cik"),
                    "composite_figi": res.get("composite_figi"),
                    "share_class_figi": res.get("share_class_figi"),
                    "list_date": res.get("list_date"),
                    "sic_code": res.get("sic_code"),
                    "sic_description": res.get("sic_description"),
                    "shares_outstanding": res.get("share_class_shares_outstanding"),
                }
            )
    return pl.DataFrame(records, schema=DETAIL_SCHEMA).with_columns(
        pl.col("asked_date").str.to_date(), pl.col("list_date").str.to_date(strict=False)
    )


EVENT_SCHEMA = {"composite_figi": pl.String, "ticker": pl.String, "date": pl.Date}


def load_events(layout: RawLayout) -> pl.DataFrame:
    """Ticker-change events: (composite_figi, new ticker, date)."""
    run = api_run(layout)
    records: list[tuple[str | None, str, str]] = []
    for part in sorted(run.glob("events/part-*.jsonl.gz")) if run else []:
        for row in _rows(part):
            res = row.get("results") or {}
            figi = res.get("composite_figi")
            for event in res.get("events") or []:
                change = event.get("ticker_change") or {}
                if event.get("type") == "ticker_change" and change.get("ticker"):
                    records.append((figi, change["ticker"], event["date"]))
    return (
        pl.DataFrame(
            records,
            schema={"composite_figi": pl.String, "ticker": pl.String, "date": pl.String},
            orient="row",
        )
        .with_columns(pl.col("date").str.to_date(strict=False))
        .drop_nulls()
        .unique()
    )


SIC_SCHEMA = {
    "cik": pl.String,
    "sic": pl.String,
    "sic_description": pl.String,
    "source": pl.String,
}


BANKRUPTCY_ITEM = "1.03"  # Form 8-K item 1.03: Bankruptcy or Receivership


def _bankruptcy_dates(filings: dict[str, Any]) -> list[str]:
    forms = filings.get("form") or []
    items = filings.get("items") or []
    dates = filings.get("filingDate") or []
    return [
        day
        for form, item, day in zip(forms, items, dates, strict=False)
        if str(form).startswith("8-K") and BANKRUPTCY_ITEM in str(item or "").split(",")
    ]


def sec_bankruptcy_filings(layout: RawLayout, ciks: Iterable[str]) -> pl.DataFrame:
    """(cik, filing_date) of the 8-K filings with item 1.03, from the SEC submissions archive.

    Reads the recent filings and the older pages (`CIK…-submissions-NNN.json`) of each CIK.
    Foreign private issuers file 6-K reports without items: they are never found here.
    """
    schema = {"cik": pl.String, "filing_date": pl.String}
    archives = sorted(layout.sec_dir.glob("*_submissions.zip"))
    records: list[tuple[str, str]] = []
    if archives:
        with zipfile.ZipFile(archives[-1]) as z:
            names = set(z.namelist())
            for cik in sorted(set(ciks)):
                key = f"{int(cik):010d}"
                entry = f"CIK{key}.json"
                if entry not in names:
                    continue
                data = json.loads(z.read(entry))
                filings = data.get("filings") or {}
                pages = [filings.get("recent") or {}]
                for extra in filings.get("files") or []:
                    if extra.get("name") in names:
                        pages.append(json.loads(z.read(extra["name"])))
                records += [(key, day) for page in pages for day in _bankruptcy_dates(page)]
    return (
        pl.DataFrame(records, schema=schema, orient="row")
        .with_columns(pl.col("filing_date").str.to_date(strict=False))
        .drop_nulls()
        .unique()
    )


def sec_sic(layout: RawLayout, ciks: Iterable[str]) -> pl.DataFrame:
    """Current SIC per CIK from the latest SEC submissions archive (not point-in-time)."""
    archives = sorted(layout.sec_dir.glob("*_submissions.zip"))
    if not archives:
        return pl.DataFrame(schema=SIC_SCHEMA)
    archive = archives[-1]
    source = f"sec:{archive.name}"
    records: list[tuple[str, str | None, str | None, str]] = []
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        for cik in sorted(set(ciks)):
            entry = f"CIK{int(cik):010d}.json"
            if entry not in names:
                continue
            data = json.loads(z.read(entry))
            records.append(
                (
                    f"{int(cik):010d}",
                    data.get("sic") or None,
                    data.get("sicDescription") or None,
                    source,
                )
            )
    return pl.DataFrame(records, schema=SIC_SCHEMA, orient="row")
