"""Phase 2 of the plan v2: each measure against the result of the trade, on the training only
(D83, D65, ADR 0032).

For each pivot, the reading is the first executed signal that passes ENT-002 and ENT-003
(`ent`), with the rules of the laboratory screens (`noam.lab.views`): trades refused by a hard
rule or filled at their stop are left out. Every measure known before the entry (D-1, open,
09:35) gets:

- its deciles over the whole training, then the same bins by year and by SA of D-1 (the bounds
  of the whole training, as on the screen): trades, win rate and net expectancy;
- its rank correlation with the net R of the counted trades, over 2018-2022 and year by year.

What makes a measure "good" is fixed here, before any result is read:

1. its correlation over the training goes beyond chance: two-sided p < `GOOD_P`, against
   rotations of the results in time inside each year (below);
2. its sign is the same in at least `STABLE_YEARS` of the 5 years (guard of D65), a year with
   fewer than `YEAR_TRADES` trades counting as a different sign.

Chance: the ranks of R are shifted in time inside each year by a random number of trades, the
measures stay in place. A shift keeps what makes the rows dependent (trades of a same session
share the market; a stock comes back day after day), which a plain shuffle would break. On each
rotation, the count of good measures is made again with the same rules: its mean is the number
of good measures expected by chance.

Nothing here reads the test or the validation: `LabTable` refuses any other dataset (D62).
"""

from __future__ import annotations

import csv
import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt
import polars as pl

from noam.lab.columns import ENTERED, WHICH_FR
from noam.lab.views import LabTable, Reading

GOOD_P = 0.05
STABLE_YEARS = 4
YEAR_TRADES = 20  # fewer trades in a year: its sign is not counted as stable
MIN_TRADES = 30  # fewer trades with a value: the measure is not tested (D65)
ROTATIONS = 500
SEED = 20261219
SHIFT = (0.1, 0.9)  # the rotation of a year moves its results by 10 % to 90 % of its trades
FOLDER = "exploration_{name}"

# Defects of D85 (docs/data_issues.md, sections 10 to 12), fixed in candidates_v3.
D85_MEASURES = {
    "mkt_cap": "capitalisation : nombres d'actions x1000, titre rattaché à une autre société, "
    "dépôts d'une ancienne société",
    "earn_last_sessions": "annonces : titre rattaché à une autre société, dépôts d'une "
    "ancienne société (non contrôlés)",
}
D85_TICKERS = (
    "BNTX", "WTW", "VSLR", "WWD", "CCL", "AZPN",  # §10, shares x1000 (AZPN: /1000)
    "APA", "NNDM", "ANGI", "OCGN", "MBOT", "LLIT",  # §11, filings of a former company
    "ARRY", "MDSO", "WRD", "ARQL",  # §12, ticker linked to another company
)  # fmt: skip

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class MeasureTest:
    pivot: str
    measure: str
    group: str
    trades: int
    rho: float
    p: float
    rho_by_year: dict[int, float | None]
    stable_years: int
    good: bool
    d85: str | None


@dataclass(frozen=True)
class PivotSummary:
    pivot: str
    candidates: int
    counted: int
    set_aside: dict[str, int]
    d85_trades: int
    tested: int
    good: int
    chance_mean: float
    chance_q95: int


@dataclass
class Exploration:
    dataset: str
    manifest: dict[str, Any]
    years: list[int]
    sa_levels: list[float]
    measures: list[str]
    rotations: int
    seed: int
    # measures of each pivot (the ceiling of D86), tested with that pivot only
    pivot_measures: dict[str, list[str]] = field(default_factory=lambda: dict[str, list[str]]())
    pivots: list[PivotSummary] = field(default_factory=lambda: list[PivotSummary]())
    tests: list[MeasureTest] = field(default_factory=lambda: list[MeasureTest]())
    deciles: list[dict[str, Any]] = field(default_factory=lambda: list[dict[str, Any]]())


# --- statistics ------------------------------------------------------------------------------


def ranks(values: FloatArray) -> FloatArray:
    """Average ranks, ties shared."""
    return pl.Series(values).rank("average").to_numpy().astype(np.float64)


