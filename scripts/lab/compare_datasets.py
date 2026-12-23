"""Coherence of candidates_v3 with candidates_v2 on Noam's strict funnel (D85, D87).

The rows of v3 that pass the strict funnel (`noam_strict`) should be those of v2. Their
columns known before any entry (D-1, open, 09:35: `known_at` of the v3 dictionary) present in
both files should be equal, except where the data corrections of D85 apply (`mkt_cap`, the
announcement columns). Counts only: no column known at the entry or afterwards is read, so no
trade result is seen.

    cd backend && uv run python -I ../scripts/lab/compare_datasets.py [--old candidates_v2]
        [--new candidates_v3]
"""

from __future__ import annotations

import argparse
import json

import polars as pl

from noam.settings import get_settings

KEYS = ["session", "instrument_id"]
BEFORE_ENTRY = {"D-1", "open", "09:35"}
TOLERANCE = 1e-9  # relative


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--old", default="candidates_v2")
    parser.add_argument("--new", default="candidates_v3")
    args = parser.parse_args()
    folder = get_settings().data_root / "dataset"
    dictionary = json.loads((folder / f"{args.new}_colonnes.json").read_text(encoding="utf-8"))
    known = [
        c["name"]
        for c in dictionary
        if c["known_at"] in BEFORE_ENTRY and c["name"] not in [*KEYS, "ticker"]
    ]
    old_names = pl.read_parquet_schema(folder / f"{args.old}.parquet")
    common = [c for c in known if c in old_names and c not in KEYS]
    new = pl.read_parquet(folder / f"{args.new}.parquet", columns=[*KEYS, "ticker", *known])
    old = pl.read_parquet(folder / f"{args.old}.parquet", columns=[*KEYS, *common])
    strict = new.filter(pl.col("noam_strict").fill_null(False))
    unknown = new.filter(pl.col("noam_strict").is_null()).height
    print(
        f"{args.new} : {new.height} lignes ; entonnoir strict : {strict.height} ; "
        f"inconnu : {unknown}"
    )
    print(f"{args.old} : {old.height} lignes")
    only_old = old.join(strict, on=KEYS, how="anti")
    only_new = strict.join(old, on=KEYS, how="anti")
    print(
        f"strict v3 et {args.old} : {old.height - only_old.height} lignes communes ; "
        f"seulement {args.old} : {only_old.height} ; seulement strict v3 : {only_new.height}"
    )
    if only_old.height:
        why = only_old.join(new, on=KEYS, how="left")
        absent = why.filter(pl.col("noam_strict").is_null() & pl.col("ticker").is_null()).height
        print(f"  lignes de {args.old} absentes de {args.new} : {absent}")
        criteria = [c for c in new.columns if c.startswith("noam_") and c != "noam_strict"]
        for c in criteria:
            n = why.filter(pl.col(c) == False).height  # noqa: E712
            u = why.filter(pl.col(c).is_null() & pl.col("ticker").is_not_null()).height
            if n or u:
                print(f"  {c} : faux sur {n}, inconnu sur {u}")
    both = strict.join(old, on=KEYS, how="inner", suffix="_old")
    print(
        f"\nColonnes connues avant l'entrée, communes aux deux ({len(common)}) : "
        "lignes qui diffèrent"
    )
    for c in common:
        a, b = pl.col(c), pl.col(f"{c}_old")
        if both.schema[c].is_numeric():
            close = (a - b).abs() <= TOLERANCE * pl.max_horizontal(a.abs(), b.abs(), pl.lit(1.0))
            same = (a.is_null() & b.is_null()) | close.fill_null(False)
        else:
            same = (a == b).fill_null(False) | (a.is_null() & b.is_null())
        diff = both.filter(~same)
        if diff.height:
            tickers = diff.group_by("ticker").len().sort("len", descending=True).head(8)
            listed = ", ".join(f"{t} {n}" for t, n in tickers.iter_rows())
            print(
                f"  {c} : {diff.height} lignes, {diff.get_column('ticker').n_unique()} titres "
                f"({listed})"
            )
    added = new.height - strict.height
    print(f"\nLignes ajoutées par l'entonnoir élargi (D87) : {added}")
    criteria = [c for c in new.columns if c.startswith("noam_") and c != "noam_strict"]
    widened = new.filter(~pl.col("noam_strict").fill_null(False))
    for c in criteria:
        print(f"  {c} faux : {widened.filter(pl.col(c) == False).height}")  # noqa: E712
    print("\nLignes par niveau de SA (toutes / entonnoir strict) :")
    for c in ("sa_d1", "sa_0930", "sa_0935"):
        if c not in new.columns:
            continue
        levels = (
            new.group_by(c)
            .agg(
                pl.len().alias("toutes"),
                pl.col("noam_strict").fill_null(False).sum().alias("strict"),
            )
            .sort(c, nulls_last=True)
        )
        shown = " ; ".join(f"{v} : {n} / {k}" for v, n, k in levels.iter_rows())
        print(f"  {c} : {shown}")


if __name__ == "__main__":
    main()
