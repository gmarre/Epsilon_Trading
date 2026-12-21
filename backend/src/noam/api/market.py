"""Read-only views of the outputs of pass A: the Market screen (funnel of a session) and the
sensitivity of the criteria of a strategy (ADR 0020).

Nothing here decides anything: the counts, the eliminations and the ranks are read from
`runs/funnel/<strategy>/<period>/` (`sessions.parquet`, `funnel_log.parquet`). The values of
the criteria of the ACTIONNABLE stocks are recomputed with the Explainer (EXE-007) on the
feature store named by the manifest of that output, when it is still on DATA_ROOT and the
strategy file still compiles to it; otherwise only the verdicts of the log are shown.
"""

from __future__ import annotations

import json
import logging
from collections import OrderedDict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from threading import Lock
from typing import Any, cast

import polars as pl

from noam.api.strategy_files import StrategyNotFound, read_strategy, strategy_ids
from noam.core.calendar import TradingCalendar, xnys
from noam.data.events.earnings import earnings_path
from noam.data.events.macro import MacroCalendarError, macro_calendar_path, read_macro_calendar
from noam.engine.funnel import TRADABLE, FunnelError, FunnelPlan, RankStep, compile_plan
from noam.engine.pass_a import stage_columns, strategy_store
from noam.features import scans
from noam.features.evaluate import evaluate
from noam.features.explain import Explainer, RuleResult
from noam.features.expr.compiler import Program, compile_expression
from noam.features.store import bucket_of
from noam.strategy.blocks.regime import sa_params
from noam.strategy.schema import (
    FilterStage,
    RankStage,
    RegimeSituationalAwareness,
    Strategy,
    UnionStage,
)
from noam.strategy.validate import load_strategy

log = logging.getLogger(__name__)

FUNNEL_RUNS = Path("runs") / "funnel"
SESSIONS_FILE = "sessions.parquet"
LOG_FILE = "funnel_log.parquet"
RETAINED = "retained"  # label of a candidate kept by the retention of the union (SCN-006)
SAMPLE = 12  # eliminated stocks shown per stage
SA_INDICES = ("SPY", "QQQ", "IWM")
# context columns of the ACTIONNABLE list: indicators of the language, not rules
DISPLAY = {"ext50": "EXT50", "adr20": "ADR20", "rs25": "RS25"}
HISTORY_DAYS = 420  # calendar days of history read to evaluate the daily indicators


class MarketNotFound(LookupError):
    """No pass A output for the strategy, or no such session in it."""


# --- outputs of pass A --------------------------------------------------------------------


@dataclass(frozen=True)
class FunnelOutput:
    folder: Path
    strategy_id: str
    content_hash: str
    start: date
    end: date
    feature_store: str | None
    mtime: float

    @property
    def sessions_path(self) -> Path:
        return self.folder / SESSIONS_FILE

    @property
    def log_path(self) -> Path:
        return self.folder / LOG_FILE


def funnel_outputs(data_root: Path, strategy_id: str) -> list[FunnelOutput]:
    """Complete pass A outputs of a strategy (with sessions, log and manifest)."""
    root = data_root / FUNNEL_RUNS / strategy_id
    out: list[FunnelOutput] = []
    if not root.is_dir():
        return out
    for folder in root.iterdir():
        manifest = folder / "manifest.json"
        if not (manifest.is_file() and (folder / SESSIONS_FILE).is_file()):
            continue
        if not (folder / LOG_FILE).is_file():
            continue
        try:
            data = cast(dict[str, Any], json.loads(manifest.read_text(encoding="utf-8")))
            period = cast(dict[str, str], data["period"])
            strategy = cast(dict[str, str], data["strategy"])
            out.append(
                FunnelOutput(
                    folder=folder,
                    strategy_id=strategy_id,
                    content_hash=str(strategy.get("content_hash", "")),
                    start=date.fromisoformat(period["from"]),
                    end=date.fromisoformat(period["to"]),
                    feature_store=cast(str | None, data.get("feature_store")),
                    mtime=manifest.stat().st_mtime,
                )
            )
        except (KeyError, ValueError, TypeError, json.JSONDecodeError):
            log.warning("manifeste illisible : %s", manifest)
    return out


