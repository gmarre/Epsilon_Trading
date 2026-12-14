"""Feature store on DATA_ROOT: indicators and rules computed once, cached by hash.

Layout (`DATA_ROOT/features/<key>/`, regenerable):

- `buckets/bucket=NN.parquet`: rows of `base/daily_adj` of the instruments that enter the
  MAR-001 universe at least once, with `in_universe`, prepared (sorted, `next_open`). An
  instrument always falls in the same bucket, so time-series indicators run on its whole
  history (EMA and Wilder RSI depend on their start) with a bounded memory.
- `pct/bucket=NN.parquet`: percentiles, computed per year over all the buckets (the
  population of a session is the whole universe of that session).
- `results/bucket=NN.parquet`: one column per rule of the catalogue and the ranking value.

The key hashes the library version, the canonical text of the programs and the sizes of
the input files (`daily_adj`, universe, market proxies): changing a rule or rebuilding the
data gives a new key; the same inputs reuse the cache.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.fundamentals.shares import attach_shares
from noam.features import library as lib
from noam.features.evaluate import evaluate, percentile, prepare
from noam.features.expr.compiler import Program, RankStage

FEATURES_VERSION = "1"
BUCKETS = 32
INPUT_COLUMNS = (
    "session",
    "instrument_id",
    "ticker",
    "open",
    "high",
    "low",
    "close",
    "volume",
    "volume_rth",
    "adj_factor",
)

Log = Callable[[str], None]


@dataclass(frozen=True)
class Inputs:
    """Input files of the store."""

    daily: Mapping[int, Path]  # year -> base/daily_adj partition
    universe: Mapping[int, Path]  # year -> reference universe partition
    proxies: Path  # base/market/proxies.parquet
    vix: Path | None = None  # base/market/vix.parquet (regime conditions, P1-08)
    shares: Path | None = None  # base/fundamentals/shares_outstanding.parquet (MKT_CAP, D69)

    def files(self, *, vix: bool = True, shares: bool = True) -> list[Path]:
        extra = [self.vix] if vix and self.vix is not None else []
        if shares and self.shares is not None:
            extra.append(self.shares)
        return [*self.daily.values(), *self.universe.values(), self.proxies, *extra]


def uses_shares(programs: Mapping[str, Program]) -> bool:
    return any(lib.SHARES in program.inputs for program in programs.values())


def bucket_of(instrument_id: str, buckets: int = BUCKETS) -> int:
    return zlib.crc32(instrument_id.encode()) % buckets


def store_key(inputs: Inputs, programs: Mapping[str, Program]) -> str:
    digest = hashlib.sha256(f"features={FEATURES_VERSION}\n".encode())
    # the VIX file enters the key only when a program reads it: adding it to the inputs
    # leaves the stores of the other programs valid
    uses_vix = any(
        symbol == "VIX"
        for program in programs.values()
        for symbol, _ in program.references.values()
    )
    # same for the shares file, read by MKT_CAP only
    for path in inputs.files(vix=uses_vix, shares=uses_shares(programs)):
        size = path.stat().st_size if path.exists() else -1
        digest.update(f"{path.parent.name}/{path.name}:{size}\n".encode())
    for name in sorted(programs):
        program = programs[name]
        digest.update(f"{name}={program.space}:{program.canonical}\n".encode())
    return digest.hexdigest()[:16]


class FeatureStore:
    def __init__(self, root: Path, inputs: Inputs, programs: Mapping[str, Program]) -> None:
        self.inputs = inputs
        self.programs = dict(programs)
        self.key = store_key(inputs, programs)
        self.dir = root / self.key
        self.with_shares = uses_shares(programs)

    # --- paths --------------------------------------------------------------------------

    def path(self, kind: str, bucket: int) -> Path:
        return self.dir / kind / f"bucket={bucket:02d}.parquet"

    @property
    def done(self) -> Path:
        return self.dir / "DONE.json"

    def is_built(self) -> bool:
        return self.done.is_file()

    # --- reading ------------------------------------------------------------------------

    def references(self) -> dict[str, pl.DataFrame]:
        proxies = pl.read_parquet(self.inputs.proxies)
        out = {
            symbol: proxies.filter(pl.col("ticker") == symbol).sort("session")
            for symbol in ("SPY", "QQQ", "IWM")
        }
        if self.inputs.vix is not None and self.inputs.vix.is_file():
            out["VIX"] = vix_frame(pl.read_parquet(self.inputs.vix))
        return out

    def frame(self, instrument_ids: Sequence[str]) -> pl.DataFrame:
        """Prepared rows of some instruments, with the stored percentiles."""
        parts: list[pl.DataFrame] = []
        by_bucket: dict[int, list[str]] = {}
        for instrument in instrument_ids:
            by_bucket.setdefault(bucket_of(instrument), []).append(instrument)
        for bucket, ids in sorted(by_bucket.items()):
            rows = pl.read_parquet(self.path("buckets", bucket)).filter(
                pl.col("instrument_id").is_in(ids)
            )
            pct = pl.read_parquet(self.path("pct", bucket)).filter(
                pl.col("instrument_id").is_in(ids)
            )
            parts.append(rows.join(pct, on=["session", "instrument_id"], how="left"))
        if not parts:
            raise LookupError("aucun instrument demandé")
        return pl.concat(parts, how="diagonal_relaxed").sort("instrument_id", "session")

    def results(self, columns: Sequence[str] | None = None) -> pl.LazyFrame:
        return pl.scan_parquet([self.path("results", b) for b in range(BUCKETS)]).select(
            columns or pl.all()
        )

    # --- building -----------------------------------------------------------------------

    def build(self, calendar: TradingCalendar, log: Log = print) -> None:
        if self.is_built():
            log(f"Features déjà calculées ({self.key}) : cache réutilisé.")
            return
        if self.dir.exists():
            shutil.rmtree(self.dir)  # an interrupted build: start again
        self.dir.mkdir(parents=True)
        log(f"Calcul des features ({self.key}) dans {self.dir}")
        self._repartition(calendar, log)
        stages = self._rank_stages()
        self._percentiles(stages, log)
        self._results(log)
        meta = {
            "key": self.key,
            "version": FEATURES_VERSION,
            "programs": {k: p.canonical for k, p in sorted(self.programs.items())},
            "inputs": [str(p) for p in self.inputs.files()],
        }
        self.done.write_text(json.dumps(meta, indent=2), encoding="utf-8", newline="\n")
        log("Features calculées.")

    def _rank_stages(self) -> list[RankStage]:
        stages: list[RankStage] = []
        for program in self.programs.values():
            for stage in program.ranks:
                if all(s.pct_column != stage.pct_column for s in stages):
                    stages.append(stage)
        return stages

    def _repartition(self, calendar: TradingCalendar, log: Log) -> None:
        members = (
            pl.scan_parquet(list(self.inputs.universe.values()))
            .select("session", "instrument_id")
            .collect()
        )
        ever = members.get_column("instrument_id").unique().to_list()
        shares = self._shares(log)
        staging = self.dir / "staging"
        for year, path in sorted(self.inputs.daily.items()):
            rows = (
                pl.scan_parquet(path)
                .select(INPUT_COLUMNS)
                .filter(pl.col("instrument_id").is_in(ever))
                .collect()
                .join(
                    members.with_columns(pl.lit(True).alias(lib.IN_UNIVERSE)),
                    on=["session", "instrument_id"],
                    how="left",
                )
                .with_columns(pl.col(lib.IN_UNIVERSE).fill_null(False))
            )
            rows = _with_bucket(rows)
            for (bucket,), part in rows.partition_by("__bucket", as_dict=True).items():
                out = staging / f"bucket={int(bucket):02d}" / f"year={year}.parquet"
                out.parent.mkdir(parents=True, exist_ok=True)
                part.drop("__bucket").write_parquet(out)
            log(f"  répartition {year} : {rows.height:,} lignes".replace(",", " "))
        for bucket in range(BUCKETS):
            folder = staging / f"bucket={bucket:02d}"
            files = sorted(folder.glob("year=*.parquet")) if folder.exists() else []
            frame = (
                pl.concat([pl.read_parquet(f) for f in files])
                if files
                else pl.DataFrame(schema=_input_schema())
            )
            out = self.path("buckets", bucket)
            out.parent.mkdir(parents=True, exist_ok=True)
            frame = prepare(frame, calendar)
            if shares is not None:
                frame = attach_shares(frame, shares)
            frame.write_parquet(out)
        shutil.rmtree(staging, ignore_errors=True)

    def _shares(self, log: Log) -> pl.DataFrame | None:
        """Share counts when a program reads MKT_CAP; an absent file leaves it unknown."""
        if not self.with_shares:
            return None
        path = self.inputs.shares
        if path is None or not path.is_file():
            log("  nombre d'actions absent (noam data build-shares) : MKT_CAP inconnue")
            return pl.DataFrame(
                schema={
                    lib.GROUP: pl.String,
                    "end": pl.Date,
                    "filed": pl.Date,
                    "shares": pl.Float64,
                }
            )
        return pl.read_parquet(path)

    def _percentiles(self, stages: Sequence[RankStage], log: Log) -> None:
        keys = ["session", "instrument_id", lib.IN_UNIVERSE]
        refs = self.references()
        references: dict[str, tuple[str, pl.Expr]] = {}
        for program in self.programs.values():
            references.update(program.references)
        programs = {s.arg_column: _numeric(s, references) for s in stages}
        for bucket in range(BUCKETS):  # arguments, on each instrument's history
            frame = pl.read_parquet(self.path("buckets", bucket))
            args = evaluate(frame, programs, refs).select(*keys, *programs)
            out = self.path("args", bucket)
            out.parent.mkdir(parents=True, exist_ok=True)
            args.write_parquet(out)
        years = sorted(self.inputs.daily)
        pct_parts: dict[int, list[pl.DataFrame]] = {b: [] for b in range(BUCKETS)}
        for year in years:  # ranks, over the whole universe of each session
            rows = (
                pl.scan_parquet([self.path("args", b) for b in range(BUCKETS)])
                .filter(pl.col("session").dt.year() == year)
                .collect()
            )
            ranked = rows.select(
                "session",
                "instrument_id",
                *[percentile(pl.col(s.arg_column)).alias(s.pct_column) for s in stages],
            )
            ranked = _with_bucket(ranked)
            for (bucket,), part in ranked.partition_by("__bucket", as_dict=True).items():
                pct_parts[int(bucket)].append(part.drop("__bucket"))
            log(f"  percentiles {year}")
        for bucket in range(BUCKETS):
            parts = pct_parts[bucket]
            pct = (
                pl.concat(parts)
                if parts
                else pl.DataFrame(
                    schema={"session": pl.Date, "instrument_id": pl.String}
                    | {s.pct_column: pl.Float64 for s in stages}
                )
            )
            pct.write_parquet(_mkparent(self.path("pct", bucket)))
        shutil.rmtree(self.dir / "args", ignore_errors=True)

    def _results(self, log: Log) -> None:
        refs = self.references()
        keep = ["session", "instrument_id", "ticker", lib.IN_UNIVERSE]
        for bucket in range(BUCKETS):
            frame = pl.read_parquet(self.path("buckets", bucket)).join(
                pl.read_parquet(self.path("pct", bucket)),
                on=["session", "instrument_id"],
                how="left",
            )
            out = evaluate(frame, self.programs, refs).select(*keep, *self.programs)
            out.write_parquet(_mkparent(self.path("results", bucket)))
            if bucket % 8 == 7:
                log(f"  règles : {bucket + 1} / {BUCKETS} paquets")


def vix_frame(vix: pl.DataFrame) -> pl.DataFrame:
    """The CBOE VIX index as a reference series: an index, so no volume and no split
    (F = 1); a missing open, high or low is taken from the close."""
    close = pl.col("close")
    return vix.sort("session").select(
        pl.col("session"),
        pl.lit("VIX").alias(lib.GROUP),
        pl.lit("VIX").alias("ticker"),
        pl.coalesce("open", close).alias(lib.OPEN),
        pl.coalesce("high", close).alias(lib.HIGH),
        pl.coalesce("low", close).alias(lib.LOW),
        close.alias(lib.CLOSE),
        pl.lit(None, pl.Float64).alias(lib.VOLUME),
        pl.lit(None, pl.Float64).alias(lib.VOLUME_RTH),
        pl.lit(1.0).alias(lib.FACTOR),
    )


def _numeric(stage: RankStage, references: dict[str, tuple[str, pl.Expr]]) -> Program:
    return Program(
        text=stage.arg_column,
        canonical=stage.arg_column,
        space="daily",
        kind="num",
        expr=stage.arg,
        references=dict(references),
    )


def _with_bucket(rows: pl.DataFrame) -> pl.DataFrame:
    ids = rows.get_column("instrument_id").unique().to_list()
    buckets = pl.DataFrame(
        {"instrument_id": ids, "__bucket": [bucket_of(i) for i in ids]},
        schema={"instrument_id": pl.String, "__bucket": pl.Int64},
    )
    return rows.join(buckets, on="instrument_id", how="left")


def _mkparent(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _input_schema() -> dict[str, pl.DataType]:
    schema: dict[str, pl.DataType] = {
        "session": pl.Date(),
        "instrument_id": pl.String(),
        "ticker": pl.String(),
    }
    for column in INPUT_COLUMNS[3:]:
        schema[column] = pl.Float64()
    schema[lib.IN_UNIVERSE] = pl.Boolean()
    return schema