def correlation(x: FloatArray, y: FloatArray) -> FloatArray:
    """Pearson correlation of `x` (n) with each row of `y` (k x n); 0 for a constant side."""
    xc = x - x.mean()
    yc = y - y.mean(axis=-1, keepdims=True)
    nx = math.sqrt(float((xc * xc).sum()))
    ny = np.sqrt((yc * yc).sum(axis=-1))
    with np.errstate(invalid="ignore", divide="ignore"):
        out = (yc @ xc) / (nx * ny)
    return np.where((ny > 0) & (nx > 0), out, 0.0)


def rotations(
    result_ranks: FloatArray, years: npt.NDArray[np.int64], count: int, seed: int
) -> FloatArray:
    """`count` copies of `result_ranks` (in time order), each year shifted on its own."""
    rng = np.random.default_rng(seed)
    out = np.empty((count, result_ranks.size), dtype=np.float64)
    for year in np.unique(years):
        at = np.flatnonzero(years == year)
        n = at.size
        low, high = max(1, int(n * SHIFT[0])), max(1, int(n * SHIFT[1]))
        shifts = rng.integers(low, high + 1, size=count) if n > 1 else np.zeros(count, int)
        block = result_ranks[at]
        for k, s in enumerate(shifts):
            out[k, at] = np.roll(block, int(s))
    return out


def two_sided_p(observed: float, chance: FloatArray) -> float:
    return float((1 + (np.abs(chance) >= abs(observed) - 1e-12).sum()) / (chance.size + 1))


def stable_years(rho: float, by_year: Sequence[float | None]) -> int:
    if rho == 0:
        return 0
    return sum(1 for r in by_year if r is not None and r != 0 and (r > 0) == (rho > 0))


# --- exploration -----------------------------------------------------------------------------


def explore(table: LabTable, name: str, *, count: int = ROTATIONS, seed: int = SEED) -> Exploration:
    rows = table.rows
    years = sorted(int(y) for y in rows.get_column("session").dt.year().unique().to_list())
    sa_levels = sorted(float(v) for v in rows.get_column("sa_d1").drop_nulls().unique().to_list())
    groups = {c["name"]: c["group"] for c in table.dictionary}
    out = Exploration(name, table.manifest, years, sa_levels, table.measures, count, seed)
    for index, pivot in enumerate(table.pivots):
        reading = Reading(pivot, ENTERED)
        out.pivot_measures[pivot] = table.pivot_measures(pivot)
        summary, tests = _pivot(table, reading, years, groups, count, seed + index)
        out.pivots.append(summary)
        out.tests.extend(tests)
        out.deciles.extend(_deciles(table, reading, years, sa_levels))
    return out


