"""`noam funnel`: pass A of a strategy on DATA_ROOT, its outputs and its statistics.

Outputs (`DATA_ROOT/runs/funnel/<strategy id>/<from>_<to>_<hash12>/`, regenerable):

- `funnel_log.parquet`: one row per candidate (watchlist) and session, see `engine.funnel`;
- `sessions.parquet`: one row per session, counts per stage and regime;
- `stats.md`: statistics per year and per stage;
- `manifest.json`: strategy (id, version, content hash), feature store key, data quality
  version, git commit, period and the research periods it touches (D62).

The feature store of a strategy is keyed by its programs: the first run computes it (a few
minutes on 2016-2026), the next ones reuse it.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.core.paths import stored_path
from noam.data.base.quality import data_quality_version
from noam.engine.funnel import TRADABLE, FunnelPlan, FunnelResult, RankStep, run_funnel
from noam.features.cascade import yearly
from noam.features.report import inputs
from noam.features.store import FeatureStore
from noam.research.periods import PeriodUse
from noam.settings import REPO_ROOT
from noam.strategy.validate import Loaded

Log = Callable[[str], None]


def strategy_folder(reference: str) -> Path:
    """A strategy folder, or the id of one under `strategies/`."""
    path = Path(reference)
    if path.is_dir():
        return path
    return REPO_ROOT / "strategies" / reference


def strategy_store(data_root: Path, plan: FunnelPlan) -> FeatureStore:
    return FeatureStore(data_root / "features", inputs(data_root), plan.programs)


def run_dir(data_root: Path, loaded: Loaded, start: date, end: date) -> Path:
    assert loaded.strategy is not None
    name = f"{start.isoformat()}_{end.isoformat()}_{loaded.content_hash[:12]}"
    return data_root / "runs" / "funnel" / loaded.strategy.meta.id / name


@dataclass(frozen=True)
class PassA:
    result: FunnelResult
    out: Path
    store_key: str


def run_pass_a(
    data_root: Path,
    loaded: Loaded,
    plan: FunnelPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    log: Log = print,
) -> PassA:
    store = strategy_store(data_root, plan)
    store.build(calendar, log=log)
    columns = ["session", "instrument_id", "ticker", "in_universe", *plan.programs]
    # the whole history up to `end`: the candidate registry warms up from the first session
    results = store.results(columns).filter(pl.col("session") <= end).collect()
    result = run_funnel(results, store.references(), calendar, plan, start=start, end=end)
    out = run_dir(data_root, loaded, start, end)
    out.mkdir(parents=True, exist_ok=True)
    result.log.write_parquet(out / "funnel_log.parquet")
    result.sessions.write_parquet(out / "sessions.parquet")
    text = stats_report(result, plan)
    (out / "stats.md").write_text(text + "\n", encoding="utf-8", newline="\n")
    manifest = {
        "kind": "funnel",
        "strategy": {
            "id": loaded.strategy.meta.id if loaded.strategy else None,
            "version": loaded.strategy.meta.version if loaded.strategy else None,
            "content_hash": loaded.content_hash,
            "path": strategy_path(loaded.path),
        },
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "periods_touched": list(use.touched),
        "validation_unlocked": use.unlocks_validation,
        "feature_store": store.key,
        "data_quality_version": data_quality_version(),
        "git_commit": git_commit(),
        "rows": {"funnel_log": result.log.height, "sessions": result.sessions.height},
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return PassA(result, out, store.key)


def strategy_path(path: Path) -> str:
    """The strategy file as kept in a manifest: relative to the repository when inside it."""
    return stored_path(REPO_ROOT, path.resolve())  # `--strategy ../x` is relative to the cwd


def git_commit() -> str | None:
    """HEAD of the repository, with `-dirty` when tracked files are modified."""
    try:
        head = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{head}-dirty" if dirty else head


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


def stage_columns(plan: FunnelPlan) -> list[str]:
    return [plan.union_id, *[s.id for s in plan.steps], "actionable"]


def stats_report(result: FunnelResult, plan: FunnelPlan) -> str:
    per = result.sessions
    log = result.log
    lines = [
        "# Passe A : titres restants par séance à chaque étage",
        "",
        "min / médiane / p95 / max par année. "
        f"`{plan.union_id}` : watchlist (au moins une branche, après rétention) ; "
        f"`{TRADABLE}` : seuils de l'univers pour un achat ; `actionable` : après le régime.",
        "",
    ]
    for column in ["universe", *stage_columns(plan)]:
        lines += [f"## {column}", _table(yearly(per, [column]).drop("count")), ""]
    last = plan.steps[-1].id if plan.steps else plan.union_id
    zero = per.filter(pl.col("actionable") == 0).height
    blocked = per.filter(pl.col("regime_blocked")).height
    lines += [
        "# Régime",
        "",
        f"Séances bloquées (donnée de régime inconnue) : {blocked} sur {per.height}.",
        f"Séances sans aucun ACTIONNABLE : {zero} sur {per.height} "
        f"(avant le régime : {per.filter(pl.col(last) == 0).height}).",
    ]
    if "regime_unfavourable" in per.columns:
        dist = (
            per.group_by("regime_unfavourable")
            .len()
            .sort("regime_unfavourable", nulls_last=True)
            .rename({"len": "séances"})
        )
        lines += ["", "Conditions défavorables à D-1 (séances) :", "", _table(dist)]
    lines += ["", *_failed_section(log, per)]
    if any(isinstance(s, RankStep) for s in plan.steps):
        cut = log.filter(
            pl.col("stopped_at").is_in([s.id for s in plan.steps if isinstance(s, RankStep)])
        )
        lines += ["", f"Lignes coupées par la troncature des étages rank : {cut.height}."]
    return "\n".join(lines)


def _failed_section(log: pl.DataFrame, per: pl.DataFrame) -> list[str]:
    """Rows rejected by exactly one criterion (ghost candidates of P1-09, D65) and the
    criteria that eliminate most."""
    one = (
        log.filter(pl.col("n_failed") == 1)
        .group_by("session")
        .len()
        .join(per.select("session"), on="session", how="right")
        .with_columns(pl.col("len").fill_null(0))
    )
    stats = one.select(
        pl.col("len").median().alias("médiane"),
        pl.col("len").quantile(0.95, interpolation="linear").alias("p95"),
        pl.col("len").max().alias("max"),
    ).row(0, named=True)
    single = (
        log.filter(pl.col("n_failed") == 1)
        .select(pl.concat_list("failed", "unknown").list.first().alias("critère"))
        .group_by("critère")
        .len()
        .sort("len", descending=True)
        .rename({"len": "lignes"})
    )
    totals = (
        log.select(pl.col("failed").explode().alias("critère"))
        .drop_nulls()
        .group_by("critère")
        .len()
        .rename({"len": "faux"})
        .join(
            log.select(pl.col("unknown").explode().alias("critère"))
            .drop_nulls()
            .group_by("critère")
            .len()
            .rename({"len": "inconnu"}),
            on="critère",
            how="full",
            coalesce=True,
        )
        .fill_null(0)
        .sort("faux", descending=True)
    )
    return [
        "# Critères ratés (D65)",
        "",
        "Titres écartés par un seul critère, par séance : "
        f"médiane {stats['médiane']}, p95 {stats['p95']}, max {stats['max']}.",
        "",
        "## Critère unique des titres écartés par un seul critère",
        "",
        _table(single),
        "",
        "## Tous les critères (lignes de la watchlist, FAUX et INCONNU)",
        "",
        _table(totals),
    ]
