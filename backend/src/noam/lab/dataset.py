"""`noam lab dataset`: the dataset of the breakout candidates (D83 phase 1, ADR 0032).

One row per candidate and session D of the train period: every stock that passes the universe,
the trend and the momentum stages of the strategy at the close of D-1. No scan nor base is
required: the union stage of the file carries a branch that lets every tradable stock through.

Columns (`lab.columns`): identity, measures known at D-1 (`lab.measures`, `lab.market`,
`lab.earnings`, `lab.lines`), the criteria of the strict funnel (`lab.criteria`, D87), the SA
known at 09:30 and 09:35 (`lab.opening_market`, D91), opening range known at 09:35
(`lab.opening`), then, per pivot
(each level of the strategy, and the resistance lines), the first signal of D, the first filled
signal that passes the entry filters and the first signal bought at the market, each with its
simulated trade (`lab.trades`, `lab.simulation`).

Outputs (`DATA_ROOT/dataset/`, regenerable): `<name>.parquet`, `<name>_colonnes.md` and
`<name>_colonnes.json` (dictionary), `<name>_rapport.md` (counts only: no result is read),
`<name>_manifest.json` and `_<name>_strategie/` (copy of the strategy file).
"""

from __future__ import annotations

import gc
import hashlib
import json
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.base.quality import data_quality_version
from noam.data.events.earnings import earnings_path
from noam.data.ingest.runlog import human_duration
from noam.data.memory import describe_memory, release_free_memory
from noam.engine.funnel import FunnelPlan, regime_sessions, run_funnel
from noam.engine.pass_a import git_commit, strategy_store
from noam.engine.pass_b import ACTIONABLE, daily_context, note_watchlist, to_session_scale
from noam.engine.pass_c import account_context, config_of
from noam.engine.session_note import open_scan_ids, spy_gaps, watchlist_expr
from noam.engine.signals import FILLED, NO_ORDER, NOT_FILLED, EntryPlan
from noam.features import library as lib
from noam.features.evaluate import evaluate
from noam.features.expr.compiler import compile_expression
from noam.features.store import BUCKETS, FeatureStore
from noam.lab.ceiling import ceiling_frame
from noam.lab.columns import (
    BASE_LEN,
    ENTERED,
    FIRST,
    IDENTITY,
    KNOWN_FR,
    MARKET,
    SESSION,
    Column,
    dictionary_text,
    pivot_columns,
)
from noam.lab.criteria import context_columns, with_context_columns
from noam.lab.earnings import EARNINGS_COLUMNS, earnings_frame
from noam.lab.lines import line_columns, line_frame
from noam.lab.market import MARKET_COLUMNS, closing_note, market_frame
from noam.lab.measures import language_programs, measure_columns, with_daily_measures
from noam.lab.opening import OR_RANGE, OR_VOLUME, opening_volume
from noam.lab.opening_market import OPENING_MARKET_COLUMNS
from noam.lab.simulation import Simulation
from noam.lab.trades import LabError, pivot_entries
from noam.lab.views import strategy_copy
from noam.research.periods import PeriodUse
from noam.strategy import schema as s
from noam.strategy.blocks.regime import sa_params
from noam.strategy.hard_rules import load_hard_rules
from noam.strategy.validate import Loaded

Log = Callable[[str], None]
DATASET_VERSION = "4"  # 4: widened funnel and criteria columns (D87), SA of the open (D91)
SESSION_COLUMNS = ("session", "instrument_id", "ticker", "open", "close", lib.FACTOR)
MEMBER_PROGRAMS = {"up": "C > C1", "rvol": "100 * V_RTH / ref(AVGV_RTH50, 1)"}


@dataclass(frozen=True)
class Dataset:
    rows: pl.DataFrame
    out: Path
    report: str


def check_train_only(use: PeriodUse) -> None:
    """The dataset holds trade results: the train period only (D62, D83)."""
    if use.touched != ("train",):
        raise LabError(
            "le jeu de données du laboratoire se calcule sur l'entraînement seulement "
            f"(périodes touchées : {', '.join(use.touched) or 'aucune'})"
        )