def _pivot(
    table: LabTable,
    reading: Reading,
    years: list[int],
    groups: dict[str, str],
    count: int,
    seed: int,
) -> tuple[PivotSummary, list[MeasureTest]]:
    trades = table.trades(reading)
    counted = trades.get_column("counted").to_numpy()
    rows = table.rows.filter(pl.Series(counted))  # sorted by session: time order
    result = trades.filter(pl.col("counted")).get_column("result").to_numpy().astype(np.float64)
    year_of = rows.get_column("session").dt.year().to_numpy().astype(np.int64)
    result_ranks = ranks(result)
    chance = rotations(result_ranks, year_of, count, seed)
    aside = dict(trades.drop_nulls("reason").group_by("reason").len().iter_rows())

    tests: list[MeasureTest] = []
    chance_good = np.zeros(count, dtype=np.int64)
    for measure in [*table.measures, *table.pivot_measures(reading.pivot)]:
        values = rows.get_column(measure).cast(pl.Float64).to_numpy().astype(np.float64)
        known = ~np.isnan(values)
        if known.sum() < MIN_TRADES or np.unique(values[known]).size < 2:
            continue
        x = ranks(values[known])
        y, ys = result_ranks[known], chance[:, known]
        rho = float(correlation(x, y[None, :])[0])
        rho_chance = correlation(x, ys)
        by_year: list[float | None] = []
        by_year_chance: list[FloatArray | None] = []
        for year in years:
            inside = year_of[known] == year
            if inside.sum() < YEAR_TRADES:
                by_year.append(None)
                by_year_chance.append(None)
                continue
            xi = x[inside]
            by_year.append(float(correlation(xi, y[inside][None, :])[0]))
            by_year_chance.append(correlation(xi, ys[:, inside]))
        p = two_sided_p(rho, rho_chance)
        stable = stable_years(rho, by_year)
        tests.append(
            MeasureTest(
                pivot=reading.pivot,
                measure=measure,
                group=groups.get(measure, ""),
                trades=int(known.sum()),
                rho=rho,
                p=p,
                rho_by_year=dict(zip(years, by_year, strict=True)),
                stable_years=stable,
                good=p < GOOD_P and stable >= STABLE_YEARS,
                d85=D85_MEASURES.get(measure),
            )
        )
        # the same rules on each rotation, as if it were the result
        size = np.abs(rho_chance)
        order = np.sort(size)
        beyond = count - np.searchsorted(order, size - 1e-12, side="left")
        p_chance = beyond / count  # the rotation itself included
        same = np.zeros(count, dtype=np.int64)
        for yc in by_year_chance:
            if yc is not None:
                same += ((yc != 0) & ((yc > 0) == (rho_chance > 0)) & (rho_chance != 0)).astype(
                    np.int64
                )
        chance_good += ((p_chance < GOOD_P) & (same >= STABLE_YEARS)).astype(np.int64)

    d85 = rows.filter(pl.col("ticker").is_in(D85_TICKERS)).height
    summary = PivotSummary(
        pivot=reading.pivot,
        candidates=table.rows.height,
        counted=int(counted.sum()),
        set_aside={str(k): int(v) for k, v in aside.items()},
        d85_trades=d85,
        tested=len(tests),
        good=sum(1 for t in tests if t.good),
        chance_mean=float(chance_good.mean()) if count else 0.0,
        chance_q95=int(np.quantile(chance_good, 0.95)) if count else 0,
    )
    return summary, tests


def _deciles(
    table: LabTable, reading: Reading, years: list[int], sa_levels: list[float]
) -> list[dict[str, Any]]:
    slices: list[tuple[str, int | None, float | None]] = [("tout", None, None)]
    slices += [("année", y, None) for y in years]
    slices += [("SA", None, s) for s in sa_levels]
    out: list[dict[str, Any]] = []
    for measure in [*table.measures, *table.pivot_measures(reading.pivot)]:
        for kind, year, sa in slices:
            try:
                view = table.measure(measure, reading, year=year, sa=sa)
            except LookupError:
                continue
            value = year if year is not None else sa
            for b in view["bins"]:
                out.append(
                    {
                        "pivot": reading.pivot,
                        "measure": measure,
                        "slice": kind,
                        "value": value,
                        **{k: b[k] for k in ("rank", "from", "to", "candidates", "trades")},
                        "win_rate": b["win_rate"],
                        "expectancy_r": b["expectancy_r"],
                        "expectancy_se": b["expectancy_se"],
                    }
                )
    return out


def _own(found: Exploration) -> str:
    """The measures of each pivot, as told in the method."""
    own = {len(v) for v in found.pivot_measures.values()}
    if not any(own):
        return ""
    count = "/".join(str(n) for n in sorted(own))
    return f", plus {count} mesures propres à chaque pivot (plafond, D86)"


# --- report ----------------------------------------------------------------------------------


