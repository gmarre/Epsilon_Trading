"""One row per (instrument, session) in base/daily_adj (data_issues.md § 14).

Two symbols attributed to one instrument may trade on the same session: a when-issued symbol
beside the security, the old and the new symbol around a change, two funds about to merge.
base/daily_adj then has two rows for the session, and every indicator of the instrument
counts the session twice. The row kept is, in this order:

1. ``not_when_issued``: a symbol that is not when-issued (classify.when_issued_expr, D48
   extended on 24/12: suffix ``w``, Nasdaq fifth letter ``V``, ``.WD``);
2. ``universe``: the symbol of the MAR-001 universe that session (ADR 0008);
3. ``lasting``: the symbol the instrument carries at its next session with a single row;
4. ``volume``: the larger volume;
5. ``alphabetical``: the first symbol, so that the choice never depends on the order of rows.

The rule that decided is returned with each kept row (`rule`), for the report.
"""

from __future__ import annotations

import polars as pl

from noam.data.reference.classify import when_issued_expr

KEY = ("session", "instrument_id")
RULES = ("not_when_issued", "universe", "lasting", "volume", "alphabetical")


def duplicated(rows: pl.DataFrame) -> pl.DataFrame:
    """The rows of the (instrument, session) that have more than one."""
    keys = rows.group_by(KEY).len().filter(pl.col("len") > 1).select(KEY)
    return rows.join(keys, on=list(KEY))


def choose(rows: pl.DataFrame, universe: pl.DataFrame) -> pl.DataFrame:
    """The row kept for each duplicated key, with `rule`; `rows`: session, instrument_id,
    ticker, volume (all the rows of the instruments, to find the lasting symbol); `universe`:
    session, instrument_id, ticker."""
    dup = duplicated(rows)
    if dup.height == 0:
        return dup.with_columns(pl.lit(None, pl.String).alias("rule"))
    single = (
        rows.join(dup.select(KEY).unique(), on=list(KEY), how="anti")
        .filter(pl.col("instrument_id").is_in(dup.get_column("instrument_id").unique().implode()))
        .select("instrument_id", pl.col("session").alias("__next"), pl.col("ticker").alias("__t"))
        .sort("__next")
    )
    lasting = (
        dup.select(KEY)
        .unique()
        .sort("session")
        .join_asof(
            single,
            left_on="session",
            right_on="__next",
            by="instrument_id",
            strategy="forward",
            allow_exact_matches=False,
            check_sortedness=False,  # sorted above, within each instrument too
        )
        .select(*KEY, pl.col("__t").alias("__lasting"))
    )
    scored = (
        dup.join(
            universe.select(*KEY, "ticker").with_columns(pl.lit(True).alias("__u")),
            on=[*KEY, "ticker"],
            how="left",
        )
        .join(lasting, on=list(KEY), how="left")
        .with_columns(
            pl.col("__u").fill_null(False),
            (~when_issued_expr("ticker")).alias("__regular"),
            (pl.col("ticker") == pl.col("__lasting")).fill_null(False).alias("__lasts"),
            pl.col("volume").fill_null(-1.0).alias("__volume"),
        )
    )
    ranked = scored.sort(
        [*KEY, "__regular", "__u", "__lasts", "__volume", "ticker"],
        descending=[False, False, True, True, True, True, False],
    )
    first = ranked.group_by(KEY, maintain_order=True).agg(pl.all().first())
    # the rule that decided: the first criterion on which the kept row beats every other one
    others = ranked.join(first.select(*KEY, pl.col("ticker").alias("__kept")), on=list(KEY))
    others = others.filter(pl.col("ticker") != pl.col("__kept"))
    beaten = others.group_by(KEY).agg(
        pl.col("__u").any().alias("__o_u"),
        pl.col("__regular").any().alias("__o_regular"),
        pl.col("__lasts").any().alias("__o_lasts"),
        pl.col("__volume").max().alias("__o_volume"),
    )
    rule = (
        pl.when(pl.col("__regular") & ~pl.col("__o_regular"))
        .then(pl.lit("not_when_issued"))
        .when(pl.col("__u") & ~pl.col("__o_u"))
        .then(pl.lit("universe"))
        .when(pl.col("__lasts") & ~pl.col("__o_lasts"))
        .then(pl.lit("lasting"))
        .when(pl.col("__volume") > pl.col("__o_volume"))
        .then(pl.lit("volume"))
        .otherwise(pl.lit("alphabetical"))
    )
    return (
        first.join(beaten, on=list(KEY))
        .with_columns(rule.alias("rule"))
        .select(*rows.columns, "rule")
        .sort(list(KEY))
    )


def one_row_per_session(rows: pl.DataFrame, universe: pl.DataFrame) -> pl.DataFrame:
    """`rows` with one row per (instrument, session), the others dropped by `choose`."""
    kept = choose(rows.select(*KEY, "ticker", "volume"), universe)
    if kept.height == 0:
        return rows
    drop = duplicated(rows.select(*KEY, "ticker")).join(
        kept.select(*KEY, "ticker"), on=[*KEY, "ticker"], how="anti"
    )
    return rows.join(drop, on=[*KEY, "ticker"], how="anti")
