"""Audit of the instrument -> company (CIK) links of the snapshots (D85, data_issues §12).

For every link of an instrument of the universe, compares the names of the instrument
(listings) with the current and former names of the company in SEC submissions. A link is
suspect when no name shares a distinctive word and no ticker matches. For a suspect link,
proposes the only company whose normalized name equals a name of the instrument and that
filed periodic reports during the link (`proposed`, empty when none or several).

Writes a CSV (`DATA_ROOT/logs/cik_links_audit_<date>.csv`) to review; `config/cik_links.yaml`
is written by hand from it. Reads DATA_ROOT/raw/sec and base/reference, changes nothing else.

    cd backend && uv run python -I ../scripts/data/audit_cik_links.py [--from-year 2017]
"""

from __future__ import annotations

import argparse
import json
import re
import zipfile
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

import polars as pl

from noam.settings import get_settings

PERIODIC = {"10-K", "10-Q", "20-F", "40-F", "10-K405", "10-KSB", "10-QSB"}
LEGAL = frozenset(
    {
        "inc",
        "corp",
        "corporation",
        "co",
        "company",
        "ltd",
        "limited",
        "plc",
        "sa",
        "nv",
        "ag",
        "se",
        "lp",
        "llc",
        "the",
        "class",
        "common",
        "stock",
        "shares",
        "share",
        "american",
        "depositary",
        "depository",
        "ads",
        "adr",
        "each",
        "representing",
        "ordinary",
        "units",
        "unit",
        "holdings",
        "holding",
        "group",
        "trust",
        "international",
        "intl",
        "new",
        "de",
        "of",
        "and",
        "a",
        "b",
        "c",
        "sponsored",
        "one",
        "series",
        "hldgs",
    }
)
# words too common to tell two companies apart
GENERIC = frozenset(
    {
        "first",
        "bank",
        "bancorp",
        "bancshares",
        "financial",
        "capital",
        "energy",
        "pharmaceuticals",
        "pharma",
        "therapeutics",
        "technologies",
        "technology",
        "systems",
        "resources",
        "partners",
        "fund",
        "global",
        "national",
        "american",
        "united",
        "services",
        "industries",
        "acquisition",
        "income",
        "municipal",
        "growth",
        "health",
        "medical",
        "bio",
        "sciences",
        "realty",
        "properties",
        "investment",
        "investors",
        "management",
    }
)


def words(name: str | None, *, distinctive: bool) -> list[str]:
    s = (name or "").lower().replace("'", "").replace("&", " ")
    s = re.sub(r"/[a-z]{2,3}/?", " ", s)
    drop = LEGAL | (GENERIC if distinctive else set())
    return [t for t in re.sub(r"[^a-z0-9 ]", " ", s).split() if t not in drop and len(t) > 1]


def similar(a: str | None, b: str | None) -> float:
    wa, wb = words(a, distinctive=False), words(b, distinctive=False)
    if (wa and wa == wb) or ("".join(wa) and "".join(wa) == "".join(wb)):
        return 1.0
    da, db = set(words(a, distinctive=True)), set(words(b, distinctive=True))
    if not da or not db:
        return 0.0
    return len(da & db) / min(len(da), len(db))


def core(name: str | None) -> str:
    return "".join(words(name, distinctive=False))


def sec_entities(archive: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    with zipfile.ZipFile(archive) as z:
        for info in z.infolist():
            n = info.filename
            if not n.startswith("CIK") or "-submissions-" in n:
                continue
            d = json.loads(z.read(info))
            recent = (d.get("filings") or {}).get("recent") or {}
            dates = [
                day
                for form, day in zip(
                    recent.get("form", []), recent.get("filingDate", []), strict=False
                )
                if form in PERIODIC
            ]
            tickers = d.get("tickers") or []
            if not dates and not tickers:
                continue
            out[n[3:13]] = {
                "names": [d.get("name") or ""]
                + [x.get("name") or "" for x in d.get("formerNames") or []],
                "tickers": set(tickers),
                "last_periodic": max(dates) if dates else None,
            }
    return out


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-year", type=int, default=2017)
    parser.add_argument("--to-year", type=int, default=2026)
    args = parser.parse_args()
    root = get_settings().data_root
    ref = root / "base" / "reference"
    archive = sorted((root / "raw" / "sec").glob("*_submissions.zip"))[-1]
    entities = sec_entities(archive)
    by_core: dict[str, set[str]] = defaultdict(set)
    for cik, e in entities.items():
        for name in e["names"]:
            if core(name):
                by_core[core(name)].add(cik)
    universe = pl.concat(
        pl.read_parquet(ref / "universe" / f"year={y}" / "part.parquet", columns=["instrument_id"])
        for y in range(args.from_year, args.to_year + 1)
    )["instrument_id"].unique()
    listings = (
        pl.read_parquet(ref / "listings.parquet")
        .group_by("instrument_id")
        .agg(pl.col("name").drop_nulls().unique(), pl.col("ticker").unique())
    )
    links = (
        pl.read_parquet(ref / "instrument_ciks.parquet")
        .filter(pl.col("instrument_id").is_in(universe.to_list()))
        .join(listings, on="instrument_id", how="left")
    )
    rows: list[dict[str, Any]] = []
    for r in links.iter_rows(named=True):
        names = r["name"] or []
        tickers = set(r["ticker"] or [])
        e = entities.get(r["cik"])
        best = max((similar(a, b) for a in names for b in (e["names"] if e else [])), default=0.0)
        if best >= 0.5 or (e is not None and tickers & e["tickers"]):
            continue
        found = {c for name in names for c in by_core.get(core(name), set())} - {r["cik"]}
        found = {
            c
            for c in found
            if (entities[c]["last_periodic"] or "") >= r["first_snapshot"].isoformat()
        }
        rows.append(
            {
                "tickers": ",".join(sorted(tickers)),
                "instrument_id": r["instrument_id"],
                "instrument_name": names[0] if names else "",
                "cik": r["cik"],
                "company": e["names"][0] if e else "(pas de rapport périodique)",
                "first_snapshot": r["first_snapshot"],
                "last_snapshot": r["last_snapshot"],
                "similarity": round(best, 2),
                "proposed": next(iter(found)) if len(found) == 1 else "",
                "proposed_name": entities[next(iter(found))]["names"][0] if len(found) == 1 else "",
                "candidates": len(found),
            }
        )
    out = pl.DataFrame(rows).sort("tickers", "first_snapshot")
    day = datetime.now(UTC).date()
    path = root / "logs" / f"cik_links_audit_{day:%Y%m%d}.csv"
    out.write_csv(path)
    print(f"{links.height} liens contrôlés, {out.height} suspects -> {path}")


if __name__ == "__main__":
    main()