def check_version(out: Path, name: str) -> None:
    """Never write over a dataset of another version: the application and the labels read it."""
    path = out / f"{name}_manifest.json"
    if not path.is_file():
        return
    version = json.loads(path.read_text(encoding="utf-8")).get("version")
    if version != DATASET_VERSION:
        raise LabError(
            f"{name} existe en version {version}, ce code écrit la version {DATASET_VERSION} : "
            "choisissez un autre nom (--name)"
        )


# --- selection and measures at D-1 ----------------------------------------------------------


@dataclass(frozen=True)
class Selection:
    rows: pl.DataFrame  # candidates of each session D, with d1 and scans
    watchlist: pl.DataFrame  # funnel log of the members of the watchlist of the session note
    regime: pl.DataFrame  # `regime_sessions` of the sessions with a candidate
    excluded: int = 0  # candidates left out: two rows of the base on a session (data_issues § 14)


def select_rows(
    store: FeatureStore,
    strategy: s.Strategy,
    plan: FunnelPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
) -> Selection:
    """Pass A from the session before `start` (its watchlist gives the note of the first D-1),
    then the rows that pass every stage."""
    first = start if calendar.is_session(start) else calendar.next_session(start)
    columns = ["session", "instrument_id", "ticker", lib.IN_UNIVERSE, *plan.programs]
    results = store.results(columns).filter(pl.col("session") <= end).collect()
    refs = store.references()
    log = run_funnel(
        results, refs, calendar, plan, start=calendar.previous_session(first), end=end
    ).log
    spoilt = duplicated_windows(results, calendar, strategy.research.periods.warmup_sessions)
    log = log.join(spoilt, on="instrument_id", how="left")
    in_window = pl.col("session").is_between(pl.col("__from"), pl.col("__until")).fill_null(False)
    excluded = log.filter(
        in_window
        & pl.col("selected")
        & (pl.col("session") >= first)
        & pl.col("ticker").is_not_null()
    ).height
    log = log.filter(~in_window).drop("__from", "__until")
    off = open_scan_ids(strategy)
    # the session note of the SA reads the watchlist of the scans, as the engine (pass_b): it
    # does not depend on the stages, so widening the funnel (D87) leaves Noam's SA as it was
    in_watchlist = watchlist_expr(off)
    scans = pl.col("labels").list.eval(pl.element().filter(~pl.element().is_in(sorted(off))))
    rows = with_context_columns(
        log.filter(
            pl.col("selected") & (pl.col("session") >= first) & pl.col("ticker").is_not_null()
        ),
        strategy,
    )
    rows = rows.with_columns(
        scans.list.join(",").alias("scans"),
        pl.col("session").map_elements(calendar.previous_session, return_dtype=pl.Date).alias("d1"),
        pl.lit(ACTIONABLE).alias("kind"),
    ).sort("session", "instrument_id")
    if rows.height == 0:
        raise LabError("aucun candidat sur la période")
    days = rows.get_column("session").unique().sort().to_list()
    return Selection(
        rows,
        log.filter(in_watchlist),
        regime_sessions(plan.regime, refs, calendar, days),
        excluded,
    )


def duplicated_windows(
    results: pl.DataFrame, calendar: TradingCalendar, warmup: int
) -> pl.DataFrame:
    """Stocks with two rows of the base on a session (two symbols of one instrument trading
    together: when-issued, change of symbol, merger of funds; docs/data_issues.md § 14): their
    indicators are wrong from the first such session until `warmup` sessions after the last one
    (the longest window). instrument_id, __from, __until; until the base is corrected, they are
    left out of the dataset over this window."""
    dup = (
        results.group_by("instrument_id", "session")
        .len()
        .filter(pl.col("len") > 1)
        .group_by("instrument_id")
        .agg(pl.col("session").min().alias("__from"), pl.col("session").max().alias("__last"))
    )
    until = [calendar.session_offset(d, warmup) for d in dup.get_column("__last").to_list()]
    return dup.with_columns(pl.Series("__until", until, pl.Date)).drop("__last")


