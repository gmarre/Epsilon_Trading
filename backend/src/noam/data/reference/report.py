"""Text report of the reference build: universe per year, exclusions, splits, manual checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl

from noam.data.reference.build import BuildResult, daily_adj_partition, reference_dir, universe
from noam.data.reference.splits import adjustment_faults

EXCLUSION_LABELS = {
    "place": "place",
    "type_autre": "ETF, warrant…",
    "type_inconnu": "sans type",
    "test": "test",
    "when_issued": "when-issued",
    "spac": "SPAC",
    "saut_split": "saut type split",
}


def render_build_report(result: BuildResult) -> str:
    lines = [
        "Univers MAR-001 / D13 par année (titres par séance : min / médiane / max)",
        "",
        f"{'Année':<6} {'Séances':>7} {'Titres par séance':>21} {'Instruments':>11} "
        f"{'SPAC exclus':>11} {'dont séances':>12} {'Non attribuées':>14} {'Bascule ?':>9}",
    ]
    for s in result.years:
        span = f"{s.members_min:,} / {s.members_median:,.0f} / {s.members_max:,}"
        lines.append(
            f"{s.year:<6} {s.sessions:>7} {span:>21} {s.instruments:>11,} "
            f"{s.excluded.get('spac', 0):>11,} {s.spac_instrument_sessions:>12,} "
            f"{s.unattributed_rows:>14,} {s.switch_unknown_rows:>9,}"
        )
    lines += [
        "",
        "Instruments exclus par motif (distincts sur l'année ; un instrument peut cumuler) :",
        f"{'Année':<6} " + " ".join(f"{v:>14}" for v in EXCLUSION_LABELS.values()),
    ]
    for s in result.years:
        lines.append(
            f"{s.year:<6} " + " ".join(f"{s.excluded.get(k, 0):>14,}" for k in EXCLUSION_LABELS)
        )
    lines += [
        "",
        f"Instruments : {result.instruments:,} ; avec plusieurs symboles : "
        f"{result.multi_ticker_instruments:,} ; symboles réutilisés par plusieurs instruments : "
        f"{result.reused_tickers:,}.",
        "Anomalies transitoires des instantanés lissées : "
        + ", ".join(f"{k} {v:,} lignes" for k, v in result.smoothed.items()),
        "Splits : " + ", ".join(f"{k} {v:,}" for k, v in sorted(result.splits_status.items())),
    ]
    shifted = result.shifted_splits
    if shifted is not None and shifted.height:
        lines.append(f"Splits validés à quelques séances de la date Massive : {shifted.height}")
        for r in shifted.sort("execution_date").iter_rows(named=True):
            lines.append(
                f"  {r['ticker']:<8} {r['execution_date']} ratio {r['ratio']:.4g} ; "
                f"appliqué le {r['session']} ({r['offset']:+d} séances)"
            )
    lines += _successor_lines(result.successors)
    lines += _jump_lines(result.split_jumps, result.split_jump_sessions)
    rejected = result.rejected_splits
    if rejected is not None and rejected.height:
        lines.append(
            f"Splits rejetés (prix bruts contraires, aucun saut à ±15 séances) : {rejected.height}"
        )
        for r in rejected.sort("execution_date").iter_rows(named=True):
            ratio = r["price_ratio"]
            observed = "inconnue" if ratio is None else f"{ratio:.4g}"
            lines.append(
                f"  {r['ticker']:<8} {r['execution_date']} ratio {r['ratio']:.4g} ; "
                f"clôture veille / ouverture {observed}"
            )
    return "\n".join(lines)


def _jump_lines(found: pl.DataFrame | None, exclusion_sessions: int) -> list[str]:
    if found is None:
        return []
    seen = found.filter(pl.col("in_universe") | (pl.col("excluded_sessions") > 0))
    lines = [
        "Sauts de type split sans split validé à ±2 séances (clôture / veille à 2 % d'un ratio "
        "2, 3, 4, 5, 10 ou inverse, volume dans le rapport inverse), titres de l'univers :",
        f"{'Année':<6} {'Hausses':>8} {'Baisses':>8}",
    ]
    per_year = (
        seen.group_by(pl.col("session").dt.year().alias("year"))
        .agg(
            up=(pl.col("direction") == "up").sum(),
            down=(pl.col("direction") == "down").sum(),
        )
        .sort("year")
    )
    for year, up, down in per_year.iter_rows():
        lines.append(f"{year:<6} {up:>8,} {down:>8,}")
    rises = seen.filter(pl.col("direction") == "up").sort("session")
    lines.append(
        f"Hausses : titre exclu de l'univers et de l'entonnoir pendant la séance du saut et les "
        f"{exclusion_sessions} suivantes ({rises.height}) :"
    )
    for r in rises.iter_rows(named=True):
        lines.append(
            f"  {r['ticker']:<8} {r['session']} x{r['price_ratio']:.3f} (ratio {r['k']:g}), "
            f"volume x{r['volume_ratio']:.2f} ; {r['excluded_sessions']} séances exclues"
        )
    falls = seen.filter(pl.col("direction") == "down").sort("session")
    lines.append(f"Baisses (signalées seulement) : {falls.height}")
    for r in falls.iter_rows(named=True):
        lines.append(
            f"  {r['ticker']:<8} {r['session']} x{r['price_ratio']:.3f} (ratio 1/{1 / r['k']:g}), "
            f"volume x{r['volume_ratio']:.2f}"
        )
    return lines


DECISION_LABELS = {
    "linked_continuous": "reliés (prix continu)",
    "linked_split": "reliés (saut expliqué par un split)",
    "bankruptcy_filing": "bloqués : faillite (8-K item 1.03)",
    "type_change": "bloqués : type changé",
    "otc": "bloqués : hors bourse",
    "reorganized_name": "bloqués : nom « réorganisé »",
    "name_change": "bloqués : nom et CIK changés",
    "price_jump": "non reliés : saut de prix",
    "price_unknown": "non reliés : prix inconnu",
}


def _successor_lines(decisions: pl.DataFrame | None, examples: int = 10) -> list[str]:
    if decisions is None:
        return []
    equity = decisions.filter(pl.col("decision") != "not_equity")
    counts = dict(equity.group_by("decision").len().iter_rows())
    lines = [
        f"Titres successeurs sous le même symbole (actions des deux côtés) : {equity.height}",
        *[f"  {label} : {counts.get(key, 0)}" for key, label in DECISION_LABELS.items()],
    ]
    linked = equity.filter(pl.col("decision").str.starts_with("linked")).sort("first_session_b")
    if linked.height:
        step = max(linked.height // examples, 1)
        lines.append(f"  {min(examples, linked.height)} exemples reliés :")
        for r in linked.gather_every(step).head(examples).iter_rows(named=True):
            lines.append(
                f"    {r['first_session_b']} {r['ticker']:<6} {r['name_a']} -> {r['name_b']} "
                f"(clôture / ouverture {r['jump']:.3f})"
            )
    return lines


@dataclass(frozen=True)
class Check:
    label: str
    ok: bool
    detail: str


def _member(data_root: Path, ticker: str, session: date) -> dict[str, str] | None:
    rows = universe(data_root, session).filter(pl.col("ticker") == ticker)
    return rows.row(0, named=True) if rows.height else None  # type: ignore[return-value]


def manual_checks(data_root: Path) -> list[Check]:
    """The 10 manual checks of P1-03 on the real base."""
    early, late = date(2018, 6, 1), date(2026, 12, 11)
    checks: list[Check] = []
    for ticker in ("AAPL", "MSFT", "NVDA", "AMZN", "GOOGL"):
        a, b = _member(data_root, ticker, early), _member(data_root, ticker, late)
        ok = a is not None and b is not None and a["instrument_id"] == b["instrument_id"]
        detail = f"{a and a['instrument_id']} ({early}), {b and b['instrument_id']} ({late})"
        checks.append(Check(f"Grande capitalisation {ticker}", ok, detail))
    for ticker in ("TSM", "BABA"):
        a, b = _member(data_root, ticker, early), _member(data_root, ticker, late)
        ok = all(x is not None and x["security_class"] == "adr" for x in (a, b))
        checks.append(
            Check(f"ADR {ticker}", ok, f"{a and a['security_class']} / {b and b['security_class']}")
        )
    a, b = _member(data_root, "CELG", early), _member(data_root, "CELG", date(2020, 6, 1))
    checks.append(
        Check(
            "Radié CELG (dernière séance 2019-11-20)",
            a is not None and b is None,
            f"2018-06-01 : {'présent' if a else 'absent'}, "
            f"2020-06-01 : {'présent' if b else 'absent'}",
        )
    )
    fb, meta = (
        _member(data_root, "FB", date(2019, 6, 3)),
        _member(data_root, "META", date(2022, 6, 9)),
    )
    checks.append(
        Check(
            "Symbole changé FB → META",
            fb is not None and meta is not None and fb["instrument_id"] == meta["instrument_id"],
            f"{fb and fb['instrument_id']} → {meta and meta['instrument_id']}",
        )
    )
    spy = [_member(data_root, "SPY", d) for d in (early, late)]
    checks.append(
        Check("ETF exclu SPY", spy == [None, None], "absent" if spy == [None, None] else "présent")
    )
    return checks


SPLIT_CASES = (
    ("AAPL", date(2020, 8, 28), date(2020, 8, 31), "4:1"),
    ("TSLA", date(2022, 8, 24), date(2022, 8, 25), "3:1"),
    ("NVDA", date(2024, 6, 7), date(2024, 6, 10), "10:1"),
    ("IBO", date(2026, 9, 22), date(2026, 9, 23), "1:12,62 (regroupement)"),
)


def split_continuity(data_root: Path) -> list[Check]:
    checks: list[Check] = []
    for ticker, before, after, label in SPLIT_CASES:
        rows = (
            pl.read_parquet(daily_adj_partition(data_root, after.year))
            .filter((pl.col("ticker") == ticker) & pl.col("session").is_in([before, after]))
            .sort("session")
        )
        if before.year != after.year or rows.height != 2:
            checks.append(Check(f"Split {ticker} {label}", False, f"{rows.height} lignes"))
            continue
        (adj0, raw0), (adj1, raw1) = rows.select("close", "close_raw").rows()
        ok = 0.8 < adj0 / adj1 < 1.25
        checks.append(
            Check(
                f"Split {ticker} {label}",
                ok,
                f"clôtures brutes {raw0:g} → {raw1:g} ; ajustées {adj0:.2f} → {adj1:.2f}",
            )
        )
    return checks


def adjustment_consistency(data_root: Path, years: list[int]) -> tuple[Check, pl.DataFrame]:
    """Adjusted / raw ratio changes only at applied split sessions (permanent check)."""
    parts = [daily_adj_partition(data_root, y) for y in years]
    adj = pl.concat(
        [
            pl.read_parquet(
                p, columns=["instrument_id", "session", "close", "close_raw", "adj_factor"]
            )
            for p in parts
            if p.is_file()
        ]
    )
    checked = pl.read_parquet(reference_dir(data_root) / "splits.parquet")
    faults = adjustment_faults(adj, checked)
    instruments = faults["instrument_id"].n_unique()
    by_kind = ", ".join(f"{k} {n}" for k, n in faults.group_by("kind").len().sort("kind").rows())
    detail = (
        f"{adj['instrument_id'].n_unique():,} instruments contrôlés, {instruments} en défaut"
        + (f" ({by_kind})" if by_kind else "")
    )
    return Check(
        "Rapport ajusté / brut constant hors splits appliqués", instruments == 0, detail
    ), faults


def render_checks(checks: list[Check]) -> str:
    return "\n".join(f"  [{'OK' if c.ok else 'ÉCHEC'}] {c.label} : {c.detail}" for c in checks)
