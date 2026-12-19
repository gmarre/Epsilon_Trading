"""Aggregated views of the dataset for the laboratory screens (ADR 0104).

The application never loads the table: it reads these views. The rules are those of
`app/lib/core/api/lab/candidate_table.dart`, which serves the fixtures:

- a measure is a column of numbers or booleans known before the entry (D-1, open or 09:35),
  out of the identity and of the groups of the pivots;
- a reading is a pivot and a signal (`ent` or `sig`); its trade is left out of the results for
  one reason at most, in this order: `hard_rules` (HR-03 or HR-04 true or unknown, for `ent`
  only), `at_stop` (filled at its stop or under it: no R), `flagged` (D63, on demand);
- the bounds of the deciles are those of the whole training, whatever the filter.

The dataset holds the train period only; `LabTable` refuses any other file (D62).
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, cast

import numpy as np
import polars as pl

from noam.lab.columns import BEFORE_ENTRY, ENTERED, FIRST, ceiling_names

Status = Literal["trade", "rejected", "no_breakout"]
SIGNALS = (ENTERED, FIRST)
MARKS = ("hr03", "hr04", "at_stop", "flagged")
REASONS = ("hard_rules", "at_stop", "flagged")
DECILES = 10


class LabNotFound(LookupError):
    """No dataset, or nothing with this name in it."""


@dataclass(frozen=True)
class Reading:
    """Which simulated trade of a candidate is read."""

    pivot: str
    signal: str = ENTERED
    exclude_flagged: bool = False

    @property
    def prefix(self) -> str:
        return f"{self.pivot}_{self.signal}"


def dataset_dir(data_root: Path) -> Path:
    return data_root / "dataset"


def strategy_copy(folder: Path, name: str) -> Path:
    """Folder of the copy of the strategy a dataset was computed with (`_`: a copy, whose folder
    has not the id of the strategy, as in the runs)."""
    return folder / f"_{name}_strategie"


class LabTable:
    """The dataset `<name>.parquet` with its manifest and its dictionary."""

    def __init__(self, folder: Path, name: str) -> None:
        self.path = folder / f"{name}.parquet"
        manifest, columns = folder / f"{name}_manifest.json", folder / f"{name}_colonnes.json"
        if not all(p.is_file() for p in (self.path, manifest, columns)):
            raise LabNotFound(
                f"jeu de données {name} absent : lancez `noam lab dataset --name {name}`"
            )
        self.manifest = cast(dict[str, Any], json.loads(manifest.read_text(encoding="utf-8")))
        if self.manifest.get("periods_touched") != ["train"]:
            raise LabNotFound("jeu de données refusé : il ne porte pas sur l'entraînement seul")
        self.dictionary = cast(
            list[dict[str, str]], json.loads(columns.read_text(encoding="utf-8"))
        )
        self.pivots = cast(list[str], self.manifest["pivots"])
        self.start = date.fromisoformat(self.manifest["period"]["from"])
        self.end = date.fromisoformat(self.manifest["period"]["to"])

    @cached_property
    def rows(self) -> pl.DataFrame:
        return pl.read_parquet(self.path).sort("session", "ticker", "instrument_id")

    @cached_property
    def measures(self) -> list[str]:
        schema = self.rows.schema
        return [
            c["name"]
            for c in self.dictionary
            if c["group"] != "identité"
            and not c["group"].startswith("pivot ")
            and c["known_at"] in BEFORE_ENTRY
            and (schema[c["name"]].is_numeric() or schema[c["name"]] == pl.Boolean)
        ]

    def pivot_measures(self, pivot: str) -> list[str]:
        """Measures of one pivot known before the entry: its ceiling (D86). Named one by one,
        so that a result of the pivot can never be read as a measure."""
        schema = self.rows.schema
        known = {c["name"]: c for c in self.dictionary}
        return [
            name
            for name in ceiling_names(pivot)
            if name in known
            and name in schema
            and known[name]["group"] == f"pivot {pivot}"
            and known[name]["known_at"] in BEFORE_ENTRY
            and schema[name].is_numeric()
        ]

    def check(self, reading: Reading) -> None:
        if reading.pivot not in self.pivots:
            raise LabNotFound(f"pivot inconnu : {reading.pivot}")
        if reading.signal not in SIGNALS:
            raise LabNotFound(f"signal inconnu : {reading.signal}")

    def dataset(self, reviewed: list[date]) -> dict[str, Any]:
        return {
            "version": str(self.manifest["version"]),
            "period": {"from": self.start, "to": self.end},
            "rows": self.rows.height,
            "pivots": self.pivots,
            "reviewed_sessions": reviewed,
            "dictionary": self.dictionary,
        }

    def sessions(self) -> pl.DataFrame:
        """session, sa_d1 and number of candidates of each session of the dataset."""
        return (
            self.rows.group_by("session")
            .agg(pl.col("sa_d1").first(), pl.len().alias("candidates"))
            .sort("session")
        )

    # --- trades of a reading ----------------------------------------------------------------

    def trades(self, reading: Reading) -> pl.DataFrame:
        """Per row: `result` (null without trade), `status`, the four marks, `reason` (why the
        results leave the trade out) and `counted`."""
        self.check(reading)
        prefix = reading.prefix
        trade = pl.col(f"{prefix}_r_net").is_not_null()
        marks = {
            # an unknown hard rule blocks the entry (config/hard_rules.yaml)
            "hr03": pl.col("hr03").fill_null(True),
            "hr04": pl.col(f"{prefix}_hr04").fill_null(True),
            "at_stop": pl.col(f"{prefix}_mfe_r").is_null(),
            "flagged": pl.col(f"{prefix}_flagged").fill_null(False),
        }
        refused = (pl.col("hr03") | pl.col("hr04")) & pl.lit(reading.signal == ENTERED)
        return (
            self.rows.select(
                pl.col(f"{prefix}_r_net").alias("result"),
                pl.when(trade)
                .then(pl.lit("trade"))
                .when(pl.col(f"{reading.pivot}_signals") > 0)
                .then(pl.lit("rejected"))
                .otherwise(pl.lit("no_breakout"))
                .alias("status"),
                *[(trade & e).alias(k) for k, e in marks.items()],
            )
            .with_columns(
                pl.when(refused)
                .then(pl.lit("hard_rules"))
                .when(pl.col("at_stop"))
                .then(pl.lit("at_stop"))
                .when(pl.col("flagged") & pl.lit(reading.exclude_flagged))
                .then(pl.lit("flagged"))
                .alias("reason")
            )
            .with_columns(
                (pl.col("result").is_not_null() & pl.col("reason").is_null()).alias("counted")
            )
        )

    # --- the views --------------------------------------------------------------------------

    def measure(
        self, key: str, reading: Reading, *, year: int | None = None, sa: float | None = None
    ) -> dict[str, Any]:
        """Ten bins of equal count over all the candidates; equal bounds are merged. A value
        on a bound belongs to the bin above it."""
        if key not in self.measures and key not in self.pivot_measures(reading.pivot):
            raise LabNotFound(f"mesure inconnue : {key}")
        values = self.rows.get_column(key).cast(pl.Float64)
        ordered = values.drop_nulls().sort().to_numpy()
        if ordered.size == 0:
            raise LabNotFound(f"mesure sans aucune valeur : {key}")
        bounds: list[float] = []
        for k in range(1, DECILES):
            b = float(ordered[ordered.size * k // DECILES])
            if b > ordered[0] and (not bounds or b > bounds[-1]):
                bounds.append(b)
        frame = self.trades(reading).with_columns(values.alias("value"))
        keep = pl.lit(True)
        if year is not None:
            keep = keep & pl.lit(self.rows.get_column("session").dt.year() == year)
        if sa is not None:
            keep = keep & pl.lit(self.rows.get_column("sa_d1") == sa).fill_null(False)
        frame = frame.filter(keep)
        missing = frame.get_column("value").null_count()
        frame = frame.drop_nulls("value")
        rank = np.searchsorted(np.asarray(bounds), frame.get_column("value").to_numpy(), "right")
        frame = frame.with_columns(pl.Series("bin", rank, pl.Int64))
        counted = frame.filter(pl.col("counted"))
        aside = dict(frame.drop_nulls("reason").group_by("reason").len().iter_rows())
        bins: list[dict[str, Any]] = []
        for i in range(len(bounds) + 1):
            results = counted.filter(pl.col("bin") == i).get_column("result").to_numpy()
            n = results.size
            bins.append(
                {
                    "rank": i + 1,
                    "from": float(ordered[0]) if i == 0 else bounds[i - 1],
                    "to": float(ordered[-1]) if i == len(bounds) else bounds[i],
                    "candidates": frame.filter(pl.col("bin") == i).height,
                    "trades": n,
                    "win_rate": float((results > 0).mean()) if n else None,
                    "expectancy_r": float(results.mean()) if n else None,
                    "expectancy_se": float(results.std(ddof=1)) / math.sqrt(n) if n > 1 else None,
                }
            )
        return {
            "key": key,
            "year": year,
            "sa": sa,
            "missing": missing,
            "set_aside": {r: int(aside.get(r, 0)) for r in REASONS},
            "flagged": counted.filter(pl.col("flagged")).height,
            "bins": bins,
        }

    @cached_property
    def correlations(self) -> dict[str, Any]:
        """Spearman on the rows where every measure is known; null for a constant column."""
        keys = self.measures
        complete = self.rows.select(pl.col(keys).cast(pl.Float64)).drop_nulls()
        ranks = complete.select(pl.all().rank("average")).to_numpy().astype(np.float64)
        n = complete.height
        centred = ranks - ranks.mean(axis=0) if n else ranks
        norms = np.sqrt((centred**2).sum(axis=0)) if n else np.zeros(len(keys))
        scaled = centred / np.where(norms > 0, norms, 1.0)
        matrix = np.clip(scaled.T @ scaled, -1.0, 1.0)
        known = norms > 0
        return {
            "method": "spearman",
            "candidates": n,
            "keys": keys,
            "matrix": [
                [float(matrix[i, j]) if known[i] and known[j] else None for j in range(len(keys))]
                for i in range(len(keys))
            ],
        }

    def months(self, reading: Reading) -> dict[str, Any]:
        month = pl.col("session").dt.strftime("%Y-%m").alias("month")
        days = self.sessions().with_columns(month)
        trades = self.trades(reading).with_columns(
            self.rows.get_column("session").dt.strftime("%Y-%m").alias("month")
        )
        results = {
            m: (int(n), int(out), mean)
            for m, n, out, mean in trades.group_by("month")
            .agg(
                pl.col("counted").sum().alias("n"),
                pl.col("reason").count().alias("out"),
                pl.col("result").filter(pl.col("counted")).mean().alias("mean"),
            )
            .iter_rows()
        }
        out: list[dict[str, Any]] = []
        for part in days.partition_by("month", maintain_order=True):
            m = str(part.item(0, "month"))
            sizes = part.drop_nulls("sa_d1").group_by("sa_d1").len().sort("sa_d1")
            n, aside, mean = results.get(m, (0, 0, None))
            out.append(
                {
                    "month": m,
                    "sessions_by_size": {str(float(k)): int(v) for k, v in sizes.iter_rows()},
                    "blocked": part.get_column("sa_d1").null_count(),
                    "trades": n,
                    "set_aside": aside,
                    "expectancy_r": mean,
                }
            )
        return {"months": out}

    def candidates(
        self,
        reading: Reading,
        *,
        session: date | None = None,
        month: str | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        frame = pl.concat(
            [
                self.rows.select("instrument_id", "ticker", "session", "sa_d1"),
                self.trades(reading),
            ],
            how="horizontal",
        )
        if session is not None:
            frame = frame.filter(pl.col("session") == session)
        if month is not None:
            frame = frame.filter(pl.col("session").dt.strftime("%Y-%m") == month)
        if status is not None:
            frame = frame.filter(pl.col("status") == status)
        return {
            "items": [
                {
                    "instrument_id": r["instrument_id"],
                    "ticker": r["ticker"],
                    "session": r["session"],
                    "sa_d1": r["sa_d1"],
                    "status": r["status"],
                    "r_net": r["result"],
                    "marks": [m for m in MARKS if r[m]],
                    "counted": r["counted"],
                }
                for r in frame.iter_rows(named=True)
            ]
        }

    def row(self, instrument_id: str, session: date) -> dict[str, Any]:
        found = self.rows.filter(
            (pl.col("instrument_id") == instrument_id) & (pl.col("session") == session)
        )
        if found.height == 0:
            raise LabNotFound(f"{instrument_id} n'est pas un candidat de la séance du {session}")
        return found.row(0, named=True)