def best_output(outputs: Sequence[FunnelOutput], content_hash: str | None) -> FunnelOutput | None:
    """The output of the current version of the strategy if any, else the longest recent one."""
    if not outputs:
        return None

    def key(o: FunnelOutput) -> tuple[bool, date, int, float]:
        return (o.content_hash == content_hash, o.end, -o.start.toordinal(), o.mtime)

    return max(outputs, key=key)


# --- strategy of a view -------------------------------------------------------------------


@dataclass(frozen=True)
class Criterion:
    id: str
    label: str
    when: str
    stage: str


@dataclass(frozen=True)
class StrategyView:
    id: str
    name: str
    version: str
    content_hash: str
    strategy: Strategy
    plan: FunnelPlan
    criteria: Mapping[str, Criterion]

    @property
    def ref(self) -> dict[str, str]:
        return {"id": self.id, "name": self.name, "version": self.version}


def _criteria(strategy: Strategy) -> dict[str, Criterion]:
    out: dict[str, Criterion] = {}
    for stage in strategy.funnel.stages:
        if isinstance(stage, FilterStage):
            for cid, c in stage.criteria():
                out[cid] = Criterion(cid, c.label or cid, c.when, stage.id)
    universe = strategy.universe
    price_min = getattr(universe, "price_min", 0)
    dvol = getattr(universe, "dollar_volume_min", 0)
    if price_min or dvol:
        parts = []
        if price_min:
            parts.append(f"C >= {_num(price_min)}")
        if dvol:
            parts.append(f"DVOL{getattr(universe, 'liquidity_window', 20)} >= {_num(dvol)}")
        out[TRADABLE] = Criterion(
            TRADABLE, "Seuils d'achat (MAR-002)", " AND ".join(parts), TRADABLE
        )
    return out


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def strategy_view(strategies_root: Path, strategy_id: str) -> StrategyView:
    try:
        f = read_strategy(strategies_root, strategy_id)
    except StrategyNotFound as exc:
        raise MarketNotFound(f"stratégie {strategy_id} introuvable") from exc
    loaded = load_strategy(f.path.parent)
    if loaded.strategy is None:
        raise MarketNotFound(
            f"stratégie {strategy_id} invalide : corrigez-la dans l'écran Stratégie"
        )
    try:
        plan = compile_plan(loaded.strategy)
    except FunnelError as exc:
        raise MarketNotFound(f"stratégie {strategy_id} : {exc}") from exc
    meta = loaded.strategy.meta
    return StrategyView(
        id=strategy_id,
        name=meta.name,
        version=meta.version,
        content_hash=f.content_hash,
        strategy=loaded.strategy,
        plan=plan,
        criteria=_criteria(loaded.strategy),
    )


def default_strategy(data_root: Path, strategies_root: Path) -> str:
    """The first strategy of `strategies/` (drafts excluded) with a pass A output."""
    for sid in strategy_ids(strategies_root):
        if funnel_outputs(data_root, sid):
            return sid
    raise MarketNotFound(
        "aucune sortie de la passe A sur DATA_ROOT : lancez un run (passe A au moins)"
    )


# --- views --------------------------------------------------------------------------------


