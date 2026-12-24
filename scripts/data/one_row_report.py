"""Report of the one-row correction of base/daily_adj (data_issues.md § 14), read only.

    cd backend && set -a && source /etc/noam/noam.env && set +a
    uv run python -I ../scripts/data/one_row_report.py

Nothing is written: it says which rows the rule of noam.data.reference.one_row would drop,
instrument by instrument, in counts.
"""

from __future__ import annotations

import os
from pathlib import Path

import polars as pl

from noam.data.reference.one_row import KEY, choose, duplicated

root = Path(os.environ["DATA_ROOT"]) / "base"
adj = pl.scan_parquet(root / "daily_adj/year=*/part.parquet").select(
    *KEY, "ticker", "volume", "close_raw"
)
uni = pl.scan_parquet(root / "reference/universe/year=*/part.parquet").select(*KEY, "ticker")
dup_ids = (
    adj.group_by(KEY).len().filter(pl.col("len") > 1).select("instrument_id").unique().collect()
)
rows = adj.join(dup_ids.lazy(), on="instrument_id").collect()
universe = uni.join(dup_ids.lazy(), on="instrument_id").collect()
total = adj.select(pl.len()).collect().item()

dup = duplicated(rows)
kept = choose(rows.select(*KEY, "ticker", "volume"), universe)
dropped = dup.join(kept.select(*KEY, "ticker"), on=[*KEY, "ticker"], how="anti")
in_universe = dropped.join(universe, on=[*KEY, "ticker"]).height

print(f"daily_adj : {total} lignes ; clés en double : {kept.height}, {dup_ids.height} titres")
print(
    f"lignes retirées : {dropped.height} ({dropped.height / total:.4%}) ; "
    f"dont dans l'univers : {in_universe}"
)
per_year = dropped.group_by(pl.col("session").dt.year()).len().sort("session")
print("par année :", dict(per_year.iter_rows()))
print("règle qui décide :", dict(kept.group_by("rule").len().sort("len").iter_rows()))
print()
print("Titre par titre (gardé ← retiré : séances, première et dernière, règle,")
print("écart de clôture brute)")
gap = (
    kept.select(*KEY, pl.col("ticker").alias("kept"), "rule")
    .join(dup.select(*KEY, "ticker", "close_raw"), on=list(KEY))
    .filter(pl.col("ticker") != pl.col("kept"))
    .join(
        dup.select(*KEY, pl.col("ticker").alias("kept"), pl.col("close_raw").alias("kept_close")),
        on=[*KEY, "kept"],
    )
    .with_columns((pl.col("close_raw") / pl.col("kept_close") - 1).abs().alias("gap"))
)
table = (
    gap.group_by("instrument_id", "kept", "ticker")
    .agg(
        pl.len().alias("n"),
        pl.col("session").min().alias("first"),
        pl.col("session").max().alias("last"),
        pl.col("rule").unique().sort().str.join("+").alias("rule"),
        pl.col("gap").median().alias("gap"),
    )
    .sort("first")
)
for r in table.iter_rows(named=True):
    print(
        f"  {r['kept']:<7} ← {r['ticker']:<7} {r['n']:>4}  {r['first']} → {r['last']}  "
        f"{r['rule']:<24} {r['gap']:.1%}"
    )
