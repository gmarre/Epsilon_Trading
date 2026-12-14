"""Text reports of the validation commands (`noam features stats`, `explain`, `parity`)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.fundamentals.shares import shares_path
from noam.data.market.build import market_dir
from noam.data.reference.build import daily_adj_partition, universe_partition
from noam.features import scans
from noam.features.cascade import STAGES, Cascade, cascade, top_eliminations, yearly
from noam.features.explain import (
    Explainer,
    normalise,
    parity,
    render,
    render_parity,
    scan_rules,
)
from noam.features.store import FeatureStore, Inputs

SCAN_COUNTS = (*[r.id for r in scans.WEEKLY], "SCN-002", "SCN-003", "SCN-004")
WATCHLIST_MAX = 300  # D60: at most ~300 stocks kept by a scan (after retention)


def inputs(data_root: Path) -> Inputs:
    folder = data_root / "base" / "daily_adj"
    years = sorted(
        int(p.name.removeprefix("year="))
        for p in folder.glob("year=*")
        if (p / "part.parquet").is_file()
    )
    if not years:
        raise FileNotFoundError(f"aucune partition daily_adj dans {folder}")
    return Inputs(
        daily={y: daily_adj_partition(data_root, y) for y in years},
        universe={
            y: universe_partition(data_root, y)
            for y in years
            if universe_partition(data_root, y).is_file()
        },
        proxies=market_dir(data_root) / "proxies.parquet",
        vix=market_dir(data_root) / "vix.parquet",
        shares=shares_path(data_root),
    )


def store(data_root: Path) -> FeatureStore:
    return FeatureStore(data_root / "features", inputs(data_root), scans.programs())


def cascade_dir(feature_store: FeatureStore) -> Path:
    return feature_store.dir / "cascade"


def run_cascade(
    feature_store: FeatureStore, calendar: TradingCalendar, start: date, end: date
) -> Cascade:
    columns = ["session", "instrument_id", "in_universe", *feature_store.programs]
    results = feature_store.results(columns).filter(pl.col("session") <= end).collect()
    result = cascade(results, calendar, start=start)
    out = cascade_dir(feature_store)
    out.mkdir(parents=True, exist_ok=True)
    result.per_session.write_parquet(out / "per_session.parquet")
    result.eliminations.write_parquet(out / "eliminations.parquet")
    result.actionable.write_parquet(out / "actionable.parquet")
    result.candidates.write_parquet(out / "candidates.parquet")
    return result


def _table(df: pl.DataFrame) -> str:
    with pl.Config(
        tbl_rows=-1,
        tbl_cols=-1,
        tbl_width_chars=200,
        tbl_hide_dataframe_shape=True,
        tbl_hide_column_data_types=True,
        float_precision=1,
    ):
        return str(df)


def stats_report(result: Cascade) -> str:
    per = result.per_session
    lines = ["# Titres retenus par séance (min / médiane / p95 / max par année)", ""]
    for column in SCAN_COUNTS:
        stats = yearly(per, [column]).drop("count")
        weekly = column.startswith("SC-W") or column == "SCN-002"
        when = " (fins de semaine)" if weekly else ""
        lines += [f"## {column}{when}", _table(stats), ""]
    lines += ["# Cascade de l'entonnoir", ""]
    for stage in STAGES:
        lines += [f"## {stage}", _table(yearly(per, [stage]).drop("count")), ""]
    top = top_eliminations(result.eliminations)
    best = top.group_by("year", "stage", maintain_order=True).head(1)
    lines += [
        "# Critère le plus éliminatoire par étage (somme sur les séances de l'année)",
        "",
        "false : FAUX parmi les titres encore présents avant l'étage ; unknown : INCONNU "
        "(TEC-007 l'est partout où CON-001 ne trouve pas de base).",
        "",
        _table(best.sort("year", "stage")),
        "",
        "## Tous les critères, toutes années",
        "",
        _table(
            top.group_by("stage", "rule")
            .agg(pl.col("false").sum(), pl.col("unknown").sum())
            .sort(["stage", "false"], descending=[False, True])
        ),
        "",
    ]
    lines += _alerts(per)
    return "\n".join(lines)


def _alerts(per: pl.DataFrame) -> list[str]:
    """Size checks (D60): the watchlist (at least one scan, after retention) should hold at
    most ~WATCHLIST_MAX stocks; ACTIONNABLE is only described."""
    out = ["# Contrôles de taille", ""]
    watch = per.select(
        pl.col("scans").cast(pl.Float64).median().alias("median"),
        pl.col("scans").cast(pl.Float64).quantile(0.95).alias("p95"),
        pl.col("scans").max().alias("max"),
    ).row(0, named=True)
    over = per.filter(pl.col("scans") > WATCHLIST_MAX)
    out.append(
        f"Watchlist (au moins un scan, après rétention) : médiane {watch['median']}, "
        f"p95 {watch['p95']}, max {watch['max']} ; au-dessus de {WATCHLIST_MAX} sur "
        f"{over.height} séances sur {per.height}."
    )
    if over.height:
        out.append(
            f"ALERTE : {over.height} séances avec plus de {WATCHLIST_MAX} titres dans la "
            "watchlist (D60)."
        )
    actionable = per.select(pl.col("actionnable").cast(pl.Float64).median()).item()
    empty = per.filter(pl.col("actionnable") == 0)
    out.append(
        f"ACTIONNABLE : médiane {actionable} ; séances sans aucun ACTIONNABLE : "
        f"{empty.height} sur {per.height}."
    )
    return out


# --- explain --------------------------------------------------------------------------------


def find_instrument(feature_store: FeatureStore, ticker: str, day: date) -> str:
    rows = (
        feature_store.results(["session", "instrument_id", "ticker"])
        .filter((pl.col("ticker") == ticker.upper()) & (pl.col("session") == day))
        .collect()
    )
    if rows.height == 0:
        raise LookupError(
            f"aucune ligne pour {ticker.upper()} le {day} (titre absent de l'univers étendu, "
            "jour sans cotation ou date hors séance)"
        )
    return str(rows.get_column("instrument_id")[0])


def explain_report(
    feature_store: FeatureStore, ticker: str, day: date, calendar: TradingCalendar
) -> str:
    instrument = find_instrument(feature_store, ticker, day)
    previous = calendar.previous_session(day)
    explainer = Explainer(scans.all_rules())
    frame = feature_store.frame([instrument]).filter(pl.col("session") <= day)
    evaluated = explainer.evaluate(frame, feature_store.references())
    today = evaluated.filter(pl.col("session") == day).row(0, named=True)
    scale = (
        evaluated.select(pl.col("session"), pl.col("close"), pl.col("adj_factor"))
        .filter(pl.col("session") == day)
        .row(0, named=True)
    )
    lines = [
        f"{ticker.upper()} — {instrument} — séance du {day}",
        f"Univers MAR-001 : {'oui' if today['in_universe'] else 'non'}",
        f"Clôture à l'échelle du jour : {scale['close'] / scale['adj_factor']:.2f} "
        f"(facteur F = {scale['adj_factor']:g}, ADR 0009)",
        "",
        f"## Scans à la clôture du {day}"
        + (
            ""
            if calendar.is_week_end(day)
            else " (Weekly : pas une fin de semaine, affichés pour info)"
        ),
    ]
    for rule in (scans.BASE, *scans.WEEKLY, scans.POWER, scans.KEEP):
        lines += render(explainer.explain(evaluated, rule, day))
    lines += ["", f"## Scan Gap à l'ouverture du {day} (ligne du {previous})"]
    lines += render(explainer.explain(evaluated, scans.GAP, previous))
    lines += ["", f"## Filtres obligatoires pour ACTIONNABLE le {day} (ligne du {previous})"]
    for stage, rules in scans.FILTER_STAGES:
        lines.append(f"### {stage}")
        for rule in rules:
            lines += render(explainer.explain(evaluated, rule, previous))
    lines += ["", "## Statut", *_status(feature_store, instrument, day)]
    return "\n".join(lines)


def _status(feature_store: FeatureStore, instrument: str, day: date) -> list[str]:
    folder = cascade_dir(feature_store)
    if not (folder / "candidates.parquet").is_file():
        return ["(registre non calculé : lancer `noam features stats` d'abord)"]
    candidates = pl.read_parquet(folder / "candidates.parquet").filter(
        (pl.col("session") == day) & (pl.col("instrument_id") == instrument)
    )
    actionable = pl.read_parquet(folder / "actionable.parquet").filter(
        (pl.col("session") == day) & (pl.col("instrument_id") == instrument)
    )
    if actionable.height:
        return [f"ACTIONNABLE le {day}, rang {actionable['rank'][0]} ({actionable['labels'][0]})"]
    if candidates.height:
        return [f"CANDIDAT le {day} ({candidates['labels'][0]}), non ACTIONNABLE"]
    return [f"REJETÉ le {day} (pas candidat après rétention)"]


# --- parity ---------------------------------------------------------------------------------


def parity_report(
    feature_store: FeatureStore,
    scan: str,
    day: date,
    symbols: list[str],
    calendar: TradingCalendar,
) -> str:
    rules = scan_rules(scan)
    row_day = calendar.previous_session(day) if scan == scans.GAP.id else day
    columns = ["session", "instrument_id", "ticker", "in_universe", *[r.id for r in rules]]
    day_rows = feature_store.results(columns).filter(pl.col("session") == row_day).collect()
    if day_rows.height == 0:
        raise LookupError(f"aucune donnée pour la séance du {row_day}")
    explainer = Explainer(rules)
    # Our selection from the stored results, then the instruments to explain.
    keys = {normalise(t): i for t, i in day_rows.select("ticker", "instrument_id").iter_rows()}
    wanted = {keys.get(normalise(s), "") for s in symbols} - {""}
    stored = day_rows.filter(pl.col("in_universe"))
    if scan == "SCN-002":
        picked = stored.filter(
            pl.col(scans.BASE.id).fill_null(False)
            & pl.any_horizontal([pl.col(r.id).fill_null(False) for r in scans.WEEKLY])
        )
    else:
        picked = stored.filter(pl.all_horizontal([pl.col(r.id).fill_null(False) for r in rules]))
    wanted |= set(picked.get_column("instrument_id").to_list())
    if not wanted:
        frame = feature_store.frame(day_rows.get_column("instrument_id").head(1).to_list())
    else:
        frame = feature_store.frame(sorted(wanted))
    frame = frame.filter(pl.col("session") <= row_day)
    evaluated = explainer.evaluate(frame, feature_store.references())
    report = parity(evaluated, explainer, scan, row_day, symbols)
    header = (
        "" if row_day == day else f"(SCN-003 : gap à l'ouverture du {day}, ligne du {row_day})\n"
    )
    return header + render_parity(report)
