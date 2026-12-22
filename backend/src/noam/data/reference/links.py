"""Instrument -> company (CIK) links, corrected and bounded in time (D85, data_issues §11, §12).

The snapshots give, month by month, the CIK of each instrument
(`base/reference/instrument_ciks.parquet`, one row per (instrument, CIK) with its first and
last snapshot). Two defects are corrected here, the original table staying untouched:

- a link to an unrelated company (§12): `config/cik_links.yaml` replaces its CIK (`replace`)
  or removes it (`drop`; share counts and earnings dates are then unknown);
- filings of a former company still read after the instrument changed company (§11): each
  link gets a window of filing dates. Links of an instrument are ordered by first snapshot;
  a link is valid up to the first snapshot of the next one, and from the earlier of the last
  snapshot of the previous link and its own first snapshot (exclusive). The month between
  two snapshots belongs to both links. `predecessor` entries of the table only document
  that a former company is expected there.

Result: `base/reference/instrument_ciks_v2.parquet` (`noam data build-links`), read by the
share counts and the earnings dates.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import polars as pl
import pyarrow as pa
import yaml
from pydantic import BaseModel, ConfigDict, model_validator

from noam.data.base.minute import write_partition
from noam.data.base.schemas import META_PREFIX
from noam.settings import REPO_ROOT

LINKS_FILE = REPO_ROOT / "config" / "cik_links.yaml"
V2_NAME = "instrument_ciks_v2.parquet"

LINKS_V2_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("cik", pa.string(), nullable=False),
        pa.field("first_snapshot", pa.date32(), nullable=False),
        pa.field("last_snapshot", pa.date32(), nullable=False),
        # filings of this CIK apply to the instrument when valid_from < date <= valid_to
        # (null: no bound)
        pa.field("valid_from", pa.date32()),
        pa.field("valid_to", pa.date32()),
        # replace (CIK replaced by the table), predecessor (documented former company) or null
        pa.field("fix", pa.string()),
        pa.field("original_cik", pa.string()),
    ]
)


class LinkFix(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    instrument_id: str
    ticker: str = ""
    cik: str
    action: Literal["replace", "drop", "predecessor"]
    by: str | None = None
    note: str = ""

    @model_validator(mode="after")
    def _by_only_for_replace(self) -> LinkFix:
        if (self.action == "replace") != (self.by is not None):
            raise ValueError(f"{self.instrument_id} {self.cik} : `by` va avec `replace` seul")
        return self


class LinkFixes(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    links: tuple[LinkFix, ...] = ()


def load_link_fixes(path: Path = LINKS_FILE) -> LinkFixes:
    fixes = LinkFixes.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    keys = [(f.instrument_id, f.cik) for f in fixes.links]
    if len(keys) != len(set(keys)):
        raise ValueError(f"{path.name} : un couple (instrument, CIK) apparaît deux fois")
    return fixes


def links_version(fixes: LinkFixes) -> str:
    payload = json.dumps(fixes.model_dump(mode="json"), sort_keys=True)
    return f"l{fixes.schema_version}-{hashlib.sha256(payload.encode()).hexdigest()[:12]}"


def links_v2_path(reference: Path) -> Path:
    return reference / V2_NAME


def corrected_links(links: pl.DataFrame, fixes: LinkFixes) -> pl.DataFrame:
    """Links (columns of INSTRUMENT_CIKS_SCHEMA) with the table applied and their windows."""
    table = pl.DataFrame(
        [f.model_dump() for f in fixes.links],
        schema={
            "instrument_id": pl.String,
            "ticker": pl.String,
            "cik": pl.String,
            "action": pl.String,
            "by": pl.String,
            "note": pl.String,
        },
    ).select("instrument_id", "cik", "action", "by")
    fixed = (
        links.join(table, on=["instrument_id", "cik"], how="left")
        .filter(pl.col("action").fill_null("") != "drop")
        .select(
            "instrument_id",
            pl.coalesce("by", "cik").alias("cik"),
            "first_snapshot",
            "last_snapshot",
            pl.col("action").alias("fix"),
            pl.when(pl.col("by").is_not_null()).then(pl.col("cik")).alias("original_cik"),
        )
        # a replaced link can meet a link the instrument already had to the same company
        .group_by("instrument_id", "cik")
        .agg(
            pl.col("first_snapshot").min(),
            pl.col("last_snapshot").max(),
            pl.col("fix").drop_nulls().first(),
            pl.col("original_cik").drop_nulls().first(),
        )
        .sort("instrument_id", "first_snapshot", "cik")
    )
    nxt = pl.col("first_snapshot").shift(-1).over("instrument_id")
    prev_last = pl.col("last_snapshot").shift(1).over("instrument_id")
    return fixed.with_columns(
        valid_from=pl.when(prev_last.is_not_null()).then(
            pl.min_horizontal(prev_last, "first_snapshot")
        ),
        valid_to=nxt,
    ).select(LINKS_V2_SCHEMA.names)


def within_window(date_column: str) -> pl.Expr:
    """True when `date_column` falls in the window of the link (valid_from < d <= valid_to)."""
    d = pl.col(date_column)
    return (pl.col("valid_from").is_null() | (d > pl.col("valid_from"))) & (
        pl.col("valid_to").is_null() | (d <= pl.col("valid_to"))
    )


def read_links_v2(reference: Path) -> pl.DataFrame:
    path = links_v2_path(reference)
    if not path.is_file():
        raise FileNotFoundError(f"{path.name} absent : lancer d'abord noam data build-links (D85)")
    return pl.read_parquet(path)


@dataclass
class LinksResult:
    version: str
    links: int
    corrected: int
    replaced: int
    dropped: int
    predecessors: int
    bounded: int
    unmatched: list[str] = field(default_factory=list[str])


def build_links(data_root: Path, fixes: LinkFixes | None = None) -> LinksResult:
    """Write `instrument_ciks_v2.parquet` next to the original links."""
    fixes = load_link_fixes() if fixes is None else fixes
    reference = data_root / "base" / "reference"
    source = reference / "instrument_ciks.parquet"
    if not source.is_file():
        raise FileNotFoundError(
            "base/reference incomplet : lancer d'abord noam data build-reference"
        )
    links = pl.read_parquet(source)
    present = set(links.select(pl.concat_str("instrument_id", "cik", separator="|")).to_series())
    unmatched = [
        f"{f.ticker} {f.instrument_id} {f.cik}"
        for f in fixes.links
        if f"{f.instrument_id}|{f.cik}" not in present
    ]
    out = corrected_links(links, fixes)
    version = links_version(fixes)
    table = out.to_arrow().cast(LINKS_V2_SCHEMA)
    write_partition(
        table,
        links_v2_path(reference),
        {f"{META_PREFIX}links_version": version, f"{META_PREFIX}source": source.name},
        row_group_size=100_000,
        dictionary_columns=(),
    )
    actions = [f.action for f in fixes.links]
    return LinksResult(
        version=version,
        links=out.height,
        corrected=len(fixes.links) - len(unmatched),
        replaced=actions.count("replace"),
        dropped=actions.count("drop"),
        predecessors=actions.count("predecessor"),
        bounded=out.filter(pl.col("valid_from").is_not_null() | pl.col("valid_to").is_not_null())[
            "instrument_id"
        ].n_unique(),
        unmatched=unmatched,
    )


def render_links_report(result: LinksResult) -> str:
    lines = [
        f"Liens titre -> société corrigés ({result.version}, config/cik_links.yaml) :",
        f"  corrections : {result.replaced} remplacées, {result.dropped} retirées, "
        f"{result.predecessors} anciennes sociétés",
        f"  liens écrits : {result.links} ; titres à plusieurs sociétés bornées dans le temps : "
        f"{result.bounded}",
    ]
    if result.unmatched:
        lines.append(f"  corrections sans lien correspondant : {len(result.unmatched)}")
        lines += [f"    {u}" for u in result.unmatched[:20]]
    return "\n".join(lines)