@dataclass(frozen=True)
class DailyPart:
    measures: pl.DataFrame  # d1, instrument_id, one column per measure
    members: pl.DataFrame  # session, instrument_id, up, rvol of the watchlist at the close
    breadth: dict[date, float | None]  # session -> share of the universe above its SMA50
    # every session of the candidates: ticker, adj_factor, open and close (adjusted)
    sessions: pl.DataFrame


def daily_part(
    store: FeatureStore, keys: pl.DataFrame, watchlist: pl.DataFrame, end: date
) -> DailyPart:
    """Measures of `keys` (d1, instrument_id), closing values of `watchlist` (session,
    instrument_id) and breadth. The rows after `end` are dropped before any computation."""
    refs = store.references()
    language = language_programs()
    programs = {k: compile_expression(t, "daily") for k, t in MEMBER_PROGRAMS.items()}
    names = [c.name for c in measure_columns()]
    measures: list[pl.DataFrame] = []
    members: list[pl.DataFrame] = []
    above: list[pl.DataFrame] = []
    sessions: list[pl.DataFrame] = []
    over_sma50 = (pl.col(lib.CLOSE) > lib.sma(pl.col(lib.CLOSE), 50)).over(lib.GROUP)
    for bucket in range(BUCKETS):
        rows = pl.read_parquet(store.path("buckets", bucket)).filter(pl.col("session") <= end)
        rows = rows.sort(lib.GROUP, lib.SESSION)
        above.append(
            rows.select("session", lib.IN_UNIVERSE, over_sma50.alias("above"))
            .filter(pl.col(lib.IN_UNIVERSE))
            .group_by("session")
            .agg(pl.col("above").sum().alias("n"), pl.col("above").count().alias("known"))
        )
        part = rows.join(keys.select(lib.GROUP).unique(), on=lib.GROUP, how="semi")
        if part.height:
            sessions.append(part.select(*SESSION_COLUMNS))
            pct = pl.read_parquet(store.path("pct", bucket))
            part = part.join(pct, on=["session", "instrument_id"], how="left")
            part = with_daily_measures(evaluate(part.sort(lib.GROUP, lib.SESSION), language, refs))
            measures.append(
                part.select(pl.col("session").alias("d1"), "instrument_id", *names).join(
                    keys, on=["d1", "instrument_id"], how="semi"
                )
            )
        part = rows.join(watchlist.select(lib.GROUP).unique(), on=lib.GROUP, how="semi")
        if part.height:
            members.append(
                evaluate(part, programs, refs)
                .select("session", "instrument_id", *MEMBER_PROGRAMS)
                .join(watchlist, on=["session", "instrument_id"], how="semi")
            )
    counts = pl.concat(above).group_by("session").agg(pl.col("n").sum(), pl.col("known").sum())
    return DailyPart(
        pl.concat(measures),
        pl.concat(members) if members else _no_member(),
        {d: (n / k if k else None) for d, n, k in counts.iter_rows()},
        pl.concat(sessions),
    )


def _no_member() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "session": pl.Date,
            "instrument_id": pl.String,
            "up": pl.Boolean,
            "rvol": pl.Float64,
        }
    )


# --- the build ------------------------------------------------------------------------------


