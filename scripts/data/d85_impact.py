"""D85 data corrections: what changes between the tables before and after them.

Compares, on the training period (2018-2022 by default):
- the market cap of D-1 (MKT_CAP: last count filed by D-1 x close of D-1) computed with
  `shares_outstanding.parquet` (D69) and `shares_outstanding_v2.parquet` (D85), on the
  universe rows and on the rows of a lab dataset, and the RVOL exemption of ENT-002
  (MKT_CAP >= 10 G$);
- the earnings sessions of `earnings.parquet` and `earnings_v2.parquet`.

Counts only: no trade result. Reads DATA_ROOT, writes nothing.

    cd backend && uv run python -I ../scripts/data/d85_impact.py [--dataset candidates_v2]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import polars as pl

from noam.data.events.earnings import V1_NAME as EARNINGS_V1
from noam.data.events.earnings import earnings_path
from noam.data.fundamentals.shares import V1_NAME as SHARES_V1
from noam.data.fundamentals.shares import attach_shares, fundamentals_dir, shares_path
from noam.features import library as lib
from noam.settings import get_settings

EXEMPT = 10_000_000_000.0  # ENT-002: RVOL waived from this market cap
D85_TICKERS = frozenset(
    {"BNTX", "WTW", "VSLR", "WWD", "CCL", "AZPN", "APA", "NNDM"}
    | {"ANGI", "OCGN", "MBOT", "LLIT", "ARRY", "MDSO", "WRD", "ARQL"}
)


def caps(data_root: Path, years: range, shares: pl.DataFrame) -> pl.DataFrame:
    """MKT_CAP of D-1 for every universe row (instrument, session) of the years."""
    frames: list[pl.DataFrame] = []
    for year in [years[0] - 1, *years]:  # the year before gives D-1 of the first session
        daily = pl.read_parquet(
            data_root / "base" / "daily_adj" / f"year={year}" / "part.parquet",
            columns=[lib.GROUP, lib.SESSION, "ticker", "close", lib.FACTOR],
        )
        frames.append(daily)
    daily = pl.concat(frames).sort(lib.GROUP, lib.SESSION)
    capped = attach_shares(daily, shares).with_columns(
        cap=(pl.col("close") * pl.col(lib.SHARES)).shift(1).over(lib.GROUP)
    )
    universe = pl.concat(
        pl.read_parquet(
            data_root / "base" / "reference" / "universe" / f"year={y}" / "part.parquet",
            columns=[lib.SESSION, lib.GROUP],
        )
        for y in years
    )
    return universe.join(
        capped.select(lib.GROUP, lib.SESSION, "ticker", "cap"),
        on=[
            lib.GROUP,
            lib.SESSION,
        ],
    )


def compare_caps(old: pl.DataFrame, new: pl.DataFrame, label: str) -> pl.DataFrame:
    both = old.join(
        new.select(lib.GROUP, lib.SESSION, pl.col("cap").alias("cap_new")),
        on=[
            lib.GROUP,
            lib.SESSION,
        ],
    )
    rel = (pl.col("cap_new") / pl.col("cap") - 1).abs()
    changed = (pl.col("cap").is_null() != pl.col("cap_new").is_null()) | (rel > 1e-9).fill_null(
        False
    )
    ex_old = (pl.col("cap") >= EXEMPT).fill_null(False)
    ex_new = (pl.col("cap_new") >= EXEMPT).fill_null(False)
    both = both.with_columns(changed=changed, ex_old=ex_old, ex_new=ex_new)
    print(f"\n== {label} : {both.height} lignes")
    print(
        f"  MKT_CAP modifiée : {both['changed'].sum()} lignes, "
        f"{both.filter('changed')[lib.GROUP].n_unique()} titres"
    )
    print(
        f"  connue avant / après : {both['cap'].is_not_null().sum()} / "
        f"{both['cap_new'].is_not_null().sum()}"
    )
    lost_cap = both.filter(pl.col("cap").is_not_null() & pl.col("cap_new").is_null()).height
    won_cap = both.filter(pl.col("cap").is_null() & pl.col("cap_new").is_not_null()).height
    print(f"  devenue inconnue : {lost_cap} ; devenue connue : {won_cap}")
    ex_old, ex_new = both["ex_old"].sum(), both["ex_new"].sum()
    print(f"  dispense RVOL (>= 10 G$) avant / après : {ex_old} / {ex_new}")
    lost = both.filter(pl.col("ex_old") & ~pl.col("ex_new"))
    won = both.filter(~pl.col("ex_old") & pl.col("ex_new"))
    for name, part in (("dispense retirée", lost), ("dispense ajoutée", won)):
        per = part.group_by("ticker").len().sort("len", descending=True)
        listed = ", ".join(f"{t} {n}" for t, n in per.iter_rows())
        print(f"  {name} : {part.height} lignes ({listed or '-'})")
    per = (
        both.filter("changed")
        .group_by("ticker")
        .agg(
            pl.len().alias("rows"),
            (pl.col("cap").is_null() & pl.col("cap_new").is_not_null()).sum().alias("known"),
            (pl.col("cap").is_not_null() & pl.col("cap_new").is_null()).sum().alias("unknown"),
            (pl.col("cap_new") / pl.col("cap")).median().alias("ratio"),
        )
        .sort("rows", descending=True)
    )
    print(
        "  titres les plus touchés (lignes ; devenues connues ; devenues inconnues ; "
        "rapport médian après / avant des autres) :"
    )
    for t, n, k, u, r in per.head(30).iter_rows():
        ratio = "-" if r is None else f"{r:.4g}"
        print(f"    {t:8} {n:5}  connues {k:5}  inconnues {u:5}  rapport {ratio}")
    return both


def compare_earnings(data_root: Path, years: range) -> None:
    lo, hi = pl.date(years[0], 1, 1), pl.date(years[-1], 12, 31)
    old = pl.read_parquet(data_root / "events" / EARNINGS_V1).filter(
        pl.col("session").is_between(lo, hi)
    )
    new = pl.read_parquet(earnings_path(data_root)).filter(pl.col("session").is_between(lo, hi))
    keys = [lib.GROUP, "session"]
    gone = old.join(new, on=keys, how="anti")
    added = new.join(old, on=keys, how="anti")
    moved_cik = old.join(new.select(*keys, pl.col("cik").alias("cik_new")), on=keys).filter(
        pl.col("cik") != pl.col("cik_new")
    )
    print(f"\n== Dates de résultats {years[0]}-{years[-1]} : {old.height} -> {new.height}")
    print(
        f"  retirées : {gone.height} ({gone[lib.GROUP].n_unique()} titres) ; ajoutées : "
        f"{added.height} ({added[lib.GROUP].n_unique()} titres) ; même séance, autre "
        f"société : {moved_cik.height}"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default="candidates_v2")
    parser.add_argument("--from-year", type=int, default=2018)
    parser.add_argument("--to-year", type=int, default=2022)
    args = parser.parse_args()
    root = get_settings().data_root
    years = range(args.from_year, args.to_year + 1)
    v1 = pl.read_parquet(fundamentals_dir(root) / SHARES_V1)
    v2 = pl.read_parquet(shares_path(root))
    print(f"Tables : {SHARES_V1} {v1.height} lignes ; {shares_path(root).name} {v2.height} lignes")
    print(
        "Corrections d'échelle (v2, lignes instrument x dépôt) : "
        + ", ".join(
            f"{k} {v}" for k, v in v2.group_by("fix").len().drop_nulls().sort("fix").iter_rows()
        )
    )
    old, new = caps(root, years, v1), caps(root, years, v2)
    both = compare_caps(old, new, f"Univers {years[0]}-{years[-1]}")
    dataset = pl.read_parquet(
        root / "dataset" / f"{args.dataset}.parquet", columns=[lib.GROUP, lib.SESSION, "mkt_cap"]
    )
    rows = dataset.join(both, on=[lib.GROUP, lib.SESSION], how="left")
    same = ((rows["mkt_cap"] - rows["cap"]).abs() <= 1e-6 * rows["cap"].abs()).sum() + (
        rows["mkt_cap"].is_null() & rows["cap"].is_null()
    ).sum()
    print(
        f"\nContrôle : MKT_CAP d'avant recalculée = {args.dataset}.mkt_cap sur {same} / "
        f"{rows.height} lignes"
    )
    compare_caps(
        rows.select(lib.GROUP, lib.SESSION, "ticker", "cap"),
        rows.select(lib.GROUP, lib.SESSION, "ticker", pl.col("cap_new").alias("cap")),
        f"{args.dataset} ({rows.height} lignes)",
    )
    d85 = rows.filter(pl.col("ticker").is_in(sorted(D85_TICKERS)) & pl.col("changed"))
    print(
        "\nTitres de D85 dans le jeu (lignes modifiées) : "
        + ", ".join(f"{t} {n}" for t, n in d85.group_by("ticker").len().sort("ticker").iter_rows())
    )
    compare_earnings(root, years)


if __name__ == "__main__":
    main()
