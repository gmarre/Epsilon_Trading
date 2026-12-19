"""Review of the setups: the sessions to label and their charts (D83, ADR 0104).

`draw_sessions` picks one session per year of the training, with a fixed seed, at least two of
them with a SA of 1 or more at D-1: a draw (one uniform choice per year) is thrown away as a
whole until it fits, so every allowed set of five sessions is equally likely.

`review_charts` gives what the owner judges: the daily bars **up to D-1**, then what the
application hides until the answer (pivot, measures, what earlier definitions of the base say).
It never holds a bar of D or later, nor a result.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any, cast

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.features import library as lib
from noam.features import scans
from noam.features.explain import Explainer, PieceResult, RuleResult
from noam.features.store import bucket_of
from noam.lab.day import daily_bars, store_rows
from noam.lab.views import LabTable
from noam.strategy import schema as s
from noam.strategy.validate import load_strategy

SEED = 20261215
FAVOURABLE_SA, MIN_FAVOURABLE = 1.0, 2
SESSIONS_FILE = Path("review") / "sessions.json"
EXTRA_FILE = Path("review") / "sessions_extra.json"  # later draws, appended only (D86)
EXTRA_SEED = 20261219
BARS = 70
AVERAGES = (10, 20, 50)
MEASURE_GROUPS = ("impulsion", "canal", "resserrement", "volume")
BASE_STAGES = ("base", "impulsion", "consolidation")  # stages of noam_breakout_long 0.7.x
EARLIER = "noam_breakout_long"
VERDICT = {"VRAI": "TRUE", "FAUX": "FALSE"}


class DrawError(ValueError):
    """No set of sessions fits the rule."""


# --- sessions to label ----------------------------------------------------------------------


def draw_sessions(sessions: pl.DataFrame, years: Sequence[int], seed: int = SEED) -> pl.DataFrame:
    """One row per year (`sessions`: session, sa_d1, candidates)."""
    ordered = sessions.sort("session")
    by_year = [ordered.filter(pl.col("session").dt.year() == y) for y in years]
    if any(f.height == 0 for f in by_year):
        raise DrawError("une année n'a aucune séance dans le jeu de données")
    good = [f.filter(pl.col("sa_d1") >= FAVOURABLE_SA).height for f in by_year]
    if sum(1 for n in good if n) < MIN_FAVOURABLE:
        raise DrawError(f"moins de {MIN_FAVOURABLE} années ont une séance en SA ≥ 1")
    rng = random.Random(seed)
    while True:
        drawn = pl.concat([f[rng.randrange(f.height)] for f in by_year])
        if drawn.filter(pl.col("sa_d1") >= FAVOURABLE_SA).height >= MIN_FAVOURABLE:
            return drawn


def write_sessions(data_root: Path, table: LabTable, seed: int = SEED) -> Path:
    """Draw and write the list. An existing file is never replaced: labels depend on it."""
    path = data_root / SESSIONS_FILE
    if path.exists():
        raise DrawError(f"{path} existe déjà : les étiquettes en dépendent, il n'est pas remplacé")
    years = range(table.start.year, table.end.year + 1)
    drawn = draw_sessions(table.sessions(), years, seed)
    document = {
        "seed": seed,
        "rule": f"une séance par an, dont au moins {MIN_FAVOURABLE} à SA ≥ 1 à D-1",
        "dataset": {
            "file": table.path.name,
            "version": table.manifest["version"],
            "content_hash": table.manifest["strategy"]["content_hash"],
        },
        "sessions": [
            {"session": d.isoformat(), "sa_d1": sa, "candidates": n}
            for d, sa, n in drawn.select("session", "sa_d1", "candidates").iter_rows()
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(document, indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return path


def draw_extra(
    sessions: pl.DataFrame,
    reviewed: Sequence[tuple[date, float | None]],
    years: Sequence[int],
    seed: int = EXTRA_SEED,
) -> pl.DataFrame:
    """One more session per year (`sessions`: session, sa_d1, candidates), whose SA differs
    from that of every session already reviewed that year (D86)."""
    ordered = sessions.sort("session")
    rng = random.Random(seed)
    out: list[pl.DataFrame] = []
    for year in years:
        known = [(d, sa) for d, sa in reviewed if d.year == year]
        taken = [sa for _, sa in known]
        pool = ordered.filter(
            (pl.col("session").dt.year() == year)
            & ~pl.col("session").is_in([d for d, _ in known])
            & pl.col("sa_d1").is_not_null()
            & ~pl.col("sa_d1").is_in([sa for sa in taken if sa is not None])
        )
        if pool.height == 0:
            raise DrawError(f"{year} : aucune séance d'un SA autre que celui des séances revues")
        out.append(pool[rng.randrange(pool.height)])
    return pl.concat(out)


def write_extra_sessions(
    data_root: Path, table: LabTable, years: Sequence[int], decision: str, seed: int = EXTRA_SEED
) -> Path:
    """Append one draw to the extra list; a decision already drawn is refused (the labels
    depend on it), and the first list is never touched."""
    path = data_root / EXTRA_FILE
    draws = _draws(path)
    if any(d.get("decision") == decision for d in draws):
        raise DrawError(f"{decision} : séances déjà tirées dans {path}, rien n'est remplacé")
    if not (data_root / SESSIONS_FILE).is_file():
        raise DrawError("aucune séance tirée : lancez d'abord `noam lab sessions`")
    sa = dict(table.sessions().select("session", "sa_d1").iter_rows())
    reviewed = [(d, sa.get(d)) for d in reviewed_sessions(data_root)]
    drawn = draw_extra(table.sessions(), reviewed, years, seed)
    draws.append(
        {
            "decision": decision,
            "seed": seed,
            "rule": "une séance par année demandée, d'un SA autre que celui des séances revues "
            "cette année-là",
            "dataset": {
                "file": table.path.name,
                "version": table.manifest["version"],
                "content_hash": table.manifest["strategy"]["content_hash"],
            },
            "sessions": [
                {"session": d.isoformat(), "sa_d1": v, "candidates": n}
                for d, v, n in drawn.select("session", "sa_d1", "candidates").iter_rows()
            ],
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"draws": draws}, indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    return path


def _draws(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    document = cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    return cast(list[dict[str, Any]], document.get("draws", []))


def reviewed_sessions(data_root: Path) -> list[date]:
    """The sessions to label: the first draw, then the later ones (D86)."""
    path = data_root / SESSIONS_FILE
    if not path.is_file():
        return []
    document = cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
    found = {date.fromisoformat(x["session"]) for x in document["sessions"]}
    for draw in _draws(data_root / EXTRA_FILE):
        found |= {date.fromisoformat(x["session"]) for x in draw["sessions"]}
    return sorted(found)


# --- charts ---------------------------------------------------------------------------------


def review_charts(
    table: LabTable,
    store: Path,
    strategies_root: Path,
    calendar: TradingCalendar,
    session: date,
    pivot: str = "pivot5",
) -> dict[str, Any]:
    """Every candidate of the session, by ticker. `store`: folder of the feature store."""
    rows = table.rows.filter(pl.col("session") == session)
    d1 = calendar.previous_session(session)
    ids = rows.get_column("instrument_id").to_list()
    first = calendar.session_offset(d1, -BARS - max(AVERAGES))
    daily = store_rows(store, ids, first, d1).with_columns(
        [pl.col("close").rolling_mean(n).over("instrument_id").alias(f"ma{n}") for n in AVERAGES]
    )
    # the pivot of the table is at the scale of D: the charts are put at the same one
    today = store_rows(store, ids, session, session).select("instrument_id", "adj_factor")
    factors: dict[str, float] = dict(today.iter_rows())
    groups = [c["name"] for c in table.dictionary if c["group"] in MEASURE_GROUPS]
    earlier = _earlier_base(store, strategies_root, ids, calendar, d1)
    items: list[dict[str, Any]] = []
    for r in rows.iter_rows(named=True):
        iid = str(r["instrument_id"])
        mine = daily.filter(pl.col("instrument_id") == iid).tail(BARS)
        factor = factors.get(iid) or float(mine.item(-1, "adj_factor"))
        mine = mine.with_columns(pl.col(f"ma{n}") / factor for n in AVERAGES)
        verdicts = [_v2_base(int(r["base_len"] or 0))]
        if iid in earlier:
            verdicts.append(earlier[iid])
        items.append(
            {
                "instrument_id": iid,
                "ticker": r["ticker"],
                "session": session,
                "daily": daily_bars(mine, factor, [f"ma{n}" for n in AVERAGES]),
                "pivot": r[pivot],
                "measures": {k: r[k] for k in groups},
                "verdicts": verdicts,
            }
        )
    return {"session": session, "items": items}


def _v2_base(length: int) -> dict[str, Any]:
    verdict = "TRUE" if length > 0 else "FALSE"
    check = {
        "id": "CON-001",
        "label": "Base",
        "verdict": verdict,
        "value": length,
        "unit": "séances",
    }
    return {"key": "v2_base", "label": "Base de la V2", "verdict": verdict, "checks": [check]}


def _earlier_base(
    store: Path,
    strategies_root: Path,
    ids: Sequence[str],
    calendar: TradingCalendar,
    d1: date,
) -> dict[str, dict[str, Any]]:
    """Verdict of the base of `noam_breakout_long`, as its file reads today (0.7.1)."""
    loaded = load_strategy(strategies_root / EARLIER)
    if loaded.strategy is None:
        return {}
    rules = [
        scans.Rule(c.id or "", c.when, "daily", c.label or c.id or "")
        for stage in loaded.strategy.funnel.stages
        if isinstance(stage, s.FilterStage) and stage.id in BASE_STAGES
        for c in stage.all
    ]
    if not rules:
        return {}
    explainer = Explainer(rules)
    frame = store_rows(store, ids, calendar.session_offset(d1, -300), d1)
    evaluated = explainer.evaluate(with_percentiles(store, frame), None)
    version = loaded.strategy.meta.version
    out: dict[str, dict[str, Any]] = {}
    for iid in ids:
        one = evaluated.filter(pl.col("instrument_id") == iid)
        checks = [_check(explainer.explain(one, rule, d1)) for rule in rules]
        verdicts = {c["verdict"] for c in checks}
        out[iid] = {
            "key": f"v{version}",
            "label": f"Version {version}",
            "verdict": next((v for v in ("FALSE", "UNKNOWN") if v in verdicts), "TRUE"),
            "checks": checks,
        }
    return out


def with_percentiles(store: Path, frame: pl.DataFrame) -> pl.DataFrame:
    """`frame` with the stored percentiles, the columns prepared rows carry."""
    buckets = sorted({bucket_of(i) for i in frame.get_column(lib.GROUP).unique().to_list()})
    keys = ["session", "instrument_id"]
    pct = pl.concat(
        [
            pl.scan_parquet(store / "pct" / f"bucket={b:02d}.parquet")
            .join(frame.lazy().select(keys), on=keys, how="semi")
            .collect()
            for b in buckets
        ]
    )
    return frame.join(pct, on=keys, how="left").sort(lib.GROUP, lib.SESSION)


def _check(result: RuleResult) -> dict[str, Any]:
    value, unit = _value(result.pieces)
    return {
        "id": result.rule.id,
        "label": result.rule.label,
        "verdict": VERDICT.get(result.status, "UNKNOWN"),
        "value": None if value is None else round(value, 3),
        "unit": unit,
    }


def _value(pieces: Sequence[PieceResult]) -> tuple[float | None, str | None]:
    """The number to show: `x` of « x >= 5 », or x / y of « x <= 0.75 * y » (the largest one
    when the rule has several pieces)."""
    ratios: list[float] = []
    for p in pieces:
        if len(p.values) != 2:
            return None, None
        (left, x), (right, y) = p.values
        match = re.match(r"([0-9.]+) \* ", right)
        if match is None:
            return x, "séances" if left.startswith("base_len") else None
        if x is None or not y:
            return None, "rapport"
        ratios.append(x / y * float(match.group(1)))
    return (max(ratios), "rapport") if ratios else (None, None)