def build_dataset(
    data_root: Path,
    loaded: Loaded,
    plan: FunnelPlan,
    entry: EntryPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    *,
    name: str,
    log: Log = print,
) -> Dataset:
    check_train_only(use)
    out = data_root / "dataset"
    check_version(out, name)
    assert loaded.strategy is not None
    strategy = loaded.strategy
    regime = strategy.regime
    if not isinstance(regime, s.RegimeSituationalAwareness) or not regime.enabled:
        raise LabError("jeu de données : le régime noam_situational_awareness est attendu")
    params = sa_params(regime.params)
    entries = pivot_entries(entry)
    began = time.perf_counter()

    def lap(step: str) -> None:
        spent = human_duration(time.perf_counter() - began)
        log(f"{step} ({spent} depuis le début ; {describe_memory()})")

    store = strategy_store(data_root, plan)
    store.build(calendar, log=log)
    picked = select_rows(store, strategy, plan, calendar, start, end)
    rows, excluded = picked.rows, picked.excluded
    lap(f"Sélection : {rows.height} lignes ({excluded} écartées : doublons de la base)")

    watchlist = picked.watchlist.select("session", "instrument_id")
    daily = daily_part(store, rows.select("d1", "instrument_id"), watchlist, end)
    gaps = spy_gaps(data_root, rows.get_column("d1").unique().sort().to_list())
    empty = 0.5 if regime.empty_watchlist == "neutral" else None
    notes = closing_note(daily.members, gaps, params, empty)
    market = market_frame(picked.regime, notes, daily.breadth, params, calendar)
    keys = rows.select("session", "d1", "instrument_id")
    announced = earnings_frame(keys, pl.read_parquet(earnings_path(data_root)), calendar)
    lines = line_frame(
        daily.sessions, keys.join(daily.measures, on=["d1", "instrument_id"], how="left")
    )
    lap("Mesures à D-1 calculées")
    opening = opening_volume(data_root, calendar, daily.sessions, keys, log)
    lap("Volumes de 09:30-09:35 lus")

    context = daily_context(data_root, calendar, rows)
    cands = to_session_scale(
        rows.join(context, on=["session", "instrument_id"], how="left"), plan
    ).join(lines, on=["session", "instrument_id"], how="left")
    check_unique("candidats", cands, ["session", "instrument_id"])  # before the simulation
    adr = daily.measures.select("d1", "instrument_id", "adr20")
    ceilings = ceiling_frame(
        daily.sessions,
        cands.join(adr, on=["d1", "instrument_id"], how="left"),
        list(entries),
    )
    config = config_of(strategy, strategy.research.initial_capital_usd)
    # HR-03 sessions and HR-04 index; the regime comes from `market`, not from a funnel run
    _, macro, earnings, _ = account_context(
        data_root, data_root / "dataset" / "-", config, calendar, start, end
    )
    key = _checkpoint_key(loaded, store, start, end, cands, picked.watchlist)
    saved = SimulationCheckpoint(data_root, name, key)
    reused = saved.read()
    if reused is not None:
        results, opening_market = reused
        lap("Signaux et trades repris de la simulation interrompue")
    else:
        simulation = Simulation(
            data_root,
            loaded,
            entries,
            calendar,
            start,
            end,
            params,
            market,
            note_watchlist(data_root, calendar, picked.watchlist, plan, strategy, cands),
            earnings,
        )
        results = simulation.run(cands, log)
        opening_market = simulation.opening_frame()
        del simulation
        saved.write(results, opening_market)
        lap("Signaux et trades simulés")
    measures = daily.measures
    del picked, daily
    gc.collect()  # the minute bars and paths of the simulation, before the assembly
    release_free_memory()
    lap("Mémoire de la simulation rendue")

    pair = ["session", "instrument_id"]
    for what, frame, key in (
        ("mesures à D-1", measures, ["d1", "instrument_id"]),
        ("marché", market, ["session"]),
        ("marché à l'ouverture", opening_market, ["session"]),
        ("résultats publiés", announced, pair),
        ("volume d'ouverture", opening, pair),
        ("plafonds", ceilings, pair),
        ("signaux et trades", results, pair),
    ):
        check_unique(what, frame, key)
    hr03 = pl.lit(None, pl.Boolean) if macro is None else pl.col("session").is_in(sorted(macro))
    columns = dataset_columns(list(entries), context_columns(strategy))
    table = (
        cands.lazy()
        .with_columns(hr03.alias("hr03"))
        .join(measures.lazy(), on=["d1", "instrument_id"], how="left")
        .join(market.lazy(), on="session", how="left")
        .join(opening_market.lazy(), on="session", how="left")
        .join(announced.lazy(), on=["session", "instrument_id"], how="left")
        .join(opening.lazy(), on=["session", "instrument_id"], how="left")
        .join(ceilings.lazy(), on=["session", "instrument_id"], how="left")
        .join(results.lazy(), on=["session", "instrument_id"], how="left")
        .with_columns(
            *[pl.col(f"{p}_signals").fill_null(0) for p in entries],
            pl.col("ctx_base_len").cast(pl.Int32).alias(BASE_LEN.name),
        )
        .select([c.name for c in columns])
        .sort("session", "instrument_id")
        .collect()
    )
    size = table.estimated_size() / 2**30
    lap(f"Table assemblée : {table.height} lignes, {table.width} colonnes, {size:.2f} Go")
    report = report_text(table, list(entries), loaded, start, end)
    manifest = {
        "kind": "dataset",
        "version": DATASET_VERSION,
        "strategy": {
            "id": strategy.meta.id,
            "family": strategy.meta.family,
            "version": strategy.meta.version,
            "content_hash": loaded.content_hash,
        },
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "periods_touched": list(use.touched),
        "pivots": list(entries),
        "feature_store": store.key,
        "data_quality_version": data_quality_version(),
        "hard_rules_version": load_hard_rules().version,
        "git_commit": git_commit(),
        "rows": table.height,
        "excluded_duplicated_rows": excluded,
        "columns": table.width,
    }
    out.mkdir(parents=True, exist_ok=True)
    table.write_parquet(out / f"{name}.parquet")
    for file, text in {
        "colonnes.md": dictionary_text(columns, name),
        "colonnes.json": json.dumps([asdict(c) for c in columns], indent=1, ensure_ascii=False),
        "rapport.md": report,
        "manifest.json": json.dumps(manifest, indent=2, ensure_ascii=False),
    }.items():
        (out / f"{name}_{file}").write_text(text + "\n", encoding="utf-8", newline="\n")
    # the application computes the days again with the strategy of the table (ADR 0104)
    copy = strategy_copy(out, name)
    copy.mkdir(exist_ok=True)
    shutil.copyfile(loaded.path, copy / loaded.path.name)
    saved.remove()
    lap("Fichiers écrits")
    return Dataset(table, out, report)


