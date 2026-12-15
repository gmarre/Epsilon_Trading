"""`noam backtest` (P1-13): a complete run on the registry (ADR 0019, ADR 0028).

The run (`noam.research.registry`) is prepared (hard rules, D62 lock, trial budget, version
check), registered, then computed:

- `fast` engine: passes A and B (the folder of pass B of the same strategy, period, code and
  data is reused: the cache of the paths), then pass C at the run's capital;
- `reference` engine: the reference mode, minute by minute (P1-12), much slower.

The run folder `DATA_ROOT/runs/<id>/` receives the outputs of the reference profile (D77):
`trades.parquet`, `decisions.parquet`, `equity.parquet`, `shadows.parquet` (and `fills.parquet`,
`ladder.parquet` with the fast engine), the companion profile in `defensive/`,
then `metrics.json` (`metrics`, `by_year`, `by_regime` of the API contract),
`trades.json`, `equity.json`, `metrics_defensive.json` and `report.html`. The run is closed
`succeeded` with its headline: it counts as a trial when it touches the test period (D62).

These files depend only on the strategy, the period, the parameters, the code and the data:
two identical runs give identical files (the run id and the instants are in the manifest
only).
"""

from __future__ import annotations

import html
import json
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar, xnys
from noam.data.base.quality import data_quality_version
from noam.data.market.build import market_dir
from noam.engine.pass_a import git_commit, run_dir, strategy_store
from noam.engine.pass_b import ACTIONABLE, EXIT_LABELS, run_pass_b, signals_dir
from noam.engine.pass_c import CONSTANT, DEFENSIVE, MOTIVES_FR, PROFILE_FR, run_pass_c
from noam.engine.reference import run_reference
from noam.engine.signals import NOT_FILLED, EntryError, compile_entry
from noam.research import metrics as mx
from noam.research.registry import PreparedRun, RunRecord, RunRefused
from noam.strategy.blocks.orders import BandError

Log = Callable[[str], None]
PARQUETS = ("trades", "fills", "decisions", "equity", "ladder", "shadows")


@dataclass(frozen=True)
class Backtest:
    headline: dict[str, Any]
    outputs: dict[str, str]
    trades: int
    decisions: int
    refused: int
    flagged: int  # trades flagged by D63 (corrected bar or exempt 09:30 bar)
    companion_trades: int | None
    seconds: float


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat().replace("+00:00", "Z")
    if isinstance(value, date):
        return value.isoformat()
    raise TypeError(f"non sérialisable : {type(value).__name__}")


def write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=_plain) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def spy_closes(data_root: Path, start: date, end: date) -> pl.DataFrame:
    """Adjusted closes of SPY over the period (benchmark, EXE-008); empty when absent."""
    path = market_dir(data_root) / "proxies.parquet"
    if not path.is_file():
        return pl.DataFrame(schema={"session": pl.Date, "close": pl.Float64})
    return (
        pl.read_parquet(path, columns=["session", "ticker", "close"])
        .filter((pl.col("ticker") == "SPY") & pl.col("session").is_between(start, end))
        .select("session", "close")
        .sort("session")
    )


def non_executions(signals: pl.DataFrame, start: date, end: date) -> int:
    """ACTIONNABLE orders posted and not filled (EXE-003) over the period."""
    if signals.height == 0 or "outcome" not in signals.columns:
        return 0
    return signals.filter(
        (pl.col("kind") == ACTIONABLE)
        & (pl.col("outcome") == NOT_FILLED)
        & pl.col("session").is_between(start, end)
    ).height


def reusable_pass_b(folder: Path, data_root: Path) -> bool:
    """A pass B folder of the same strategy content and period, computed by the same code
    on the same data quality corrections (cache of the paths, P1-10)."""
    manifest = folder / "manifest.json"
    if not manifest.is_file() or not (folder / "marks.parquet").is_file():
        return False
    m = json.loads(manifest.read_text(encoding="utf-8"))
    commit = git_commit()
    return (
        commit is not None
        and not commit.endswith("-dirty")
        and m.get("git_commit") == commit
        and m.get("data_quality_version") == data_quality_version()
    )


