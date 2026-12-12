"""Successor securities under the same symbol (ADR 0008, rule 5; decision D49).

A symbol whose instrument changes from one session to the next (holding reorganisation,
redomiciliation, reverse split with a new CUSIP, tracking stock turned company) is one
instrument when all of these hold:

- the old instrument (A) trades for the last time under the symbol on session s and never
  again; the new one (B) trades for the first time under the symbol on the next XNYS
  session (uninterrupted trading);
- both are common shares or ADRs;
- the price is continuous, |ln(close_A(s) / open_B(s + 1))| <= ln 1.5, or the jump is
  explained by a Massive split of the symbol executed within 2 sessions of s + 1 (same
  check as `splits.map_and_check`).

Guard against bankruptcy emergences, where the old equity is cancelled and a new one is
issued (decision of 12/12/2026): no link when
- the Massive type changes (CS -> ADRC…);
- either side is not on a listed venue (OTC in between);
- A or B (by CIK) filed an 8-K with item 1.03 (bankruptcy) within 2 years before s + 1
  or 31 days after it;
- the new name says so (reorganized, successor, "/NEW");
- the name changes and the CIK changes too: names are compared on their first
  distinctive word, so that a renamed registrant (same CIK: Office Depot -> The ODP
  Corporation) or a holding with the same name (Xerox Corp -> Xerox Holdings) stays
  linked.

Known limit: foreign private issuers file no 8-K items, their bankruptcies are only caught
by the other clues (Seadrill 2018 is not).
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from datetime import date, timedelta
from difflib import SequenceMatcher

import polars as pl

from noam.data.reference.classify import security_class_expr

MAX_LOG_JUMP = math.log(1.5)
SPLIT_SESSIONS = 2
BANKRUPTCY_BEFORE = timedelta(days=730)
BANKRUPTCY_AFTER = timedelta(days=31)
LISTED_VENUES = ("XNYS", "XNAS", "XASE", "ARCX", "BATS")
REORGANIZED_NAME = r"(?i)\b(?:reorganized|successor)\b|/new\b"
NAME_SIMILARITY = 0.8
MIN_PREFIX = 3
LINKED = ("linked_continuous", "linked_split")

# Words that do not identify a company: legal forms, share descriptions, "holdings".
NAME_NOISE = frozenset(
    {
        "the",
        "and",
        "of",
        "inc",
        "incorporated",
        "corp",
        "corporation",
        "co",
        "company",
        "companies",
        "ltd",
        "limited",
        "plc",
        "nv",
        "sa",
        "sab",
        "cv",
        "de",
        "ag",
        "se",
        "lp",
        "llc",
        "l",
        "p",
        "s",
        "holding",
        "holdings",
        "group",
        "trust",
        "class",
        "series",
        "common",
        "stock",
        "shares",
        "share",
        "ordinary",
        "american",
        "depositary",
        "depository",
        "receipt",
        "receipts",
        "ads",
        "adr",
        "adrs",
        "each",
        "representing",
        "new",
        "a",
        "b",
        "c",
    }
)

SUCCESSOR_COLUMNS = {
    "ticker": pl.String,
    "instrument_a": pl.String,
    "instrument_b": pl.String,
    "last_session_a": pl.Date,
    "first_session_b": pl.Date,
    "name_a": pl.String,
    "name_b": pl.String,
    "type_a": pl.String,
    "type_b": pl.String,
    "cik_a": pl.String,
    "cik_b": pl.String,
    "close_a": pl.Float64,
    "open_b": pl.Float64,
    "jump": pl.Float64,  # close_a / open_b
    "split_ratio": pl.Float64,
    "bankruptcy_filing": pl.Date,
    "decision": pl.String,
}


def _tokens(name: str | None) -> list[str]:
    text = re.sub(r"\(.*?\)", " ", (name or "").lower().replace("&", " and "))
    return [t for t in re.findall(r"[a-z0-9]+", text) if t not in NAME_NOISE]


def same_name(a: str | None, b: str | None) -> bool:
    """Same company name on its first distinctive word (prefix or near spelling allowed)."""
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return False
    ja, jb = "".join(ta), "".join(tb)
    return (
        ta[0] == tb[0]
        or (len(tb[0]) >= MIN_PREFIX and ja.startswith(tb[0]))
        or (len(ta[0]) >= MIN_PREFIX and jb.startswith(ta[0]))
        or SequenceMatcher(None, ta[0], tb[0]).ratio() >= NAME_SIMILARITY
    )


def candidates(listings: pl.DataFrame, sessions: Sequence[date]) -> pl.DataFrame:
    """(ticker, instrument_a, instrument_b, last_session_a, first_session_b): B takes the
    symbol over from A on the next session, A never trades again and B never traded before.
    """
    spans = listings.group_by("instrument_id").agg(
        pl.col("first_session").min().alias("_first"), pl.col("last_session").max().alias("_last")
    )
    rows = listings.join(spans, on="instrument_id")
    following = pl.DataFrame(
        {"last_session": list(sessions[:-1]), "next_session": list(sessions[1:])},
        schema={"last_session": pl.Date, "next_session": pl.Date},
    )
    ends = rows.filter(pl.col("last_session") == pl.col("_last")).join(following, on="last_session")
    starts = rows.filter(pl.col("first_session") == pl.col("_first"))
    return (
        ends.join(
            starts.select("ticker", "first_session", pl.col("instrument_id").alias("instrument_b")),
            left_on=["ticker", "next_session"],
            right_on=["ticker", "first_session"],
        )
        .filter(pl.col("instrument_id") != pl.col("instrument_b"))
        .select(
            "ticker",
            pl.col("instrument_id").alias("instrument_a"),
            "instrument_b",
            pl.col("last_session").alias("last_session_a"),
            pl.col("next_session").alias("first_session_b"),
        )
        .sort("first_session_b", "ticker")
    )


def evaluate(
    pairs: pl.DataFrame,
    snapshots: pl.DataFrame,
    trades: pl.DataFrame,
    splits: pl.DataFrame,
    bankruptcies: pl.DataFrame,
    sessions: Sequence[date],
) -> pl.DataFrame:
    """Decision for each candidate pair (columns of SUCCESSOR_COLUMNS).

    snapshots: rows with instrument_id, snap_date, name, type, exchange, cik.
    trades: (session, instrument_id, open, close) raw prices.
    splits: raw Massive splits (ticker, execution_date, ratio).
    bankruptcies: (cik, filing_date) of 8-K item 1.03 filings.
    """
    if pairs.is_empty():
        return pl.DataFrame(schema=SUCCESSOR_COLUMNS)
    involved = pl.concat([pairs["instrument_a"], pairs["instrument_b"]]).unique().to_list()
    # A few hundred instruments: filter first, the joins below then stay small (a join on
    # the 25 M trades hashes the large side: minutes and gigabytes on a 7 GB machine).
    trades = trades.filter(pl.col("instrument_id").cast(pl.String).is_in(involved)).with_columns(
        pl.col("instrument_id").cast(pl.String)
    )
    snapshots = snapshots.filter(pl.col("instrument_id").is_in(involved))
    ordered = snapshots.sort("snap_date")
    attrs = ["name", "type", "exchange", "cik"]
    last_a = ordered.group_by("instrument_id").agg(pl.col(attrs).last())
    first_b = ordered.group_by("instrument_id").agg(pl.col(attrs).first())
    index = {s: i for i, s in enumerate(sessions)}

    def around(day: date, step: int) -> date:
        i = min(max(index[day] + step, 0), len(sessions) - 1)
        return sessions[i]

    frame = (
        pairs.join(
            last_a.rename({c: f"{c}_a" for c in attrs}),
            left_on="instrument_a",
            right_on="instrument_id",
            how="left",
        )
        .join(
            first_b.rename({c: f"{c}_b" for c in attrs}),
            left_on="instrument_b",
            right_on="instrument_id",
            how="left",
        )
        .join(
            trades.select(
                pl.col("instrument_id").alias("instrument_a"),
                pl.col("session").alias("last_session_a"),
                pl.col("close").alias("close_a"),
            ),
            on=["instrument_a", "last_session_a"],
            how="left",
        )
        .join(
            trades.select(
                pl.col("instrument_id").alias("instrument_b"),
                pl.col("session").alias("first_session_b"),
                pl.col("open").alias("open_b"),
            ),
            on=["instrument_b", "first_session_b"],
            how="left",
        )
        .with_columns(jump=pl.col("close_a") / pl.col("open_b"))
        .with_columns(
            split_from=pl.col("first_session_b").map_elements(
                lambda d: around(d, -SPLIT_SESSIONS), return_dtype=pl.Date
            ),
            split_to=pl.col("first_session_b").map_elements(
                lambda d: around(d, SPLIT_SESSIONS), return_dtype=pl.Date
            ),
        )
    )
    log_r = pl.col("ratio").log()
    explaining = (
        frame.select("ticker", "first_session_b", "split_from", "split_to", "jump")
        .join(splits.select("ticker", "execution_date", "ratio"), on="ticker")
        .filter(
            pl.col("execution_date").is_between(pl.col("split_from"), pl.col("split_to"))
            & ((pl.col("jump").log() - log_r).abs() < 0.5 * log_r.abs())
        )
        .group_by("ticker", "first_session_b")
        .agg(pl.col("ratio").first().alias("split_ratio"))
    )
    filed = (
        frame.select("ticker", "first_session_b", "cik_a", "cik_b")
        .unpivot(index=["ticker", "first_session_b"], value_name="cik")
        .drop_nulls("cik")
        .join(bankruptcies, on="cik")
        .filter(
            pl.col("filing_date").is_between(
                pl.col("first_session_b") - BANKRUPTCY_BEFORE,
                pl.col("first_session_b") + BANKRUPTCY_AFTER,
            )
        )
        .group_by("ticker", "first_session_b")
        .agg(pl.col("filing_date").max().alias("bankruptcy_filing"))
    )
    frame = frame.join(explaining, on=["ticker", "first_session_b"], how="left").join(
        filed, on=["ticker", "first_session_b"], how="left"
    )
    names = pl.struct("name_a", "name_b").map_elements(
        lambda s: same_name(s["name_a"], s["name_b"]), return_dtype=pl.Boolean
    )
    frame = frame.with_columns(_same_name=names)
    same_cik = (pl.col("cik_a") == pl.col("cik_b")).fill_null(False)
    decision = (
        pl.when(~security_class_expr("type_a").is_in(["common", "adr"]))
        .then(pl.lit("not_equity"))
        .when(~security_class_expr("type_b").is_in(["common", "adr"]))
        .then(pl.lit("not_equity"))
        .when(pl.col("type_a") != pl.col("type_b"))
        .then(pl.lit("type_change"))
        .when(
            ~pl.col("exchange_a").fill_null("").is_in(LISTED_VENUES)
            | ~pl.col("exchange_b").fill_null("").is_in(LISTED_VENUES)
        )
        .then(pl.lit("otc"))
        .when(pl.col("bankruptcy_filing").is_not_null())
        .then(pl.lit("bankruptcy_filing"))
        .when(pl.col("name_b").fill_null("").str.contains(REORGANIZED_NAME))
        .then(pl.lit("reorganized_name"))
        .when(~pl.col("_same_name") & ~same_cik)
        .then(pl.lit("name_change"))
        .when(pl.col("jump").is_null())
        .then(pl.lit("price_unknown"))
        .when(pl.col("jump").log().abs() <= MAX_LOG_JUMP)
        .then(pl.lit("linked_continuous"))
        .when(pl.col("split_ratio").is_not_null())
        .then(pl.lit("linked_split"))
        .otherwise(pl.lit("price_jump"))
    )
    return frame.with_columns(decision=decision).select(list(SUCCESSOR_COLUMNS))


def links(decisions: pl.DataFrame) -> dict[str, str]:
    """instrument_b -> the instrument it continues (chains resolved to the oldest one)."""
    parent: dict[str, str] = {}
    linked = decisions.filter(pl.col("decision").is_in(LINKED)).sort("first_session_b")
    for a, b in linked.select("instrument_a", "instrument_b").iter_rows():
        parent[str(b)] = parent.get(str(a), str(a))
    return parent


def remap(frame: pl.DataFrame, mapping: dict[str, str]) -> pl.DataFrame:
    """Replace instrument_id by the instrument it continues."""
    if not mapping:
        return frame
    dtype = frame.schema["instrument_id"]
    return frame.with_columns(
        pl.col("instrument_id").cast(pl.String).replace(mapping).cast(dtype)  # type: ignore[arg-type]
    )