def check_unique(what: str, frame: pl.DataFrame, key: Sequence[str]) -> None:
    """One row per key in a part joined to the candidates: a duplicate would multiply the rows
    (the build of 23/12 ran out of memory on it)."""
    dup = frame.group_by(key).len().filter(pl.col("len") > 1)
    if dup.height:
        sample = ", ".join(str(r) for r in dup.head(5).iter_rows())
        raise LabError(
            f"{what} : {dup.height} clés ({', '.join(key)}) en double, "
            f"{int(dup.get_column('len').sum())} lignes ; par exemple {sample}"
        )


def _checkpoint_key(
    loaded: Loaded,
    store: FeatureStore,
    start: date,
    end: date,
    cands: pl.DataFrame,
    watchlist: pl.DataFrame,
) -> dict[str, Any]:
    """What the simulation depends on: the strategy, the features, the period, the candidates,
    the code (the commit) and the version of the dataset."""
    return {
        "version": DATASET_VERSION,
        "content_hash": loaded.content_hash,
        "feature_store": store.key,
        "period": [start.isoformat(), end.isoformat()],
        "candidates": _rows_hash(cands),
        "watchlist": _rows_hash(watchlist),
        "code": simulation_code_hash(),
        "data_quality_version": data_quality_version(),
    }


SIMULATION_CODE = ("engine", "strategy", "features", "guards", "core")


def simulation_code_hash() -> str:
    """Hash of the code the simulation runs: the engine and what it calls, and the lab but this
    module (a change in the assembly keeps a checkpoint usable)."""
    root = Path(__file__).resolve().parents[1]
    files = sorted(f for d in SIMULATION_CODE for f in (root / d).rglob("*.py"))
    files += sorted(f for f in (root / "lab").glob("*.py") if f.name != Path(__file__).name)
    digest = hashlib.sha256()
    for f in files:
        digest.update(str(f.relative_to(root)).encode())
        digest.update(f.read_bytes())
    return digest.hexdigest()[:16]


def _rows_hash(frame: pl.DataFrame) -> list[int]:
    return [frame.height, int(frame.select("session", "instrument_id").hash_rows().sum())]