class MarketViews:
    """Market, sensitivity: read-only, with a small cache of session details."""

    def __init__(
        self,
        data_root: Path,
        strategies_root: Path,
        calendar: TradingCalendar | None = None,
        cache_size: int = 32,
    ) -> None:
        self.data_root = data_root
        self.strategies_root = strategies_root
        self._calendar = calendar
        self._cache: OrderedDict[tuple[str, str, date], dict[str, Any]] = OrderedDict()
        self._cache_size = cache_size
        self._lock = Lock()

    @property
    def calendar(self) -> TradingCalendar:
        if self._calendar is None:
            self._calendar = xnys()
        return self._calendar

    def resolve(self, strategy_id: str | None) -> tuple[StrategyView, FunnelOutput]:
        sid = strategy_id or default_strategy(self.data_root, self.strategies_root)
        view = strategy_view(self.strategies_root, sid)
        output = best_output(funnel_outputs(self.data_root, sid), view.content_hash)
        if output is None:
            raise MarketNotFound(
                f"aucune sortie de la passe A pour {sid} : lancez un run (passe A au moins)"
            )
        return view, output

    # --- GET /market/sessions --------------------------------------------------------------

    def sessions(self, strategy_id: str | None) -> dict[str, Any]:
        view, output = self.resolve(strategy_id)
        days = pl.read_parquet(output.sessions_path, columns=["session"]).get_column("session")
        return {
            "strategy": view.ref,
            "strategy_current": output.content_hash == view.content_hash,
            "from": output.start,
            "to": output.end,
            "items": sorted(cast(list[date], days.to_list())),
        }

    # --- GET /market/sessions/{date} -------------------------------------------------------

    def session(self, day: date, strategy_id: str | None) -> dict[str, Any]:
        view, output = self.resolve(strategy_id)
        key = (str(output.folder), view.content_hash, day)
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
        detail = self._session(view, output, day)
        with self._lock:
            self._cache[key] = detail
            while len(self._cache) > self._cache_size:
                self._cache.popitem(last=False)
        return detail

    def _session(self, view: StrategyView, output: FunnelOutput, day: date) -> dict[str, Any]:
        row = pl.read_parquet(output.sessions_path).filter(pl.col("session") == day)
        if row.height == 0:
            raise MarketNotFound(
                f"séance {day} absente de la sortie de la passe A ({output.start} → {output.end})"
            )
        counts = row.row(0, named=True)
        rows = pl.scan_parquet(output.log_path).filter(pl.col("session") == day).collect()
        return {
            "date": day,
            "strategy": view.ref,
            "strategy_current": output.content_hash == view.content_hash,
            "period": {"from": output.start, "to": output.end},
            "regime": self._regime(view, counts, day),
            "steps": _steps(view, counts, rows),
            "scan_contributions": _contributions(view, rows),
            "actionable": self._actionable(view, output, rows, day),
        }

    def _regime(self, view: StrategyView, counts: Mapping[str, Any], day: date) -> dict[str, Any]:
        regime = view.strategy.regime
        sa = isinstance(regime, RegimeSituationalAwareness)
        params = sa_params(regime.params) if isinstance(regime, RegimeSituationalAwareness) else {}
        proxies = counts.get("sa_proxies_up")
        return {
            "kind": view.plan.regime.kind,
            "outcome": counts.get("regime_outcome"),
            "size_multiplier": counts.get("size_multiplier"),
            "unfavorable": counts.get("regime_unfavourable"),
            "conditions": len(view.plan.regime.conditions),
            "unknown": bool(counts.get("regime_unknown")),
            "blocked": bool(counts.get("regime_blocked")),
            "vix": counts.get("sa_vix_close"),
            "vix_max": params.get("vix_max"),
            "indices_above": None if proxies is None else round(float(proxies)),
            "indices": list(SA_INDICES) if sa else [],
            "extension_atr": counts.get("sa_spy_extension"),
            "extension_max": params.get("extension_max"),
            "next_macro": self._next_macro(day),
        }

    def _next_macro(self, day: date) -> dict[str, Any] | None:
        path = macro_calendar_path(self.data_root)
        if not path.is_file():
            return None
        try:
            frame = read_macro_calendar(path, self.calendar)
        except MacroCalendarError:
            log.warning("calendrier macro illisible : %s", path)
            return None
        ahead = frame.filter(pl.col("eve_session") >= day).sort("date").head(1)
        if ahead.height == 0:
            return None
        event = ahead.row(0, named=True)
        return {
            "event": str(event["type"]),
            "date": event["date"],
            "blocked_session": event["eve_session"],
            "rule": "HR-03",
        }

    def _actionable(
        self, view: StrategyView, output: FunnelOutput, rows: pl.DataFrame, day: date
    ) -> list[dict[str, Any]]:
        chosen = rows.filter(pl.col("actionable")).sort("rank", nulls_last=True)
        if chosen.height == 0:
            return []
        ids = cast(list[str], chosen.get_column("instrument_id").to_list())
        explained = self._explain(view, output, ids, day)
        earnings = _next_earnings(self.data_root, ids, day)
        out: list[dict[str, Any]] = []
        for r in chosen.iter_rows(named=True):
            iid = str(r["instrument_id"])
            values, results = explained.get(iid, ({}, {}))
            adr = r.get("D1.ADR20")
            out.append(
                {
                    "rank": r["rank"],
                    "symbol": r["ticker"],
                    "instrument_id": iid,
                    "scans": _scan_labels(cast(list[str], r["labels"] or [])),
                    "ext50": values.get("ext50"),
                    "adr20": adr if adr is not None else values.get("adr20"),
                    "rs25": values.get("rs25"),
                    "pivot": r.get("level_pivot"),
                    "base_sessions": _int(r.get("ctx_base_sessions")),
                    "base_depth_adr": r.get("ctx_base_depth_adr"),
                    "bonus": r.get("bonus"),
                    "earnings": earnings.get(iid),
                    "checks": [
                        _check(c, "TRUE", results.get(c.id)) for c in view.criteria.values()
                    ],
                }
            )
        return out

    def _explain(
        self, view: StrategyView, output: FunnelOutput, ids: Sequence[str], day: date
    ) -> dict[str, tuple[dict[str, float | None], dict[str, RuleResult]]]:
        """Values of the criteria on the row of D-1 of each stock (EXE-007), when the
        feature store of the output is available; {} otherwise."""
        store = strategy_store(self.data_root, view.plan)
        # the prepared rows of the store that produced the output; the current strategy's
        # store otherwise (same inputs: only the stored percentiles may differ)
        folder = store.dir
        if output.feature_store is not None:
            named = store.dir.parent / output.feature_store
            if (named / "DONE.json").is_file():
                folder = named
        if not (folder / "DONE.json").is_file():
            return {}

        def path_of(kind: str, bucket: int) -> Path:
            return folder / kind / f"bucket={bucket:02d}.parquet"

        row_day = self.calendar.previous_session(day)
        rules = [scans.Rule(c.id, c.when, "daily", c.label) for c in view.criteria.values()]
        try:
            explainer = Explainer(rules)
            programs: dict[str, Program] = dict(explainer.programs)
            for name, text in DISPLAY.items():
                programs[f"display|{name}"] = compile_expression(text, "daily")
            frame = _store_frame(path_of, ids, row_day)
            evaluated = evaluate(frame, programs, store.references())
        except Exception:  # an explanation must never break the screen
            log.exception("explication des critères impossible pour %s", day)
            return {}
        out: dict[str, tuple[dict[str, float | None], dict[str, RuleResult]]] = {}
        for iid in ids:
            one = evaluated.filter(pl.col("instrument_id") == iid)
            today = one.filter(pl.col("session") == row_day)
            values: dict[str, float | None] = {}
            if today.height == 1:
                r = today.row(0, named=True)
                for name in DISPLAY:
                    v = r.get(f"display|{name}")
                    values[name] = None if v is None else round(float(v), 4)
            results = {rule.id: explainer.explain(one, rule, row_day) for rule in rules}
            out[iid] = (values, results)
        return out

    # --- GET /strategies/{id}/sensitivity --------------------------------------------------

    def sensitivity(self, strategy_id: str) -> dict[str, Any]:
        view, output = self.resolve(strategy_id)
        return sensitivity(view, output)