def trade_items(
    trades: pl.DataFrame, setups: dict[str, str], default_setup: str
) -> list[dict[str, Any]]:
    """`trades.json` items (API contract): one per trade, in the order of entry."""
    items: list[dict[str, Any]] = []
    sessions = xnys()
    for i, t in enumerate(trades.iter_rows(named=True), start=1):
        qty = int(t["qty"])
        held = len(sessions.sessions_in_range(t["session"], t["exit_session"]))
        items.append(
            {
                "trade_id": f"{i:04d}",
                "instrument_id": t["instrument_id"],
                "symbol": t["ticker"],
                "setup": setups.get(t["signal_id"], default_setup),
                "entry_time": t["entry_ts"],
                "entry_price": t["entry_price"],
                "initial_stop": t["initial_stop"],
                "exit_time": t["exit_ts"],
                "exit_price": t["proceeds"] / qty if qty else t["entry_price"],
                "exit_reason": EXIT_LABELS.get(t["exit_type"], t["exit_type"]),
                "holding_sessions": max(held, 1),
                "shares": qty,
                "size_multiplier": 1.0 if t["sa"] is None else float(t["sa"]),
                "result_r": 0.0 if t["r"] is None else float(t["r"]),
                "pnl": 0.0 if t["net"] is None else float(t["net"]),
            }
        )
    return items


def run_backtest(
    data_root: Path,
    prepared: PreparedRun,
    record: RunRecord,
    *,
    calendar: TradingCalendar | None = None,
    log: Log = print,
) -> Backtest:
    began = time.perf_counter()
    if record.cost_multiplier != 1.0 and record.engine_mode != "fast":
        raise RunRefused("stress des coûts (EXE-004) : moteur fast seulement")
    strategy = prepared.strategy
    loaded = prepared.loaded
    try:
        entry = compile_entry(strategy, prepared.plan)
    except (EntryError, BandError) as exc:
        raise RunRefused(str(exc)) from exc
    calendar = calendar or xnys()
    start, end, capital = record.start, record.end, record.capital
    folder = record.folder
    folder.mkdir(parents=True, exist_ok=True)
    strategy_store(data_root, prepared.plan).build(calendar, log=log)
    outputs: dict[str, str] = {}
    frames: dict[str, dict[str, pl.DataFrame]] = {}
    setups: dict[str, str] = {}
    if record.engine_mode == "fast":
        signals_folder = signals_dir(data_root, loaded, start, end)
        if reusable_pass_b(signals_folder, data_root):
            log(f"Passe B réutilisée : {signals_folder}")
        else:
            run_pass_b(
                data_root, loaded, prepared.plan, entry, calendar, start, end, prepared.use,
                ghosts=False, log=log,
            )  # fmt: skip
        signals = pl.read_parquet(signals_folder / "signals.parquet")
        if signals.height and "trigger_type" in signals.columns:
            keyed = signals.select(
                pl.format(
                    "{}:{}:{}", pl.col("session").cast(pl.String), "instrument_id", "minute"
                ).alias("id"),
                "trigger_type",
            )
            setups = dict(keyed.iter_rows())
        unfilled = non_executions(signals, start, end)
        done = run_pass_c(
            data_root, loaded, calendar, start, end, prepared.use, capital,
            cost_multiplier=record.cost_multiplier, log=log,
        )  # fmt: skip
        for sub in (None, DEFENSIVE):
            source = done.out if sub is None else done.out / sub
            if not source.is_dir():
                continue
            target = folder if sub is None else folder / sub
            target.mkdir(parents=True, exist_ok=True)
            for name in PARQUETS:
                if (source / f"{name}.parquet").is_file():
                    shutil.copyfile(source / f"{name}.parquet", target / f"{name}.parquet")
            frames[sub or "reference"] = {
                n: pl.read_parquet(target / f"{n}.parquet")
                for n in ("trades", "decisions", "equity")
            }
        outputs = {
            "funnel": _relative(run_dir(data_root, loaded, start, end), data_root),
            "signals": _relative(signals_folder, data_root),
            "portfolio": _relative(done.out, data_root),
        }
        profiles = [done.profile] + ([done.companion.profile] if done.companion else [])
    else:
        ref = run_reference(
            data_root, loaded, prepared.plan, entry, calendar, start, end, prepared.use,
            capital, log=log,
        )  # fmt: skip
        unfilled = ref.non_executions
        profiles = []
        for i, run in enumerate(ref.runs):
            target = folder if i == 0 else folder / run.profile
            target.mkdir(parents=True, exist_ok=True)
            run.trades.write_parquet(target / "trades.parquet")
            run.decisions.write_parquet(target / "decisions.parquet")
            run.equity.write_parquet(target / "equity.parquet")
            run.shadows.write_parquet(target / "shadows.parquet")
            frames["reference" if i == 0 else run.profile] = {
                "trades": run.trades,
                "decisions": run.decisions,
                "equity": run.equity,
            }
            profiles.append(run.profile)
        outputs = {"funnel": _relative(run_dir(data_root, loaded, start, end), data_root)}
    default_setup = entry.triggers[0].type if entry.triggers else strategy.meta.name
    bench = mx.Benchmark("SPY", spy_closes(data_root, start, end))
    main = frames["reference"]
    computed = mx.compute(
        main["trades"], main["equity"], capital, start, end,
        non_executions=unfilled, benchmark=bench,
    )  # fmt: skip
    write_json(
        folder / "metrics.json",
        {k: computed[k] for k in ("metrics", "by_year", "by_regime")},
    )
    write_json(folder / "equity.json", {"points": computed["points"]})
    write_json(
        folder / "trades.json",
        {"items": trade_items(main["trades"], setups, default_setup)},
    )
    companion = frames.get(DEFENSIVE)
    companion_metrics = None
    if companion is not None:
        companion_metrics = mx.compute(
            companion["trades"], companion["equity"], capital, start, end,
            non_executions=unfilled, benchmark=bench,
        )  # fmt: skip
        write_json(
            folder / "metrics_defensive.json",
            {k: companion_metrics[k] for k in ("metrics", "by_year", "by_regime")},
        )
    trades, decisions = main["trades"], main["decisions"]
    refused = decisions.filter(pl.col("motive").is_not_null()).height if decisions.height else 0
    flagged = trades.filter(pl.col("flagged")).height if trades.height else 0
    report = report_html(
        strategy.meta.id, strategy.meta.version, loaded.content_hash, start, end, capital,
        record.engine_mode, profiles, computed, companion_metrics, decisions, flagged,
        record.cost_multiplier,
    )  # fmt: skip
    (folder / "report.html").write_text(report, encoding="utf-8", newline="\n")
    outputs |= {
        "metrics": "metrics.json",
        "trades": "trades.json",
        "equity": "equity.json",
        "report": "report.html",
    }
    return Backtest(
        headline=computed["headline"],
        outputs=outputs,
        trades=trades.height,
        decisions=decisions.height,
        refused=refused,
        flagged=flagged,
        companion_trades=None if companion is None else companion["trades"].height,
        seconds=time.perf_counter() - began,
    )