class SimulationCheckpoint:
    """The result of the simulation (the longest step), kept in DATA_ROOT/tmp until the files of
    the dataset are written: a build stopped after it (out of memory while assembling, 23/12)
    starts again from it, when nothing it depends on has changed (`_checkpoint_key`)."""

    def __init__(self, data_root: Path, name: str, key: dict[str, Any]) -> None:
        folder = data_root / "tmp"
        self.key = key
        self.paths = {
            "key": folder / f"dataset_{name}_simulation.json",
            "results": folder / f"dataset_{name}_results.parquet",
            "opening": folder / f"dataset_{name}_opening.parquet",
        }

    def read(self) -> tuple[pl.DataFrame, pl.DataFrame] | None:
        if not all(p.is_file() for p in self.paths.values()):
            return None
        if json.loads(self.paths["key"].read_text("utf-8")) != self.key:
            return None
        return pl.read_parquet(self.paths["results"]), pl.read_parquet(self.paths["opening"])

    def write(self, results: pl.DataFrame, opening: pl.DataFrame) -> None:
        self.paths["key"].parent.mkdir(parents=True, exist_ok=True)
        results.write_parquet(self.paths["results"])
        opening.write_parquet(self.paths["opening"])
        self.paths["key"].write_text(json.dumps(self.key), encoding="utf-8")  # last: complete

    def remove(self) -> None:
        for p in self.paths.values():
            p.unlink(missing_ok=True)


def dataset_columns(pivots: Sequence[str], context: Sequence[Column] = ()) -> list[Column]:
    """Every column of the file, in order; `context`: the context columns of the strategy
    (`lab.criteria.context_columns`)."""
    out = [*IDENTITY, *measure_columns(), BASE_LEN, *context, *line_columns(), *EARNINGS_COLUMNS]
    out += [*MARKET_COLUMNS, *OPENING_MARKET_COLUMNS]
    out += [*SESSION, OR_RANGE, OR_VOLUME]
    for pivot in pivots:
        out += pivot_columns(pivot)
    return out


# --- report: counts only --------------------------------------------------------------------


def counts_by(table: pl.DataFrame, key: str, pivots: Sequence[str]) -> pl.DataFrame:
    """Rows and sessions, then per pivot: rows with a signal, trades simulated on the first
    signal, on the first signal that passes the filters and on the first one at the market."""
    aggs = [pl.len().alias("lignes"), pl.col("session").n_unique().alias("séances")]
    for p in pivots:
        aggs += [
            (pl.col(f"{p}_signals") > 0).sum().alias(f"{p} : signal"),
            pl.col(f"{p}_{FIRST}_exit_type").is_not_null().sum().alias(f"{p} : simulé"),
            pl.col(f"{p}_{ENTERED}_exit_type").is_not_null().sum().alias(f"{p} : entrée"),
            pl.col(f"{p}_{MARKET}_exit_type").is_not_null().sum().alias(f"{p} : marché"),
        ]
    return table.group_by(key).agg(aggs).sort(key, nulls_last=True)


def _markdown(frame: pl.DataFrame) -> list[str]:
    lines = ["| " + " | ".join(frame.columns) + " |", "|" + "---|" * frame.width]
    for row in frame.iter_rows():
        lines.append("| " + " | ".join("inconnu" if v is None else str(v) for v in row) + " |")
    return lines


