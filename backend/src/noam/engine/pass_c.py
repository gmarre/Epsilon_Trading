"""`noam portfolio`: pass C on the outputs of pass B (P1-11, ADR 0024).

Pass C replays the portfolio alone: it reads the run of pass B of the same strategy (same
content hash) and period, and the regime of its pass A, and never the minute bars. Each
initial capital gives its own output folder
(`DATA_ROOT/runs/portfolio/<strategy id>/<from>_<to>_<hash12>_<capital>usd/`, regenerable):
`trades.parquet`, `fills.parquet`, `decisions.parquet` (each filled ACTIONNABLE signal,
taken or refused with its motive), `equity.parquet` (one row per session), `ladder.parquet`
(changes of defensive level and MM-009 permissions), `shadows.parquet` (shadow trades, D76),
`stats.md` (counts only, D66) and `manifest.json`.

Profiles (D77): when `risk.drawdown_ladder.role` is `companion`, the reference portfolio runs at
constant risk (ladder off) and the defensive profile (ladder and shadow trades) is simulated on the
same inputs, written to `defensive/` and reported next to it in `stats.md` (EXE-008).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.core.paths import data_path, stored_path
from noam.data.events.earnings import earnings_path
from noam.data.events.macro import macro_calendar_path, read_macro_calendar
from noam.data.ingest.runlog import human_duration
from noam.engine.pass_a import git_commit, strategy_path
from noam.engine.pass_b import ACTIONABLE, EXIT_LABELS, signals_dir
from noam.engine.path_book import EarningsMissing
from noam.engine.portfolio import (
    Candidate,
    Config,
    Inputs,
    NoteRow,
    PathEvent,
    PathInfo,
    RegimeDay,
    Result,
    merge_stop_sales,
    simulate,
)
from noam.engine.signals import FILLED
from noam.guards.entry import EarningsIndex, entry_rules, macro_blocked_sessions
from noam.research.periods import PeriodUse
from noam.strategy import schema as s
from noam.strategy.blocks import sizing as sz
from noam.strategy.blocks.regime import sa_params
from noam.strategy.hard_rules import load_hard_rules
from noam.strategy.validate import Loaded

Log = Callable[[str], None]

MOTIVES_FR = {
    "already_held": "titre déjà en position",
    "HR-03": "veille d'un événement macro (HR-03)",
    "HR-03_calendar": "calendrier macro absent (HR-03)",
    "HR-04": "résultats dans les 3 jours (HR-04)",
    "regime_blocked": "régime : donnée daily inconnue",
    "sa_unknown": "note de séance inconnue (SA)",
    "HR-01": "deux trades risqués ouverts (HR-01)",
    "HR-02": "trois nouvelles positions dans la séance (HR-02)",
    "equity": "equity nulle ou négative",
    "budget": "budget de risque insuffisant (MM-005)",
    "cost_gate": "commissions > 20 % du risque (EXE-004)",
    "cash": "espèces insuffisantes",
    "symbol_cap": "plafond par titre (EXP-006)",
    "gross_cap": "exposition totale (EXP-006)",
    "aggregate_risk": "risque agrégé 3 % (EXP-006)",
    "participation": "1 % du volume de la barre (EXE-004)",
    "invalid_stop": "stop du mauvais côté",
}


class PassBMissing(FileNotFoundError):
    """The run of pass B of this strategy and period does not exist."""


class PortfolioError(ValueError):
    """The strategy cannot run in pass C."""


def portfolio_dir(
    data_root: Path,
    loaded: Loaded,
    start: date,
    end: date,
    capital: float,
    cost_multiplier: float = 1.0,
) -> Path:
    assert loaded.strategy is not None
    name = f"{start.isoformat()}_{end.isoformat()}_{loaded.content_hash[:12]}_{capital:g}usd"
    if cost_multiplier != 1.0:
        name += f"_x{cost_multiplier:g}"
    return data_root / "runs" / "portfolio" / loaded.strategy.meta.id / name


CONSTANT = "constant_risk"
DEFENSIVE = "defensive"
PROFILE_FR = {CONSTANT: "risque constant", DEFENSIVE: "défensif (paliers DD)"}


@dataclass(frozen=True)
class Profile:
    name: str  # CONSTANT or DEFENSIVE
    strategy: s.Strategy


def profiles(strategy: s.Strategy) -> list[Profile]:
    """The reference profile first, then the companion profile if any (D77)."""
    ladder = strategy.risk.drawdown_ladder
    if not ladder.enabled:
        return [Profile(CONSTANT, strategy)]
    if ladder.role == "reference":
        return [Profile(DEFENSIVE, strategy)]
    off = ladder.model_copy(update={"enabled": False})
    constant = strategy.model_copy(
        update={"risk": strategy.risk.model_copy(update={"drawdown_ladder": off})}
    )
    return [Profile(CONSTANT, constant), Profile(DEFENSIVE, strategy)]


@dataclass(frozen=True)
class PassC:
    result: Result
    trades: pl.DataFrame
    decisions: pl.DataFrame
    equity: pl.DataFrame
    out: Path
    seconds: float
    profile: str = CONSTANT
    companion: PassC | None = None


def config_of(strategy: s.Strategy, capital: float, cost_multiplier: float = 1.0) -> Config:
    """Configuration of the portfolio. `cost_multiplier` (EXE-004: 1, 2, 3) multiplies the
    commissions and the slippage of pass C, never the paths of pass B (ADR 0029)."""
    if strategy.meta.direction != "long":
        raise PortfolioError("passe C : seules les stratégies long sont prises en charge en P1")
    overrides = strategy.account_rules.overrides() if strategy.account_rules.enabled else {}
    regime = strategy.regime
    sa = (
        sa_params(regime.params)
        if isinstance(regime, s.RegimeSituationalAwareness) and regime.enabled
        else None
    )
    ex = strategy.execution
    return Config(
        capital=capital,
        sizing=strategy.risk.sizing,
        risk=strategy.risk,
        fractions=tuple(strategy.risk.tranches.stops),
        min_qty=strategy.risk.tranches.min_qty_for_tranches,
        caps=strategy.risk.portfolio_caps,
        commission=replace(commission_of(ex.commission), multiplier=cost_multiplier),
        min_usd=ex.slippage.min_usd * cost_multiplier,
        max_cost_to_risk=ex.max_cost_to_risk,
        participation_pct=ex.participation_max_pct,
        sa=sa,
        rules=entry_rules(load_hard_rules(), overrides),
        cost_multiplier=cost_multiplier,
    )


def commission_of(model: s.CommissionPerOrder | s.CommissionIbkrFixed) -> sz.Commission:
    if isinstance(model, s.CommissionPerOrder):
        return sz.Commission.flat(model.usd)
    return sz.Commission(
        per_share_usd=model.per_share_usd,
        min_usd=model.min_usd,
        max_pct_of_value=model.max_pct_of_value,
        sec_fee_rate=model.sec_fee_rate,
        finra_taf_per_share=model.finra_taf_per_share,
    )


def priority_sort(frame: pl.DataFrame, priority: list[str]) -> pl.DataFrame:
    """Candidates by fill instant, then `risk.priority` (nulls last), then instrument_id."""
    by: list[str] = ["entry_ts"]
    descending: list[bool] = [False]
    for raw in priority:
        text = raw.strip()
        key = text.removeprefix("-").strip()
        column = key if key == s.PRIORITY_TIE_BREAKER else f"D1.{key}"
        if column not in frame.columns:
            continue
        by.append(column)
        descending.append(text.startswith("-"))
    if s.PRIORITY_TIE_BREAKER not in by:
        by.append(s.PRIORITY_TIE_BREAKER)
        descending.append(False)
    by.append("minute")
    descending.append(False)
    return frame.sort(by, descending=descending, nulls_last=True)


def build_inputs(
    folder: Path,
    data_root: Path,
    strategy: s.Strategy,
    config: Config,
    calendar: TradingCalendar,
    start: date,
    end: date,
) -> Inputs:
    """Inputs of `portfolio.simulate` from a pass B folder (and its pass A run)."""
    signals = pl.read_parquet(folder / "signals.parquet")
    paths = pl.read_parquet(folder / "paths.parquet")
    events = pl.read_parquet(folder / "trade_paths.parquet")
    note = pl.read_parquet(folder / "session_note.parquet")
    marks = pl.read_parquet(folder / "marks.parquet")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    sessions_file = data_path(data_root, manifest["funnel_run"]) / "sessions.parquet"

    filled = (
        signals.filter((pl.col("kind") == ACTIONABLE) & (pl.col("outcome") == FILLED))
        if signals.height and "kind" in signals.columns
        else pl.DataFrame()
    )
    act = paths.filter(pl.col("kind") == ACTIONABLE) if paths.height else paths
    candidates: list[Candidate] = []
    if filled.height:
        filled = filled.with_columns(
            pl.format(
                "{}:{}:{}", pl.col("session").cast(pl.String), "instrument_id", "minute"
            ).alias("signal_id")
        )
        per_layout: dict[str, dict[str, PathInfo]] = {}
        entry_ts: dict[str, Any] = {}
        for row in act.iter_rows(named=True):
            info = PathInfo(
                path_id=row["path_id"],
                layout=row["layout"],
                entry_price=float(row["entry_price"]),
                tranche_stops=tuple(float(x) for x in row["tranche_stops"]),
                j1_factor=float(row["j1_factor"]),
                slippage_bps=float(row["slippage_bps"]),
                fill_price=float(row["fill_price"]),
            )
            per_layout.setdefault(row["signal_id"], {})[row["layout"]] = info
            entry_ts[row["signal_id"]] = row["entry_ts"]
        filled = filled.filter(pl.col("signal_id").is_in(list(per_layout))).with_columns(
            pl.col("signal_id")
            .replace_strict(entry_ts, return_dtype=pl.Datetime("us", "UTC"))
            .alias("entry_ts")
        )
        filled = priority_sort(filled, strategy.risk.priority)
        for order, row in enumerate(filled.iter_rows(named=True)):
            limit = row.get("limit")
            candidates.append(
                Candidate(
                    signal_id=row["signal_id"],
                    session=row["session"],
                    instrument_id=row["instrument_id"],
                    ticker=row["ticker"],
                    minute=int(row["minute"]),
                    ts=row["entry_ts"],
                    limit=float(limit if limit is not None else row["threshold"]),
                    stop=float(row["stop"]),
                    next_volume=None
                    if row.get("next_volume") is None
                    else float(row["next_volume"]),
                    flagged=bool(row.get("flagged") or False),
                    order=order,
                    paths=per_layout[row["signal_id"]],
                )
            )

    by_path: dict[str, list[PathEvent]] = {}
    wanted = set(act.get_column("path_id").to_list()) if act.height else set[str]()
    if events.height and wanted:
        for row in events.filter(pl.col("path_id").is_in(sorted(wanted))).iter_rows(named=True):
            by_path.setdefault(row["path_id"], []).append(
                PathEvent(
                    ts=row["ts"],
                    session=row["session"],
                    seq=int(row["seq"]),
                    kind=row["kind"],
                    tranche=int(row["tranche"]),
                    pct=row["pct"],
                    price=row["price"],
                    scale=float(row["scale"]),
                    stop=row["stop"],
                    volume=row.get("volume"),
                )
            )
    for key, value in by_path.items():
        value.sort(key=lambda e: e.seq)
        if strategy.risk.tranches.merge_equal_stops:
            by_path[key] = merge_stop_sales(value)

    notes = {
        (r["session"], int(r["minute"])): NoteRow(
            spy_gap_pct=r["spy_gap_pct"],
            wl_size=int(r["wl_size"]),
            wl_priced=int(r["wl_priced"]),
            wl_up=r["wl_up"],
            top_up=r["top_up"],
        )
        for r in note.iter_rows(named=True)
    }
    mark_map: dict[tuple[date, int | None], dict[str, tuple[float | None, float | None]]] = {}
    for day, minute, iid, price, prev in marks.select(
        "session", "minute", "instrument_id", "price", "prev_close"
    ).iter_rows():
        mark_map.setdefault((day, minute), {})[iid] = (price, prev)

    regime, macro, earnings, sessions = account_context(
        data_root, sessions_file, config, calendar, start, end
    )
    return Inputs(
        candidates=candidates,
        events=by_path,
        regime=regime,
        note=notes,
        marks=mark_map,
        macro=macro,
        earnings=earnings,
        sessions=sessions,
    )


def account_context(
    data_root: Path,
    sessions_file: Path,
    config: Config,
    calendar: TradingCalendar,
    start: date,
    end: date,
) -> tuple[dict[date, RegimeDay], dict[date, str] | None, EarningsIndex | None, list[date]]:
    """Daily regime of pass A (`sessions.parquet`), HR-03 blocked sessions (None: calendar
    missing), HR-04 index and the sessions of the period: the inputs of pass C that do not
    come from pass B (also read by the reference mode)."""
    regime: dict[date, RegimeDay] = {}
    if sessions_file.is_file():
        per = pl.read_parquet(sessions_file)
        for row in per.iter_rows(named=True):
            up = row.get("sa_proxies_up")
            regime[row["session"]] = RegimeDay(
                unfavourable=row.get("regime_unfavourable"),
                proxies_up=None if up is None else round(float(up)),
                blocked=bool(row.get("regime_blocked") or False),
                multiplier=row.get("size_multiplier"),
            )
    rules = config.rules
    macro: dict[date, str] | None = {}
    if rules.macro_events is not None:
        path = macro_calendar_path(data_root)
        macro = (
            macro_blocked_sessions(
                read_macro_calendar(path, calendar),
                rules.macro_events,
                rules.block_event_day,
                calendar,
            )
            if path.is_file()
            else None
        )
    earnings: EarningsIndex | None = None
    if rules.earnings is not None:
        path = earnings_path(data_root)
        if not path.is_file():
            raise EarningsMissing(f"HR-04 : {path} absent ; lancer `noam data events` d'abord")
        earnings = EarningsIndex(pl.read_parquet(path), rules.earnings, calendar)
    last = end if calendar.is_session(end) else calendar.previous_session(end)
    return regime, macro, earnings, calendar.sessions_in_range(start, last)


def run_pass_c(
    data_root: Path,
    loaded: Loaded,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    capital: float,
    *,
    cost_multiplier: float = 1.0,
    log: Log = print,
) -> PassC:
    assert loaded.strategy is not None
    strategy = loaded.strategy
    folder = signals_dir(data_root, loaded, start, end)
    if not (folder / "manifest.json").is_file() or not (folder / "marks.parquet").is_file():
        raise PassBMissing(
            f"passe B absente pour cette version de la stratégie et cette période ({folder}) : "
            "lancer `noam signals` d'abord"
        )
    began = time.perf_counter()
    plan = profiles(strategy)
    inputs = build_inputs(
        folder, data_root, strategy, config_of(plan[0].strategy, capital), calendar, start, end
    )
    out = portfolio_dir(data_root, loaded, start, end, capital, cost_multiplier)
    runs: list[tuple[Profile, Result, dict[str, pl.DataFrame], float]] = []
    for profile in plan:
        t0 = time.perf_counter()
        config = config_of(profile.strategy, capital, cost_multiplier)
        result = simulate(inputs, config, calendar)
        frames = {
            "trades": rows_frame(result.trades),
            "fills": rows_frame(result.fills),
            "decisions": rows_frame(result.decisions),
            "equity": rows_frame(result.equity),
            "ladder": rows_frame(result.ladder_changes),
            "shadows": rows_frame(result.shadows),
        }
        runs.append((profile, result, frames, time.perf_counter() - t0))
    seconds = time.perf_counter() - began
    reports: list[str] = []
    for i, (profile, _, frames, spent) in enumerate(runs):
        folder_out = out if i == 0 else out / profile.name
        folder_out.mkdir(parents=True, exist_ok=True)
        for name, frame in frames.items():
            frame.write_parquet(folder_out / f"{name}.parquet")
        reports.append(
            stats_report(
                frames["trades"],
                frames["decisions"],
                frames["fills"],
                start,
                end,
                capital,
                spent,
                frames["equity"] if profile.name == DEFENSIVE else None,
                frames["ladder"],
                frames["shadows"],
                profile=profile.name,
                reference=i == 0,
            )
        )
    text = "\n\n".join(
        [comparison_lines(runs[0][2], runs[1][2], start, end), *reports]
        if len(runs) > 1
        else reports
    )
    (out / "stats.md").write_text(text + "\n", encoding="utf-8", newline="\n")

    def rows(frames: dict[str, pl.DataFrame]) -> dict[str, int]:
        return {
            "trades": frames["trades"].height,
            "fills": frames["fills"].height,
            "decisions": frames["decisions"].height,
            "sessions": frames["equity"].height,
            "shadows": frames["shadows"].height,
        }

    manifest = {
        "kind": "portfolio",
        "strategy": {
            "id": strategy.meta.id,
            "version": strategy.meta.version,
            "content_hash": loaded.content_hash,
            "path": strategy_path(loaded.path),
        },
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "periods_touched": list(use.touched),
        "validation_unlocked": use.unlocks_validation,
        "initial_capital_usd": capital,
        "cost_multiplier": cost_multiplier,
        "signals_run": stored_path(data_root, folder),
        "hard_rules_version": load_hard_rules().version,
        "macro_calendar": inputs.macro is not None,
        "git_commit": git_commit(),
        "profiles": {
            "reference": runs[0][0].name,
            "companion": runs[1][0].name if len(runs) > 1 else None,
        },
        "rows": {"candidates": len(inputs.candidates), **rows(runs[0][2])},
        "companion_rows": rows(runs[1][2]) if len(runs) > 1 else None,
        "timing_s": {"portfolio": round(seconds, 1)},
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    stress = "" if cost_multiplier == 1.0 else f", coûts multipliés par {cost_multiplier:g}"
    log(f"Passe C ({capital:g} USD{stress}) : {human_duration(seconds)}, sorties dans {out}")
    done = [
        PassC(result, f["trades"], f["decisions"], f["equity"], out, spent, profile.name)
        for profile, result, f, spent in runs
    ]
    if len(done) > 1:
        return replace(done[0], companion=replace(done[1], out=out / DEFENSIVE))
    return done[0]


def rows_frame(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return pl.DataFrame(rows, infer_schema_length=None) if rows else pl.DataFrame()


def _table(df: pl.DataFrame) -> str:
    with pl.Config(
        tbl_rows=-1,
        tbl_cols=-1,
        tbl_width_chars=200,
        tbl_hide_dataframe_shape=True,
        tbl_hide_column_data_types=True,
        float_precision=2,
    ):
        return str(df)


LEVEL_ORDER = ("START", "DD1", "DD2", "DD3", "DD4")


def _ladder_lines(
    equity: pl.DataFrame | None, ladder: pl.DataFrame | None, shadows: pl.DataFrame | None
) -> list[str]:
    """Sessions at each defensive level, level changes and shadow trades (MM-004, D76)."""
    if equity is None or not equity.height or "level" not in equity.columns:
        return []
    per = equity.group_by("level").agg(pl.len().alias("séances"))
    levels = (
        pl.DataFrame({"level": list(LEVEL_ORDER)})
        .join(per, on="level", how="left")
        .with_columns(pl.col("séances").fill_null(0).cast(pl.Int64))
        .with_columns((100.0 * pl.col("séances") / equity.height).round(1).alias("%"))
        .rename({"level": "palier"})
    )
    changes = (
        ladder.filter(pl.col("change").is_not_null())
        if ladder is not None and ladder.height
        else pl.DataFrame()
    )
    by_shadow = (
        int(changes.get_column("shadow").sum())
        if changes.height and "shadow" in changes.columns
        else 0
    )
    lines = [
        "",
        "## Paliers défensifs (MM-004)",
        "",
        "Séances passées à chaque palier (palier à la clôture) :",
        "",
        _table(levels),
        "",
        f"- changements de palier : {changes.height} (dont {by_shadow} après un trade à blanc)",
    ]
    if changes.height:
        kinds = changes.group_by("change").agg(pl.len().alias("fois")).sort("change")
        lines += ["", _table(kinds)]
    n = shadows.height if shadows is not None else 0
    lines += ["", f"- trades à blanc (D76, sans capital, comptés pour les paliers) : {n}"]
    if shadows is not None and n:
        by_level = (
            shadows.group_by("level")
            .agg(pl.len().alias("à blanc"))
            .rename({"level": "palier à l'entrée"})
            .sort("palier à l'entrée")
        )
        by_year = (
            shadows.group_by(pl.col("session").dt.year().alias("année"))
            .agg(pl.len().alias("à blanc"))
            .sort("année")
        )
        lines += ["", _table(by_level), "", _table(by_year)]
    return lines


def comparison_lines(
    reference: dict[str, pl.DataFrame],
    companion: dict[str, pl.DataFrame],
    start: date,
    end: date,
) -> str:
    """Side-by-side counts of the reference and companion profiles (D77), no gains."""
    n_months = months_in(start, end)

    def row(name: str, role: str, frames: dict[str, pl.DataFrame]) -> dict[str, Any]:
        trades, ladder, equity = frames["trades"], frames["ladder"], frames["equity"]
        changes = (
            ladder.filter(pl.col("change").is_not_null()).height
            if ladder.height and "change" in ladder.columns
            else 0
        )
        deep = (
            equity.filter(pl.col("level") == "DD4").height
            if equity.height and "level" in equity.columns
            else 0
        )
        return {
            "profil": PROFILE_FR.get(name, name),
            "rôle": role,
            "trades": trades.height,
            "par mois": round(trades.height / n_months, 2),
            "à blanc": frames["shadows"].height,
            "changements de palier": changes,
            "séances en DD4": deep,
        }

    table = pl.DataFrame(
        [
            row(CONSTANT, "référence (verdict)", reference),
            row(DEFENSIVE, "comparaison", companion),
        ]
    )
    return "\n".join(
        [
            "# Comparaison des profils (D77, EXE-008)",
            "",
            "Le verdict porte sur le profil de référence ; le profil défensif est rapporté à côté.",
            "",
            _table(table),
        ]
    )


def months_in(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month + 1


def monthly_counts(trades: pl.DataFrame, start: date, end: date) -> pl.DataFrame:
    """Trades opened per month (year x month), every month of the period present."""
    months = [
        (y, m)
        for y in range(start.year, end.year + 1)
        for m in range(1, 13)
        if (y, m) >= (start.year, start.month) and (y, m) <= (end.year, end.month)
    ]
    base = pl.DataFrame(
        {"année": [y for y, _ in months], "mois": [m for _, m in months]},
        schema={"année": pl.Int32, "mois": pl.Int8},
    )
    if trades.height:
        per = trades.group_by(
            pl.col("session").dt.year().cast(pl.Int32).alias("année"),
            pl.col("session").dt.month().cast(pl.Int8).alias("mois"),
        ).agg(pl.len().alias("trades"))
        base = base.join(per, on=["année", "mois"], how="left")
    else:
        base = base.with_columns(pl.lit(0).alias("trades"))
    return base.with_columns(pl.col("trades").fill_null(0).cast(pl.Int64))


def stats_report(
    trades: pl.DataFrame,
    decisions: pl.DataFrame,
    fills: pl.DataFrame,
    start: date,
    end: date,
    capital: float,
    seconds: float,
    equity: pl.DataFrame | None = None,
    ladder: pl.DataFrame | None = None,
    shadows: pl.DataFrame | None = None,
    *,
    profile: str | None = None,
    reference: bool = True,
) -> str:
    """Counts of pass C, without any result in R or in dollars (D66)."""
    n_months = months_in(start, end)
    monthly = monthly_counts(trades, start, end)
    grid = monthly.pivot(on="mois", index="année", values="trades").fill_null(0)
    grid = grid.with_columns(pl.sum_horizontal(pl.exclude("année")).alias("total"))
    title = f"# Passe C : portefeuille ({capital:,.0f} USD)".replace(",", " ")
    if profile is not None:
        role = "profil de référence" if reference else "profil de comparaison (D77, EXE-008)"
        title += f", {PROFILE_FR.get(profile, profile)} : {role}"
    lines = [
        title,
        "",
        "Comptes seulement : aucun résultat en R ni en dollars (D66, D70).",
        "",
        f"- signaux ACTIONNABLES exécutés (candidats) : {decisions.height}",
        f"- trades pris : {trades.height}",
        f"- trades par mois : {trades.height / n_months:.2f} en moyenne sur {n_months} mois",
        "",
        "## Trades par mois",
        "",
        _table(grid),
    ]
    if decisions.height:
        refused = decisions.filter(pl.col("motive").is_not_null())
        by = (
            refused.group_by("motive")
            .agg(pl.len().alias("refus"))
            .with_columns(
                pl.col("motive")
                .replace_strict(MOTIVES_FR, default=pl.col("motive"))
                .alias("libellé")
            )
            .sort("refus", descending=True)
        )
        every = (
            decisions.select(pl.col("failed").explode().alias("règle"))
            .drop_nulls()
            .group_by("règle")
            .agg(pl.len().alias("en échec"))
            .sort("en échec", descending=True)
        )
        lines += [
            "",
            "## Refus par motif (premier motif en échec)",
            "",
            _table(by.select("motive", "libellé", "refus")),
            "",
            "Toutes les règles en échec (un refus peut en cumuler plusieurs) :",
            "",
            _table(every),
        ]
        if "wl_size" in decisions.columns:
            partial = decisions.filter(pl.col("wl_priced") < pl.col("wl_size")).height
            unknown = decisions.filter(pl.col("motive") == "sa_unknown").height
            lines += [
                "",
                "## Note de séance (D75)",
                "",
                f"- décisions où un membre de la watchlist n'avait aucune transaction "
                f"(compté « pas en hausse ») : {partial}",
                f"- décisions avec une note inconnue (watchlist vide ou sans prix) : {unknown}",
            ]
    if trades.height:
        layouts = trades.group_by("layout").agg(pl.len().alias("trades")).sort("layout")
        binding = (
            trades.group_by("binding")
            .agg(pl.len().alias("trades"))
            .with_columns(
                pl.col("binding")
                .replace_strict(MOTIVES_FR, default=pl.col("binding"))
                .fill_null("(aucune)")
                .alias("libellé")
            )
            .sort("trades", descending=True)
        )
        exits = (
            trades.group_by("exit_type")
            .agg(pl.len().alias("trades"))
            .with_columns(
                pl.col("exit_type").replace_strict(EXIT_LABELS, default=pl.col("exit_type"))
            )
            .rename({"exit_type": "sortie"})
            .sort("sortie")
        )
        over = int(fills.get_column("over_participation").sum()) if fills.height else 0
        lines += [
            "",
            "## Trades",
            "",
            "Montage (MM-006 : trois stops dès 3 actions, sinon stop unique) :",
            "",
            _table(layouts),
            "",
            "Contrainte qui limite la quantité (celle que Q + 1 ne respecte pas) :",
            "",
            _table(binding.select("binding", "libellé", "trades")),
            "",
            "Type de sortie :",
            "",
            _table(exits),
            "",
            f"- entrées plafonnées à 1 % du volume de la barre : "
            f"{trades.filter(pl.col('binding') == 'participation').height}",
            "- ordres de sortie au-delà de 1 % du volume de leur barre (non plafonnés, D75) : "
            f"{over}",
            f"- trades d'un titre sans date de résultats connue (earnings_unknown, D52) : "
            f"{trades.filter(pl.col('earnings_unknown')).height}",
            f"- trades marqués D63 (barre corrigée ou exemptée) : "
            f"{trades.filter(pl.col('flagged')).height}",
        ]
    lines += _ladder_lines(equity, ladder, shadows)
    lines += ["", "## Chronométrage", "", f"- portefeuille : {human_duration(seconds)}"]
    return "\n".join(lines)