def _store_frame(
    path_of: Callable[[str, int], Path], ids: Sequence[str], row_day: date
) -> pl.DataFrame:
    """Prepared rows of some instruments up to `row_day`, read lazily from the store
    buckets (filters pushed down to the Parquet reader)."""
    first = row_day - timedelta(days=HISTORY_DAYS)
    by_bucket: dict[int, list[str]] = {}
    for iid in ids:
        by_bucket.setdefault(bucket_of(iid), []).append(iid)
    parts: list[pl.DataFrame] = []
    window = pl.col("session").is_between(first, row_day)
    for bucket, wanted in sorted(by_bucket.items()):
        chosen = pl.col("instrument_id").is_in(wanted) & window
        rows = pl.scan_parquet(path_of("buckets", bucket)).filter(chosen).collect()
        pct = pl.scan_parquet(path_of("pct", bucket)).filter(chosen).collect()
        parts.append(rows.join(pct, on=["session", "instrument_id"], how="left"))
    if not parts:
        raise LookupError("aucun instrument demandé")
    return pl.concat(parts, how="diagonal_relaxed").sort("instrument_id", "session")


def _check(c: Criterion, verdict: str, result: RuleResult | None) -> dict[str, Any]:
    out: dict[str, Any] = {"id": c.id, "label": c.label, "when": c.when, "verdict": verdict}
    if result is None:
        return out
    out["verdict"] = {"VRAI": "TRUE", "FAUX": "FALSE"}.get(result.status, "UNKNOWN")
    pieces = [
        {
            "text": p.text,
            "verdict": {"VRAI": "TRUE", "FAUX": "FALSE"}.get(p.status, "UNKNOWN"),
            "values": dict(p.values),
        }
        for p in result.pieces
    ]
    out["pieces"] = pieces
    if len(result.pieces) == 1 and result.pieces[0].values:
        value = result.pieces[0].values[0][1]
        out["value"] = None if value is None else round(value, 4)
    return out