# --- report -------------------------------------------------------------------------------

_METRIC_LABELS = (
    ("trades", "Trades", "n"),
    ("trades_per_month", "Trades par mois", "f2"),
    ("expectancy_r", "Espérance (R)", "f2"),
    ("win_rate", "Taux de réussite", "pct"),
    ("avg_win_r", "Gain moyen (R)", "f2"),
    ("avg_loss_r", "Perte moyenne (R)", "f2"),
    ("profit_factor", "Profit factor", "f2"),
    ("cagr", "CAGR", "pct"),
    ("max_drawdown", "Drawdown max", "pct"),
    ("max_drawdown_date", "Date du drawdown max", "s"),
    ("max_underwater_sessions", "Plus longue période sous le sommet (séances)", "n"),
    ("sharpe", "Sharpe", "f2"),
    ("sortino", "Sortino", "f2"),
    ("exposure", "Exposition moyenne", "pct"),
    ("avg_holding_sessions", "Durée moyenne (séances)", "f1"),
    ("cost_per_trade", "Coût par trade (USD)", "f2"),
    ("non_executions", "Non-exécutions", "n"),
)


def _fmt(value: Any, kind: str) -> str:
    if value is None:
        return "—"
    if kind == "pct":
        return f"{100 * float(value):.1f} %"
    if kind == "f2":
        return f"{float(value):.2f}"
    if kind == "f1":
        return f"{float(value):.1f}"
    return html.escape(str(value))


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{html.escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def report_html(
    strategy_id: str,
    version: str,
    content_hash: str,
    start: date,
    end: date,
    capital: float,
    engine: str,
    profiles: list[str],
    computed: dict[str, Any],
    companion: dict[str, Any] | None,
    decisions: pl.DataFrame,
    flagged: int,
    cost_multiplier: float = 1.0,
) -> str:
    """A simple self-contained HTML report (French), the same for two identical runs."""
    m = computed["metrics"]
    names = [PROFILE_FR.get(p, p) for p in profiles]
    metric_rows = [
        [html.escape(label), _fmt(m.get(key), kind)]
        + ([_fmt(companion["metrics"].get(key), kind)] if companion else [])
        for key, label, kind in _METRIC_LABELS
    ]
    bench = m.get("benchmark")
    if bench:
        metric_rows.append(
            [f"CAGR {html.escape(bench['symbol'])}", _fmt(bench["cagr"], "pct")]
            + (["—"] if companion else [])
        )
    years = [
        [
            str(y["year"]),
            str(y["trades"]),
            _fmt(y["win_rate"], "pct"),
            _fmt(y["expectancy_r"], "f2"),
            _fmt(y["return"], "pct"),
            _fmt(y["max_drawdown"], "pct"),
        ]
        for y in computed["by_year"]
    ]
    regimes = [
        [
            _fmt(r["size_multiplier"], "f2"),
            str(r["trades"]),
            _fmt(r["win_rate"], "pct"),
            _fmt(r["expectancy_r"], "f2"),
        ]
        for r in computed["by_regime"]
    ]
    motives: list[list[str]] = []
    if decisions.height:
        per = (
            decisions.filter(pl.col("motive").is_not_null())
            .group_by("motive")
            .agg(pl.len().alias("n"))
            .sort(["n", "motive"], descending=[True, False])
        )
        motives = [
            [html.escape(str(k)), html.escape(MOTIVES_FR.get(str(k), str(k))), str(n)]
            for k, n in per.iter_rows()
        ]
    columns = ["Mesure", names[0] if names else PROFILE_FR[CONSTANT]]
    if companion is not None and len(names) > 1:
        columns.append(f"{names[1]} (comparaison)")
    parts = [
        "<!DOCTYPE html>",
        '<html lang="fr"><head><meta charset="utf-8">',
        f"<title>Backtest {html.escape(strategy_id)} v{html.escape(version)}</title>",
        "<style>body{font-family:system-ui,sans-serif;margin:2rem;max-width:60rem}"
        "table{border-collapse:collapse;margin:.5rem 0 1.5rem}"
        "th,td{border:1px solid #ccc;padding:.25rem .6rem;text-align:right}"
        "th:first-child,td:first-child{text-align:left}</style></head><body>",
        f"<h1>Backtest {html.escape(strategy_id)} v{html.escape(version)}</h1>",
        f"<p>Hash {html.escape(content_hash[:12])} · {start} → {end} · capital "
        f"{capital:,.0f} USD · moteur {html.escape(engine)}".replace(",", " ")
        + ("" if cost_multiplier == 1.0 else f" · coûts multipliés par {cost_multiplier:g}")
        + "</p>",
        "<p>Le verdict porte sur le profil de référence (D77) ; le profil défensif est "
        "rapporté pour comparaison (EXE-008).</p>",
        "<h2>Mesures</h2>",
        _table(columns, metric_rows),
        "<h2>Par année</h2>",
        _table(
            ["Année", "Trades", "Réussite", "Espérance (R)", "Rendement", "Drawdown max"], years
        ),
        "<h2>Par multiplicateur SA à l'entrée</h2>",
        _table(["Multiplicateur", "Trades", "Réussite", "Espérance (R)"], regimes),
        "<h2>Refus par motif</h2>",
        _table(["Motif", "Libellé", "Refus"], motives),
        "<h2>Qualité des données (D63)</h2>",
        f"<p>Trades marqués « barre corrigée » ou « barre de 09:30 exemptée » : {flagged}</p>",
        "</body></html>",
    ]
    return "\n".join(parts) + "\n"
