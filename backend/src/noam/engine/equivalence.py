"""`noam reference`: equivalence of the reference mode with passes B + C (P1-12, ADR 0027).

On a sample (a period and the n instruments most often ACTIONNABLE in it, or a given list),
the same candidates go through:

- pass B, restricted to these instruments and written to the folder of the test, then
  pass C in memory, for each profile of the strategy (D77);
- the reference mode (`engine.reference`), minute by minute.

Both must give the same trades (signal, layout, quantities, exit instant and type) and the
same values (entry, commissions, proceeds, net, r, equity of each session) within 1e-6 USD.
The report (`equivalence.md`) gives counts and differences only, never a result (D66).
Outputs: `DATA_ROOT/runs/reference/<strategy id>/<from>_<to>_<hash12>_<n>t_<capital>usd/`.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.ingest.runlog import human_duration
from noam.engine.funnel import FunnelPlan
from noam.engine.pass_a import git_commit, run_pass_a
from noam.engine.pass_b import candidates_of, run_pass_b
from noam.engine.pass_c import build_inputs, config_of, profiles, rows_frame
from noam.engine.portfolio import simulate
from noam.engine.reference import Reference, choose_instruments, compare, run_reference
from noam.engine.signals import EntryPlan
from noam.research.periods import PeriodUse
from noam.strategy.validate import Loaded

Log = Callable[[str], None]
TOLERANCE_USD = 1e-6


def reference_dir(
    data_root: Path, loaded: Loaded, start: date, end: date, n: int, capital: float
) -> Path:
    assert loaded.strategy is not None
    name = f"{start.isoformat()}_{end.isoformat()}_{loaded.content_hash[:12]}_{n}t_{capital:g}usd"
    return data_root / "runs" / "reference" / loaded.strategy.meta.id / name


@dataclass(frozen=True)
class Equivalence:
    rows: list[dict[str, Any]]  # one per profile (`reference.compare`)
    instruments: list[str]
    reference: Reference
    out: Path
    seconds_bc: float

    @property
    def equivalent(self) -> bool:
        return all(r["equivalent"] for r in self.rows)


def run_equivalence(
    data_root: Path,
    loaded: Loaded,
    plan: FunnelPlan,
    entry: EntryPlan,
    calendar: TradingCalendar,
    start: date,
    end: date,
    use: PeriodUse,
    capital: float,
    *,
    n_instruments: int = 20,
    instruments: list[str] | None = None,
    log: Log = print,
) -> Equivalence:
    assert loaded.strategy is not None
    strategy = loaded.strategy
    if instruments is None:
        pass_a = run_pass_a(data_root, loaded, plan, calendar, start, end, use, log=log)
        cands = candidates_of(data_root, calendar, pass_a.result.log, plan, ghosts=False)
        instruments = choose_instruments(cands, n_instruments)
    chosen = sorted(instruments)
    out = reference_dir(data_root, loaded, start, end, len(chosen), capital)
    log(f"Équivalence sur {len(chosen)} titres : {', '.join(chosen)}")

    began = time.perf_counter()
    done_b = run_pass_b(
        data_root, loaded, plan, entry, calendar, start, end, use,
        ghosts=False, log=log, instruments=chosen, out=out / "pass_b",
    )  # fmt: skip
    bc: list[tuple[str, pl.DataFrame, pl.DataFrame, pl.DataFrame]] = []
    for profile in profiles(strategy):
        config = config_of(profile.strategy, capital)
        inputs = build_inputs(done_b.out, data_root, strategy, config, calendar, start, end)
        result = simulate(inputs, config, calendar)
        trades, equity = rows_frame(result.trades), rows_frame(result.equity)
        decisions = rows_frame(result.decisions)
        bc.append((profile.name, trades, equity, decisions))
        folder = out / "bc" / profile.name
        folder.mkdir(parents=True, exist_ok=True)
        trades.write_parquet(folder / "trades.parquet")
        equity.write_parquet(folder / "equity.parquet")
        decisions.write_parquet(folder / "decisions.parquet")
    seconds_bc = time.perf_counter() - began
    log(f"Passes B + C : {human_duration(seconds_bc)}")

    ref = run_reference(
        data_root, loaded, plan, entry, calendar, start, end, use, capital,
        instruments=chosen, log=log,
    )  # fmt: skip
    log(f"Mode de référence : {human_duration(ref.seconds)} ({ref.states} états intraday)")
    for run in ref.runs:
        folder = out / "reference" / run.profile
        folder.mkdir(parents=True, exist_ok=True)
        run.trades.write_parquet(folder / "trades.parquet")
        run.equity.write_parquet(folder / "equity.parquet")
        run.decisions.write_parquet(folder / "decisions.parquet")
    rows = compare(bc, ref.runs, TOLERANCE_USD)
    report = equivalence_report(rows, chosen, start, end, capital, seconds_bc, ref)
    (out / "equivalence.md").write_text(report + "\n", encoding="utf-8", newline="\n")
    manifest = {
        "kind": "reference",
        "strategy": {
            "id": strategy.meta.id,
            "version": strategy.meta.version,
            "content_hash": loaded.content_hash,
        },
        "period": {"from": start.isoformat(), "to": end.isoformat()},
        "periods_touched": list(use.touched),
        "initial_capital_usd": capital,
        "instruments": chosen,
        "tolerance_usd": TOLERANCE_USD,
        "equivalent": all(r["equivalent"] for r in rows),
        "profiles": rows,
        "git_commit": git_commit(),
        "timing_s": {"passes_b_c": round(seconds_bc, 1), "reference": round(ref.seconds, 1)},
    }
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return Equivalence(rows, chosen, ref, out, seconds_bc)


def equivalence_report(
    rows: list[dict[str, Any]],
    instruments: list[str],
    start: date,
    end: date,
    capital: float,
    seconds_bc: float,
    ref: Reference,
) -> str:
    """Counts and differences only (D66): no result in R or in dollars."""
    table = pl.DataFrame(
        [
            {
                "profil": r["profile"],
                "trades B+C": r["trades_bc"],
                "trades réf.": r["trades_ref"],
                "décisions B+C": r["decisions_bc"],
                "décisions réf.": r["decisions_ref"],
                "mêmes trades": "oui" if r["same_trades"] else "non",
                "mêmes décisions": "oui" if r["same_decisions"] else "non",
                "écart max valeurs": f"{r['max_value_gap']:.2e}",
                "écart max equity": f"{r['max_equity_gap']:.2e}",
                "équivalent": "oui" if r["equivalent"] else "NON",
            }
            for r in rows
        ]
    )
    with pl.Config(
        tbl_rows=-1,
        tbl_cols=-1,
        tbl_width_chars=200,
        tbl_hide_dataframe_shape=True,
        tbl_hide_column_data_types=True,
    ):
        text = str(table)
    ok = all(r["equivalent"] for r in rows)
    lines = [
        f"# Équivalence du mode de référence avec les passes B + C ({capital:,.0f} USD)".replace(
            ",", " "
        ),
        "",
        "Comptes et écarts seulement : aucun résultat en R ni en dollars (D66).",
        "",
        f"- période : {start} → {end} ({ref.sessions} séances)",
        f"- titres ({len(instruments)}) : {', '.join(instruments)}",
        f"- candidats ACTIONNABLES : {ref.candidates}",
        f"- tolérance : {TOLERANCE_USD:g} USD",
        f"- verdict : {'ÉQUIVALENTS' if ok else 'DIFFÉRENTS'}",
        "",
        text,
        "",
        "## Chronométrage",
        "",
        f"- passes B + C : {human_duration(seconds_bc)}",
        f"- mode de référence : {human_duration(ref.seconds)} "
        f"({ref.states} états intraday recalculés)",
    ]
    for r in rows:
        if r["first_difference"] is not None:
            lines.append(
                f"- {r['profile']} : premier trade différent au rang {r['first_difference']}"
            )
    return "\n".join(lines)