def _num(x: float | None, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return ""
    return f"{x:.{digits}f}".replace(".", ",")


def _table(head: Sequence[str], rows: Sequence[Sequence[Any]]) -> list[str]:
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    lines += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return lines


def write_exploration(found: Exploration, folder: Path, commit: str | None, made_on: date) -> Path:
    """rapport.md, mesures.csv, deciles.csv and manifest.json in `folder` (replaced)."""
    folder.mkdir(parents=True, exist_ok=True)
    tests = [asdict(t) for t in found.tests]
    with (folder / "mesures.csv").open("w", encoding="utf-8", newline="") as f:
        head = ["pivot", "measure", "group", "trades", "rho", "p", "stable_years", "good", "d85"]
        head += [f"rho_{y}" for y in found.years]
        w = csv.writer(f)
        w.writerow(head)
        for t in tests:
            by_year = t.pop("rho_by_year")
            w.writerow([t[k] for k in head[:9]] + [by_year[y] for y in found.years])
    pl.DataFrame(
        found.deciles,
        schema={
            "pivot": pl.String,
            "measure": pl.String,
            "slice": pl.String,
            "value": pl.Float64,
            "rank": pl.Int64,
            "from": pl.Float64,
            "to": pl.Float64,
            "candidates": pl.Int64,
            "trades": pl.Int64,
            "win_rate": pl.Float64,
            "expectancy_r": pl.Float64,
            "expectancy_se": pl.Float64,
        },
        orient="row",
    ).write_csv(folder / "deciles.csv")
    manifest = {
        "dataset": found.dataset,
        "dataset_version": found.manifest.get("version"),
        "dataset_strategy_hash": found.manifest.get("strategy", {}).get("content_hash"),
        "period": found.manifest.get("period"),
        "reading": f"{ENTERED} : {WHICH_FR[ENTERED]}",
        "measures": len(found.measures),
        "pivot_measures": {k: len(v) for k, v in found.pivot_measures.items()},
        "pivots": [p.pivot for p in found.pivots],
        "rotations": found.rotations,
        "seed": found.seed,
        "rules": {
            "good_p": GOOD_P,
            "stable_years": STABLE_YEARS,
            "year_trades": YEAR_TRADES,
            "min_trades": MIN_TRADES,
            "shift": list(SHIFT),
        },
        "commit": commit,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report = _report(found, commit, made_on)
    (folder / "rapport.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    return folder


def _report(found: Exploration, commit: str | None, made_on: date) -> list[str]:
    period = found.manifest.get("period", {})
    lines = [
        f"# Exploration des mesures (phase 2 du plan v2) : {found.dataset}",
        "",
        "Entraînement seulement : "
        f"{period.get('from')} → {period.get('to')}. **Vrais résultats : ce rapport reste dans "
        "DATA_ROOT, jamais dans le dépôt public.** Généré le "
        f"{made_on.isoformat()}, commit {(commit or 'inconnu')[:12]}, jeu de données "
        f"version {found.manifest.get('version')}.",
        "",
        "## Méthode (fixée avant de lire un résultat)",
        "",
        f"- Lecture : {WHICH_FR[ENTERED]}, par pivot. Trades écartés comme dans le "
        "laboratoire : refusés par une hard rule (HR-03, HR-04, inconnu compris), ou exécutés à "
        "leur stop ou dessous. Résultat : R net (commissions IBKR Fixed et slippage).",
        f"- {len(found.measures)} mesures connues avant l'entrée (D-1, ouverture, 09:35), sur "
        f"{len(found.pivots)} pivots{_own(found)}. Une mesure n'est testée que si au moins "
        f"{MIN_TRADES} trades ont une valeur et qu'elle n'est pas constante.",
        "- Déciles : bornes de tout l'entraînement (comme à l'écran), puis mêmes bornes par "
        "année et par SA de D-1. Taux de réussite : part des trades à R > 0.",
        "- Lien mesure → résultat : corrélation des rangs (rangs de R sur tous les trades "
        "comptés), sur 2018-2022 et année par année.",
        f"- **Bonne mesure** : corrélation au-delà du hasard (p bilatéral < {_num(GOOD_P)}) et "
        f"même signe au moins {STABLE_YEARS} années sur {len(found.years)} (garde-fou D65 ; une "
        f"année de moins de {YEAR_TRADES} trades ne compte pas).",
        f"- **Hasard** : {found.rotations} rotations des résultats dans le temps, à l'intérieur "
        f"de chaque année (décalage de {int(SHIFT[0] * 100)} à {int(SHIFT[1] * 100)} % des "
        f"trades de l'année), graine {found.seed}. Une rotation garde la dépendance entre "
        "trades proches (même séance, même titre d'un jour à l'autre) ; sur chacune, les mêmes "
        "règles donnent un nombre de bonnes mesures : sa moyenne est le nombre attendu par "
        "hasard.",
        "- Les trades d'un même titre peuvent se chevaucher (ADR 0032) : les lignes ne sont pas "
        "indépendantes, d'où les rotations plutôt qu'un simple tirage.",
        "",
        "## Défauts de données de D85",
        "",
        "Mesures touchées, marquées ⚠ dans les tableaux :",
        "",
        *[f"- `{k}` : {v}." for k, v in D85_MEASURES.items()],
        "",
        "La lecture elle-même en dépend aussi : la dispense du RVOL au-dessus de 10 Md$ "
        "(ENT-002) lit la capitalisation, et HR-04 les dates d'annonces. Titres connus "
        "(data_issues §10 à 12) : " + ", ".join(D85_TICKERS) + ". À relire sur candidates_v3.",
        "",
        "## Résumé par pivot",
        "",
        *_table(
            [
                "Pivot",
                "Candidats",
                "Trades comptés",
                "Écartés (hard rules / au stop)",
                "Trades des titres D85",
                "Mesures testées",
                "Bonnes mesures",
                "Attendues par hasard (moyenne)",
                "95 % des tirages au hasard : au plus",
            ],
            [
                [
                    p.pivot,
                    p.candidates,
                    p.counted,
                    f"{p.set_aside.get('hard_rules', 0)} / {p.set_aside.get('at_stop', 0)}",
                    p.d85_trades,
                    p.tested,
                    p.good,
                    _num(p.chance_mean, 1),
                    p.chance_q95,
                ]
                for p in found.pivots
            ],
        ),
        "",
    ]
    deciles = pl.DataFrame(found.deciles) if found.deciles else None
    for summary in found.pivots:
        lines += _pivot_section(found, summary, deciles)
    return lines


def _pivot_section(
    found: Exploration, summary: PivotSummary, deciles: pl.DataFrame | None
) -> list[str]:
    mine = sorted(
        (t for t in found.tests if t.pivot == summary.pivot), key=lambda t: (-abs(t.rho), t.measure)
    )
    lines = [
        f"## {summary.pivot}",
        "",
        "### Mesures, de la plus liée au résultat à la moins liée",
        "",
    ]
    lines += _table(
        [
            "Mesure",
            "Groupe",
            "Trades",
            "Corrélation",
            "p",
            *map(str, found.years),
            "Années même signe",
            "Bonne",
        ],
        [
            [
                ("⚠ " if t.d85 else "") + t.measure,
                t.group,
                t.trades,
                _num(t.rho, 3),
                _num(t.p, 3),
                *[_num(t.rho_by_year[y], 3) for y in found.years],
                t.stable_years,
                "oui" if t.good else "",
            ]
            for t in mine
        ],
    )
    if deciles is None:
        return [*lines, ""]
    here = deciles.filter(pl.col("pivot") == summary.pivot)
    for title, key, digits in (
        ("Espérance nette par décile (R), tout l'entraînement", "expectancy_r", 2),
        ("Taux de réussite par décile, tout l'entraînement", "win_rate", 2),
        ("Trades par décile, tout l'entraînement", "trades", 0),
    ):
        lines += ["", f"### {title}", ""]
        rows = []
        for t in mine:
            bins = here.filter((pl.col("measure") == t.measure) & (pl.col("slice") == "tout"))
            cells = [_cell(v, digits) for v in bins.sort("rank").get_column(key).to_list()]
            rows.append([("⚠ " if t.d85 else "") + t.measure, *cells, *[""] * (10 - len(cells))])
        lines += _table(["Mesure", *[f"D{i}" for i in range(1, 11)]], rows)
    good = [t for t in mine if t.good]
    if good:
        lines += ["", "### Bonnes mesures : déciles par année et par SA", ""]
    for t in good:
        lines += ["", f"#### {t.measure}", ""]
        bins = here.filter((pl.col("measure") == t.measure) & (pl.col("slice") != "tout"))
        rows = []
        for (kind, value), part in bins.group_by(["slice", "value"], maintain_order=True):
            part = part.sort("rank")
            label = f"{kind} {int(value) if kind == 'année' else _num(value)}"
            cells = [
                f"{_cell(e, 2)} ({n})"
                for e, n in zip(
                    part.get_column("expectancy_r"), part.get_column("trades"), strict=True
                )
            ]
            rows.append([label, *cells, *[""] * (10 - len(cells))])
        lines += _table(["Tranche (espérance, trades)", *[f"D{i}" for i in range(1, 11)]], rows)
    return [*lines, ""]


def _cell(value: Any, digits: int) -> str:
    if value is None:
        return ""
    if digits == 0:
        return str(int(value))
    return _num(float(value), digits)