def _scan_labels(labels: Sequence[str]) -> list[str]:
    return ["maintenu" if label == RETAINED else label for label in labels]


_LABELS = {"universe": "Univers", TRADABLE: "Négociable", "actionable": "ACTIONNABLE"}


def _stage_label(view: StrategyView, key: str) -> str:
    if key in _LABELS:
        return _LABELS[key]
    if key == view.plan.union_id:
        return "Au moins un scan"
    return key.replace("_", " ").capitalize()


def _steps(
    view: StrategyView, counts: Mapping[str, Any], rows: pl.DataFrame
) -> list[dict[str, Any]]:
    stages = {s.id: s for s in view.strategy.funnel.stages}
    rank_steps = {s.id: s for s in view.plan.steps if isinstance(s, RankStep)}
    out: list[dict[str, Any]] = []
    for key in ["universe", *stage_columns(view.plan)]:
        if key not in counts:
            continue
        stopped = rows.filter(pl.col("stopped_at") == key)
        note = ""
        eliminated: list[dict[str, Any]] = []
        stage = stages.get(key)
        if key == "universe":
            note = "univers de référence de la séance (point-in-time, radiés inclus)"
        elif isinstance(stage, UnionStage):
            kept = rows.filter(pl.col("labels").list.contains(RETAINED)).height
            note = f"dont {kept} maintenus par rétention" if stage.retention else ""
        elif key == "actionable":
            if counts.get("regime_blocked"):
                note = "régime inconnu : entrées bloquées"
            else:
                note = "après le régime"
        elif isinstance(stage, RankStage) or key in rank_steps:
            step = rank_steps.get(key)
            by = ", ".join(stage.by) if isinstance(stage, RankStage) else ""
            note = f"classés par {by}, {step.max_size if step else ''} au plus".strip()
        if stopped.height and key not in ("universe", "actionable"):
            failed = stopped.select(pl.col("failed").list.concat(pl.col("unknown"))).to_series()
            top = (
                failed.explode().drop_nulls().value_counts(sort=True).head(1)
                if failed.len()
                else pl.DataFrame()
            )
            if top.height:
                note = (note + " ; " if note else "") + f"élimine surtout : {top.row(0)[0]}"
            for r in stopped.sort("ticker").head(SAMPLE).iter_rows(named=True):
                checks = [_failed_check(view, cid, "FALSE") for cid in r["failed"] or []]
                checks += [_failed_check(view, cid, "UNKNOWN") for cid in r["unknown"] or []]
                if not checks and key in rank_steps:
                    checks = [
                        {
                            "id": key,
                            "label": f"hors des {rank_steps[key].max_size} premiers",
                            "verdict": "FALSE",
                        }
                    ]
                eliminated.append({"symbol": r["ticker"], "failed": checks})
        out.append(
            {
                "key": key,
                "label": _stage_label(view, key),
                "count": int(counts[key] or 0),
                "note": note,
                "eliminated": eliminated,
            }
        )
    return out


