"""Inventory of the breakouts of a consolidation (D90, D91; ADR 0108).

Each row of a lab dataset (one stock and one session D of the widened funnel, D87) is
classified with the daily bar of D, against the consolidation of the 5 sessions up to D-1:

- a **breakout** of definition A, B or C (nested: C within B within A): the close of D is
  above the highest body of the 5 sessions (`pivot_body5`, D84) by at least k ADR20, with a
  relative volume of D of at least `rvol`, after a tightening (mean body and range of the 5
  sessions against those of the impulse, `body5_to_imp`, `range5_to_imp`, known at D-1);
- a **counter-example**: the same tightening and the close of D-1 at most 1 ADR under the
  pivot, but the close of D under the pivot: ``rejected`` (the high of D went above it),
  ``below`` (the close of D under the lowest body of the 5 sessions), else ``short``.

Only what the bar of D shows: no later session is read, and no trade result is computed.
Prices at the scale of D (the scale of the pivots of the dataset).
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar

CONSOLIDATION = 5  # sessions up to D-1, as pivot_body5
AVERAGE_VOLUME = 50  # sessions up to D-1, for the relative volume of D
COUNTER_BODY_MAX = 0.8  # tightening of the counter-examples, as definition A
COUNTER_PIVOT_MAX_ADR = 1.0  # close of D-1 at most this far under the pivot
SAMPLE_BREAKOUTS = 150
SAMPLE_COUNTERS = 150
MIN_GAP_SESSIONS = 20  # between two rows of one stock in the sample
MAX_PER_STOCK = 2
SEED = 20261224
SHOWN_AFTER_REPLAY = 60  # sessions after a replay window where no D is drawn (chart of 60)
COUNTER_KINDS = ("rejected", "short", "below")


@dataclass(frozen=True)
class Definition:
    name: str
    k_adr: float  # close of D above the pivot, in ADR20
    rvol: float  # volume of D / mean volume of the 50 sessions up to D-1
    body_max: float  # body5_to_imp
    range_max: float | None  # range5_to_imp

    def expr(self) -> pl.Expr:
        e = (
            (pl.col("brk_adr") >= self.k_adr)
            & (pl.col("rvol_d") >= self.rvol)
            & (pl.col("body5_to_imp") <= self.body_max)
        )
        return e if self.range_max is None else e & (pl.col("range5_to_imp") <= self.range_max)


DEFINITIONS = (
    Definition("A", 0.25, 1.2, 0.8, None),
    Definition("B", 0.5, 1.5, 0.6, 0.8),
    Definition("C", 1.0, 2.0, 0.5, 0.7),
)

DATASET_COLUMNS = (
    "session",
    "instrument_id",
    "ticker",
    "noam_strict",
    "adr20",
    "close_d1",
    "pivot_body5",
    "body5_to_imp",
    "range5_to_imp",
    "sa_0930",
    "sa_0935",
)


def day_bars(store: Path, instrument_ids: Sequence[str], first: date, last: date) -> pl.DataFrame:
    """Bar of each session at its own scale, with the lowest and highest body of the 5
    sessions before it and the mean volume of the 50 before it (adjusted volume)."""
    ids = pl.Series(list(instrument_ids)).implode()
    body_hi = pl.max_horizontal("open", "close")
    body_lo = pl.min_horizontal("open", "close")
    by = "instrument_id"
    return (
        pl.scan_parquet(store / "buckets" / "*.parquet")
        .select("session", "instrument_id", "open", "high", "low", "close", "volume", "adj_factor")
        .filter(pl.col("instrument_id").is_in(ids) & pl.col("session").is_between(first, last))
        .unique(["session", "instrument_id"], keep="first")  # data_issues.md § 14
        .sort(by, "session")
        .with_columns(
            body_hi.rolling_max(CONSOLIDATION).shift(1).over(by).alias("__hi5"),
            body_lo.rolling_min(CONSOLIDATION).shift(1).over(by).alias("__lo5"),
            pl.col("volume").rolling_mean(AVERAGE_VOLUME).shift(1).over(by).alias("__v50"),
        )
        .select(
            "session",
            "instrument_id",
            *[(pl.col(c) / pl.col("adj_factor")).alias(f"{c}_d") for c in ("high", "close")],
            (pl.col("__hi5") / pl.col("adj_factor")).alias("pivot5_check"),
            (pl.col("__lo5") / pl.col("adj_factor")).alias("low_body5"),
            (pl.col("volume") / pl.col("__v50")).alias("rvol_d"),
        )
        .collect()
    )


def classify(rows: pl.DataFrame) -> pl.DataFrame:
    """Breakout flags (`def_A`…) and counter-example kind (`counter`) of dataset rows joined
    with `day_bars`."""
    adr = pl.col("adr20") / 100 * pl.col("pivot_body5")
    rows = rows.with_columns(
        ((pl.col("close_d") - pl.col("pivot_body5")) / adr).alias("brk_adr"),
        ((pl.col("high_d") - pl.col("pivot_body5")) / adr).alias("high_brk_adr"),
        ((pl.col("pivot_body5") - pl.col("close_d1")) / adr).alias("pivot_above_adr"),
        pl.col("session").dt.year().alias("year"),
    )
    context = (pl.col("body5_to_imp") <= COUNTER_BODY_MAX) & (
        pl.col("pivot_above_adr") <= COUNTER_PIVOT_MAX_ADR
    )
    counter = (
        pl.when(~context | (pl.col("brk_adr") >= 0))
        .then(pl.lit(None, pl.String))
        .when(pl.col("close_d") < pl.col("low_body5"))
        .then(pl.lit("below"))
        .when(pl.col("high_brk_adr") > 0)
        .then(pl.lit("rejected"))
        .otherwise(pl.lit("short"))
    )
    return rows.with_columns(
        *[d.expr().fill_null(False).alias(f"def_{d.name}") for d in DEFINITIONS],
        counter.alias("counter"),
    )


def inventory(data_root: Path, name: str, store: Path) -> pl.DataFrame:
    """Every row of the dataset `name`, classified."""
    rows = pl.read_parquet(data_root / "dataset" / f"{name}.parquet", columns=list(DATASET_COLUMNS))
    first = date(rows["session"].min().year - 1, 1, 1)  # type: ignore[union-attr]
    last = rows["session"].max()
    assert isinstance(last, date)
    bars = day_bars(store, rows["instrument_id"].unique().to_list(), first, last)
    return classify(rows.join(bars, on=["session", "instrument_id"], how="left"))


def stratum(row: dict[str, object]) -> str | None:
    """The stratum of a row in the sample: the narrowest definition, or the counter kind."""
    for d in reversed(DEFINITIONS):
        if row[f"def_{d.name}"]:
            return d.name
    kind = row["counter"]
    return None if kind is None else f"counter_{kind}"


def draw_sample(
    rows: pl.DataFrame,
    calendar: TradingCalendar,
    excluded: Sequence[tuple[str, date, date]] = (),
    seed: int = SEED,
) -> pl.DataFrame:
    """About 150 breakouts (50 of each stratum C, B without C, A without B) and 150
    counter-examples (50 of each kind), spread evenly over the years, a stock at most
    `MAX_PER_STOCK` times and `MIN_GAP_SESSIONS` apart; `excluded`: (stock, first, last)
    spans not to show (the windows of the replays, D88)."""
    rng = random.Random(seed)
    data = rows.with_columns(
        pl.struct(*[f"def_{d.name}" for d in DEFINITIONS], "counter")
        .map_elements(stratum, return_dtype=pl.String)
        .alias("stratum")
    ).filter(pl.col("stratum").is_not_null())
    for iid, lo, hi in excluded:
        data = data.filter(
            ~((pl.col("instrument_id") == iid) & pl.col("session").is_between(lo, hi))
        )
    quotas = {d.name: SAMPLE_BREAKOUTS // len(DEFINITIONS) for d in DEFINITIONS} | {
        f"counter_{k}": SAMPLE_COUNTERS // len(COUNTER_KINDS) for k in COUNTER_KINDS
    }
    years = sorted(data["year"].unique().to_list())
    taken: dict[str, list[date]] = {}
    picked: list[dict[str, object]] = []
    used: set[tuple[object, object]] = set()

    def free(row: dict[str, object]) -> bool:
        past = taken.get(str(row["instrument_id"]), [])
        d = row["session"]
        assert isinstance(d, date)
        return len(past) < MAX_PER_STOCK and all(
            len(calendar.sessions_in_range(min(d, p), max(d, p))) > MIN_GAP_SESSIONS + 1
            for p in past
        )

    def take(pool: list[dict[str, object]], n: int) -> int:
        got = 0
        for row in pool:
            if got == n:
                break
            key = (row["instrument_id"], row["session"])
            if key in used or not free(row):
                continue
            used.add(key)
            d = row["session"]
            assert isinstance(d, date)
            taken.setdefault(str(row["instrument_id"]), []).append(d)
            picked.append(row)
            got += 1
        return got

    for name, quota in quotas.items():
        pools = {
            y: data.filter((pl.col("stratum") == name) & (pl.col("year") == y))
            .sort("session", "instrument_id")
            .to_dicts()
            for y in years
        }
        for pool in pools.values():
            rng.shuffle(pool)
        missing = sum(quota // len(years) - take(pools[y], quota // len(years)) for y in years)
        missing += quota - (quota // len(years)) * len(years)
        spare = [r for y in years for r in pools[y]]
        rng.shuffle(spare)
        take(spare, missing)
    out = pl.DataFrame(picked, schema=data.schema)
    order = list(range(out.height))
    rng.shuffle(order)  # shown mixed: nothing tells a breakout from a counter-example
    return out.with_columns(pl.Series("shown", order, dtype=pl.Int32)).sort("shown")


def counts(rows: pl.DataFrame) -> dict[str, dict[str, dict[str, int]]]:
    """Rows per definition and counter kind, by year and by SA at 09:30 and 09:35 (all /
    strict funnel); no outcome."""
    groups = {f"def_{d.name}": pl.col(f"def_{d.name}") for d in DEFINITIONS} | {
        f"counter_{k}": pl.col("counter") == k for k in COUNTER_KINDS
    }
    out: dict[str, dict[str, dict[str, int]]] = {}
    for name, cond in groups.items():
        part = rows.filter(cond)
        table: dict[str, dict[str, int]] = {
            "total": {"all": part.height, "strict": part.filter("noam_strict").height},
            "stocks": {"all": part["instrument_id"].n_unique()},
        }
        for key in ("year", "sa_0930", "sa_0935"):
            table[key] = {str(k): int(v) for k, v in part.group_by(key).len().sort(key).iter_rows()}
        out[name] = table
    return out


LABELS = {
    "def_A": "Cassures A (large)",
    "def_B": "Cassures B (centrale)",
    "def_C": "Cassures C (stricte)",
    "counter_rejected": "Contre-exemples : rejet (plus haut au-dessus, clôture dessous)",
    "counter_short": "Contre-exemples : sans franchissement",
    "counter_below": "Contre-exemples : clôture sous la consolidation",
}


def report(name: str, table: dict[str, dict[str, dict[str, int]]]) -> str:
    """The counts in French, for `<name>_cassures.md`; no outcome."""
    lines = [
        f"# Inventaire des cassures de `{name}` (ADR 0108)",
        "",
        "Comptes seulement : lignes (titre, séance D) de l'entonnoir élargi ; entre "
        "parenthèses, l'entonnoir strict. Définitions emboîtées : C dans B dans A.",
        "",
    ]
    for key, label in LABELS.items():
        t = table[key]
        lines.append(
            f"- **{label}** : {t['total']['all']} ({t['total']['strict']}), "
            f"{t['stocks']['all']} titres"
        )
        for part, title in (("year", "par an"), ("sa_0930", "SA 09:30"), ("sa_0935", "SA 09:35")):
            lines.append(f"  - {title} : " + ", ".join(f"{k} : {v}" for k, v in t[part].items()))
    return "\n".join(lines) + "\n"
