"""Shares outstanding from SEC companyfacts, for the point-in-time market cap (D69).

Source: the last `*_companyfacts.zip` archive of `raw/sec/` (downloaded by `noam data
download --source free`), fact `dei:EntityCommonStockSharesOutstanding` (cover page of the
periodic reports). One row per filing of the forms of D69 and D70 (10-Q, 10-K, 20-F, 40-F;
amendments ignored): the count of
the latest date of the filing (`end`, the cover-page date; 173 filings carry an older count
too), available from its filing date (`filed`).

Filings are keyed by CIK and mapped to the instruments through the corrected links of D85
(`base/reference/instrument_ciks_v2.parquet`, `noam.data.reference.links`): a filing applies
to an instrument only when its filing date falls in the window of the link, so a former
company's filings stop at the change of company (data_issues §11, §12).

Scale errors (D85, data_issues §10): some cover pages give a count 1 000 (or 10^6) times too
large, or a placeholder of a few shares. Each count is checked against two independent
references known at its filing date: the financial statements of the same filing (weighted
average number of shares, us-gaap `WeightedAverageNumberOfSharesOutstandingBasic` or
ifrs-full `WeightedAverageShares`, and balance-sheet count, us-gaap
`CommonStockSharesOutstanding` or ifrs-full `NumberOfSharesOutstanding`, latest period of
the filing) and the last accepted count of the same CIK filed at most `PREVIOUS_MAX_DAYS`
before. Only when the previous count and one of the same-filing counts agree that the cover
count is 1000^k times off (ratio within `SCALE_TOLERANCE` of 1000^k, k != 0) is it divided
by 1000^k (k > 0) or ignored (k < 0); one reference alone is not enough, since the
statements are themselves often tagged in thousands. A count below `MIN_SHARES` is ignored
(placeholder). An ignored count leaves the previous filing in force. Filings no rule can
judge (first filing of a company) are corrected by `config/share_counts.yaml`. `raw_shares`
keeps the published value and `fix` the reason. Known limits: the fact is reported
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
import math
import time
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

import polars as pl
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from noam.data.ingest.layout import RawLayout
from noam.data.reference.build import reference_dir
from noam.data.reference.links import read_links_v2, within_window
from noam.features import library as lib
from noam.settings import REPO_ROOT

SHARES_FORMS = ("10-Q", "10-K", "20-F", "40-F")  # D69, D70
# FON-001 max_fundamental_age, in calendar days from the filing date (D70)
MAX_AGE_DAYS: dict[str, int] = {"10-Q": 180, "10-K": 550, "20-F": 550, "40-F": 550}
TAXONOMY, CONCEPT = "dei", "EntityCommonStockSharesOutstanding"
# same-filing references of the scale check (D85): column -> concepts
STATEMENT_CONCEPTS: dict[str, tuple[tuple[str, str], ...]] = {
    "wavg_shares": (
        ("us-gaap", "WeightedAverageNumberOfSharesOutstandingBasic"),
        ("ifrs-full", "WeightedAverageShares"),
    ),
    "balance_shares": (
        ("us-gaap", "CommonStockSharesOutstanding"),
        ("ifrs-full", "NumberOfSharesOutstanding"),
    ),
}
SHARE_COUNTS_FILE = REPO_ROOT / "config" / "share_counts.yaml"
SCALE_TOLERANCE = (0.5, 2.0)  # ratio / 1000^k accepted as a scale error of 1000^k
MIN_SHARES = 10_000.0  # below: placeholder (shell company, 1 000 shares), ignored
PREVIOUS_MAX_DAYS = 550  # the previous count is a reference up to this age
FIX_SCALE = "scale_1000^{k}"
FIX_SMALL = "ignored_too_small"
FIX_TINY = "ignored_scale"
FIX_MANUAL = "manual_{action}"

SHARES_COLUMNS: dict[str, Any] = {
    "cik": pl.String,
    "accession": pl.String,
    "form": pl.String,
    "end": pl.Date,
    "filed": pl.Date,
    "shares": pl.Float64,
}
CHECKED_COLUMNS: dict[str, Any] = SHARES_COLUMNS | {
    "raw_shares": pl.Float64,
    "wavg_shares": pl.Float64,
    "balance_shares": pl.Float64,
    "fix": pl.String,
}
STATEMENT_COLUMNS: dict[str, Any] = {
    "cik": pl.String,
    "accession": pl.String,
    "wavg_shares": pl.Float64,
    "balance_shares": pl.Float64,
}
TABLE_COLUMNS: dict[str, Any] = {"instrument_id": pl.String} | CHECKED_COLUMNS
V1_NAME = "shares_outstanding.parquet"  # D69, before the corrections of D85 (kept)
V2_NAME = "shares_outstanding_v2.parquet"


def fundamentals_dir(data_root: Path) -> Path:
    return data_root / "base" / "fundamentals"


def shares_path(data_root: Path) -> Path:
    return fundamentals_dir(data_root) / V2_NAME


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


def statement_rows(cik: str, facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Same-filing share counts of each filing (median of the values of its latest period),
    the references of the scale check: one row per accession, null when not reported."""
    rows: dict[str, dict[str, Any]] = {}
    for column, concepts in STATEMENT_CONCEPTS.items():
        per: dict[str, tuple[date, list[float]]] = {}
        for taxonomy, concept in concepts:
            units = (((facts.get("facts") or {}).get(taxonomy) or {}).get(concept) or {}).get(
                "units"
            ) or {}
            for item in units.get("shares") or []:
                end, value, accn = _date(item.get("end")), item.get("val"), item.get("accn")
                if end is None or not accn or not isinstance(value, int | float) or value <= 0:
                    continue
                kept = per.get(accn)
                if kept is None or end > kept[0]:
                    per[accn] = (end, [float(value)])
                elif end == kept[0]:
                    kept[1].append(float(value))
        for accession, (_, values) in per.items():
            values.sort()
            n = len(values)
            median = values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2
            row = rows.setdefault(
                accession,
                {"cik": cik, "accession": accession, "wavg_shares": None, "balance_shares": None},
            )
            row[column] = median
    return list(rows.values())