def _failed_check(view: StrategyView, cid: str, verdict: str) -> dict[str, Any]:
    c = view.criteria.get(cid)
    if c is None:
        return {"id": cid, "label": cid, "verdict": verdict}
    return {"id": c.id, "label": c.label, "when": c.when, "verdict": verdict}


def _contributions(view: StrategyView, rows: pl.DataFrame) -> list[dict[str, Any]]:
    labels = rows.select(pl.col("labels").explode()).to_series().drop_nulls()
    counts = dict(labels.value_counts().iter_rows())
    return [{"label": b, "count": int(counts.get(b, 0))} for b in view.plan.branches]


def _next_earnings(data_root: Path, ids: Sequence[str], day: date) -> dict[str, dict[str, Any]]:
    path = earnings_path(data_root)
    if not path.is_file():
        return {}
    rows = (
        pl.scan_parquet(path)
        .filter(pl.col("instrument_id").is_in(list(ids)) & (pl.col("session") >= day))
        .group_by("instrument_id")
        .agg(pl.all().sort_by("session").first())
        .select("instrument_id", "session", "form")
        .collect()
    )
    return {str(i): {"date": s, "form": str(f)} for i, s, f in rows.iter_rows()}


# --- sensitivity ---------------------------------------------------------------------------


def sensitivity(view: StrategyView, output: FunnelOutput) -> dict[str, Any]:
    """How strict each criterion is, from the near misses of the log (one criterion failed
    or unknown): its share of them, and the median ACTIONNABLE count if it were dropped
    (bounded by the size of the ranking, zero on sessions the regime blocks)."""
    per = pl.read_parquet(output.sessions_path)
    blocked_cols = [c for c in ("regime_blocked",) if c in per.columns]
    allow = f"allow_{view.plan.direction}"
    per = per.with_columns(
        (
            pl.any_horizontal([pl.col(c).fill_null(False) for c in blocked_cols] or [pl.lit(False)])
            | (~pl.col(allow).fill_null(True) if allow in per.columns else pl.lit(False))
        ).alias("__blocked")
    ).select("session", "actionable", "__blocked")
    log_rows = pl.read_parquet(
        output.log_path, columns=["session", "failed", "unknown", "n_failed"]
    )
    near = log_rows.filter(pl.col("n_failed") == 1).with_columns(
        pl.col("failed").list.concat(pl.col("unknown")).list.first().alias("sole")
    )
    total = near.height
    cap = min((s.max_size for s in view.plan.steps if isinstance(s, RankStep)), default=None)
    median = per.get_column("actionable").median()
    items: list[dict[str, Any]] = []
    # criteria of the log (the version that produced it), named after the current file
    seen = cast(list[str], near.get_column("sole").drop_nulls().unique().sort().to_list())
    known = dict(view.criteria)
    for cid in seen:
        known.setdefault(cid, Criterion(cid, cid, "", ""))
    for c in known.values():
        mine = near.filter(pl.col("sole") == c.id)
        extra = mine.group_by("session").len()
        relaxed = per.join(extra, on="session", how="left").with_columns(
            pl.when(pl.col("__blocked"))
            .then(pl.col("actionable"))
            .otherwise(pl.col("actionable") + pl.col("len").fill_null(0))
            .alias("relaxed")
        )
        col = (
            pl.col("relaxed") if cap is None else pl.min_horizontal(pl.col("relaxed"), pl.lit(cap))
        )
        value = relaxed.select(col.median()).item()
        items.append(
            {
                "id": c.id,
                "label": c.label,
                "threshold": c.when,
                "stage": c.stage,
                "sole_failure": round(mine.height / total, 4) if total else 0.0,
                "near_misses": mine.height,
                "actionable_median_relaxed": round(float(value or 0)),
                "note": None if c.id in view.criteria else "absent de la version actuelle",
            }
        )
    items.sort(key=lambda i: (-cast(float, i["sole_failure"]), str(i["id"])))
    return {
        "strategy_id": view.id,
        "strategy_current": output.content_hash == view.content_hash,
        "from": output.start,
        "to": output.end,
        "sessions": per.height,
        "near_misses": total,
        "actionable_median": round(float(cast(float, median) or 0)),
        "items": items,
    }


def _int(value: Any) -> int | None:
    return None if value is None else int(value)