def report_text(
    table: pl.DataFrame, pivots: Sequence[str], loaded: Loaded, start: date, end: date
) -> str:
    assert loaded.strategy is not None
    meta = loaded.strategy.meta
    keyed = table.with_columns(
        pl.col("session").dt.year().cast(pl.String).alias("année"),
        pl.lit("total").alias("total"),
        pl.col("sa_d1").alias("SA"),
    )
    total = counts_by(keyed, "total", pivots).rename({"total": "année"})
    per_day = table.group_by("session").len().get_column("len")
    lines = [
        "# Jeu de données des candidats : comptes",
        "",
        f"{meta.id} v{meta.version} (hash {loaded.content_hash[:12]}), {start} → {end}. "
        "Comptes seulement : aucun résultat de trade n'est lu ici.",
        "",
        f"{table.height} lignes, {table.get_column('instrument_id').n_unique()} titres, "
        f"{per_day.len()} séances ; titres par séance : médiane {per_day.median():g}, "
        f"min {per_day.min()}, max {per_day.max()}.",
        "",
        "« signal » : lignes avec au moins un signal ; « simulé » : trade simulé sur le premier "
        "signal, filtres ignorés ; « entrée » : trade simulé sur le premier signal exécuté qui "
        "passe ENT-002 et ENT-003 ; « marché » : trade simulé sur le premier signal acheté à "
        "l'Open de la minute suivante, sans limite de prix.",
        "",
        "## Par année",
        "",
        *_markdown(pl.concat([counts_by(keyed, "année", pivots), total])),
        "",
        "## Par niveau de SA connu à D-1",
        "",
        *_markdown(counts_by(keyed, "SA", pivots)),
        "",
        "## Premier signal de la séance",
        "",
        "| pivot | pivot connu | signaux | ENT-002 vrai | ENT-003 vrai | les deux | exécutés | "
        "exécutés au stop ou dessous |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for p in pivots:
        seen = table.filter(pl.col(f"{p}_signals") > 0)
        rvol, near = (
            pl.col(f"{p}_{FIRST}_ent002") == "TRUE",
            pl.col(f"{p}_{FIRST}_ent003") == "TRUE",
        )
        filled = pl.col(f"{p}_{FIRST}_outcome") == FILLED
        # filled at the stop or under it: no R_prix (EXE-001), out of the results (ADR 0032)
        through = filled & pl.col(f"{p}_{FIRST}_mfe_r").is_null()
        counts = [seen.filter(e).height for e in (rvol, near, rvol & near, filled, through)]
        cells = [p, table.get_column(p).count(), seen.height, *counts]
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    lines += [
        "",
        "## Premier signal acheté au marché",
        "",
        "« laissés par la limite » : Open de la minute suivante au-dessus de la limite EXE-003 ; "
        "ce sont les trades que « marché » ajoute à « simulé ».",
        "",
        "| pivot | signaux | exécutés à la limite | laissés par la limite | "
        "aucune barre la minute suivante | aucun ordre | exécutés au marché |",
        "|---|---|---|---|---|---|---|",
    ]
    for p in pivots:
        seen = table.filter(pl.col(f"{p}_signals") > 0)
        limit, market = pl.col(f"{p}_{FIRST}_outcome"), pl.col(f"{p}_{MARKET}_outcome")
        counts = [
            seen.filter(e).height
            for e in (
                limit == FILLED,
                (limit != FILLED) & (market == FILLED),
                market == NOT_FILLED,
                market == NO_ORDER,
                market == FILLED,
            )
        ]
        lines.append("| " + " | ".join(str(c) for c in [p, seen.height, *counts]) + " |")
    lines += ["", "## Annonces de résultats : type de la date", ""]
    lines += ["| type | dernière annonce | prochaine annonce |", "|---|---|---|"]
    last, coming = (
        dict(table.group_by(c).len().iter_rows()) for c in ("earn_last_type", "earn_next_type")
    )
    for kind in sorted({*last, *coming}, key=lambda k: (k is None, k or "")):
        cells = [kind or "aucune date connue", last.get(kind, 0), coming.get(kind, 0)]
        lines.append("| " + " | ".join(str(c) for c in cells) + " |")
    columns = dataset_columns(pivots, context_columns(loaded.strategy))
    lines += ["", "## Colonnes par moment de connaissance", ""]
    lines += [f"- {fr} : {sum(c.known_at == k for c in columns)}" for k, fr in KNOWN_FR.items()]
    lines += ["", "## Mesures inconnues", ""]
    measured = [
        *measure_columns(),
        *line_columns(),
        *EARNINGS_COLUMNS,
        *MARKET_COLUMNS,
        OR_RANGE,
        OR_VOLUME,
    ]
    missing = sorted(
        ((table.get_column(c.name).null_count(), c.name) for c in measured),
        key=lambda x: (-x[0], x[1]),
    )
    lines += [
        f"- `{column}` : {n} lignes ({100 * n / table.height:.1f} %)" for n, column in missing if n
    ] or ["Aucune."]
    return "\n".join(lines)