class ShareCountFix(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    cik: str
    accession: str
    ticker: str = ""
    action: Literal["divide", "ignore"]
    factor: float | None = Field(default=None, gt=1)
    note: str = ""

    @model_validator(mode="after")
    def _factor_only_for_divide(self) -> ShareCountFix:
        if (self.action == "divide") != (self.factor is not None):
            raise ValueError(f"{self.accession} : `factor` va avec `divide` seul")
        return self


class ShareCountFixes(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    filings: tuple[ShareCountFix, ...] = ()


def load_share_count_fixes(path: Path = SHARE_COUNTS_FILE) -> ShareCountFixes:
    return ShareCountFixes.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def _power(ratio: float) -> int | None:
    """k when `ratio` is within SCALE_TOLERANCE of 1000^k, else None."""
    if ratio <= 0:
        return None
    k = round(math.log10(ratio) / 3)
    low, high = SCALE_TOLERANCE
    return k if low <= ratio / 1000.0**k <= high else None


def check_scale(filings: pl.DataFrame, fixes: ShareCountFixes | None = None) -> pl.DataFrame:
    """Scale check of the counts (columns of SHARES_COLUMNS plus `wavg_shares` and
    `balance_shares`): adds `raw_shares` and `fix`, `shares` becomes null for an ignored
    count. Causal: a count is judged on its own filing and on the counts filed before it."""
    manual = {(f.cik, f.accession): f for f in (fixes.filings if fixes else ())}
    rows: list[dict[str, Any]] = []
    ordered = filings.sort("cik", "filed", "end", "accession")
    last: tuple[str, date, float] | None = None  # cik, filed, accepted count
    for r in ordered.iter_rows(named=True):
        raw, cik, filed = float(r["shares"]), str(r["cik"]), r["filed"]
        statements = {_power(raw / float(r[c])) for c in STATEMENT_CONCEPTS if r.get(c) is not None}
        previous = (
            _power(raw / last[2])
            if last is not None and last[0] == cik and (filed - last[1]).days <= PREVIOUS_MAX_DAYS
            else None
        )
        shares: float | None = raw
        fix: str | None = None
        hand = manual.get((cik, str(r["accession"])))
        if hand is not None:
            shares = raw / hand.factor if hand.factor is not None else None
            fix = FIX_MANUAL.format(action=hand.action)
        elif raw < MIN_SHARES:
            shares, fix = None, FIX_SMALL
        elif previous is not None and previous != 0 and previous in statements:
            if previous > 0:
                shares, fix = raw / 1000.0**previous, FIX_SCALE.format(k=previous)
            else:
                shares, fix = None, FIX_TINY
        if shares is not None:
            last = (cik, filed, shares)
        rows.append({**r, "shares": shares, "raw_shares": raw, "fix": fix})
    return pl.DataFrame(rows, schema=CHECKED_COLUMNS)


def read_shares(
    archive: Path, ciks: Iterable[str], forms: Iterable[str] = SHARES_FORMS
) -> pl.DataFrame:
    """Share counts of the CIKs in a companyfacts archive (members read in archive order),
    with the counts of the statements of the same filing (STATEMENT_COLUMNS, null if absent)."""
    forms = tuple(forms)
    rows: list[dict[str, Any]] = []
    wavgs: list[dict[str, Any]] = []
    with zipfile.ZipFile(archive) as z:
        infos = {info.filename: info for info in z.infolist()}
        wanted = [
            (f"{int(c):010d}", infos[f"CIK{int(c):010d}.json"])
            for c in sorted(set(ciks))
            if f"CIK{int(c):010d}.json" in infos
        ]
        for cik, info in sorted(wanted, key=lambda item: item[1].header_offset):
            facts = json.loads(z.read(info))
            rows += facts_rows(cik, facts, forms)
            wavgs += statement_rows(cik, facts)
    wavg = pl.DataFrame(wavgs, schema=STATEMENT_COLUMNS)
    return pl.DataFrame(rows, schema=SHARES_COLUMNS).join(wavg, on=["cik", "accession"], how="left")


def to_instruments(shares: pl.DataFrame, links: pl.DataFrame) -> pl.DataFrame:
    """One row per (instrument, filing date) of the filings inside the window of their link
    (`links`: columns of LINKS_V2_SCHEMA); the filing with the latest count date wins, an
    ignored count (null `shares`) only when no other filing of the day has one."""
    return (
        shares.join(links.select("cik", "instrument_id", "valid_from", "valid_to"), on="cik")
        .filter(within_window("filed"))
        .sort(
            "instrument_id",
            "filed",
            pl.col("shares").is_not_null(),
            "end",
            "accession",
        )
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
    fixes: dict[str, int] = field(default_factory=dict[str, int])
    seconds: float = 0.0


def build_shares(data_root: Path, *, log: logging.Logger) -> SharesResult:
    started = time.monotonic()
    layout = RawLayout(data_root)
    archives = sorted(layout.sec_dir.glob("*_companyfacts.zip"))
    if not archives:
        raise FileNotFoundError(f"aucune archive *_companyfacts.zip dans {layout.sec_dir}")
    links = read_links_v2(reference_dir(data_root))
    ciks = links["cik"].unique().to_list()
    log.info("Lecture de %s pour %d CIK…", archives[-1].name, len(ciks))
    shares = check_scale(read_shares(archives[-1], ciks), load_share_count_fixes())
    table = to_instruments(shares, links)
    out = shares_path(data_root)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    table.write_parquet(tmp)
    tmp.replace(out)
    fixes = dict(shares.group_by("fix").len().drop_nulls().sort("fix").iter_rows())
    return SharesResult(
        archive=archives[-1].name,
        ciks=len(ciks),
        ciks_with_shares=shares["cik"].n_unique(),
        filings=shares.height,
        rows=table.height,
        instruments=table["instrument_id"].n_unique(),
        forms=dict(shares.group_by("form").len().sort("form").iter_rows()),
        fixes={str(k): int(v) for k, v in fixes.items()},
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
            "  contrôle d'échelle (D85) : "
            + (", ".join(f"{k} {v}" for k, v in result.fixes.items()) or "aucune correction"),
            f"  durée : {result.seconds:.0f} s",
        ]
    )
