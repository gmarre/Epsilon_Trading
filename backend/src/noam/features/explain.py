"""Explain a rule on one row: each elementary condition with its status and operand values
(EXE-007), and compare a scan with a TC2000 export (parity harness).

A rule is split on its top-level AND; a chained comparison `a > b > c` gives `a > b` and
`b > c`. Each piece is evaluated with the values of its operands at the scale of the
evaluated session.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl

from noam.features import scans
from noam.features.evaluate import evaluate
from noam.features.expr.compiler import Program, Space, compile_expression
from noam.features.expr.syntax import Binary, Compare, Node, parse, to_text

STATUS = {True: "VRAI", False: "FAUX", None: "INCONNU"}


@dataclass(frozen=True)
class Piece:
    text: str
    operands: tuple[str, ...]  # texts of numeric operands ("" for a bare condition)


def pieces(expr: str) -> list[Piece]:
    """Elementary conditions of an expression (split on top-level AND and on chains)."""
    out: list[Piece] = []

    def walk(node: Node) -> None:
        if isinstance(node, Binary) and node.op == "AND":
            walk(node.left)
            walk(node.right)
        elif isinstance(node, Compare):
            for op, a, b in zip(node.ops, node.operands, node.operands[1:], strict=False):
                left, right = to_text(a), to_text(b)
                out.append(Piece(f"{left} {op} {right}", (left, right)))
        else:
            out.append(Piece(to_text(node), ()))

    walk(parse(expr))
    return out


@dataclass(frozen=True)
class PieceResult:
    text: str
    status: str
    values: tuple[tuple[str, float | None], ...]


@dataclass(frozen=True)
class RuleResult:
    rule: scans.Rule
    session: date  # row evaluated
    status: str
    pieces: tuple[PieceResult, ...]


@dataclass
class Explainer:
    """Compiles the pieces of a set of rules once; evaluates them on prepared frames."""

    rules: Sequence[scans.Rule]
    programs: dict[str, Program] = field(default_factory=lambda: dict[str, Program]())
    layout: dict[str, list[tuple[str, Piece]]] = field(
        default_factory=lambda: dict[str, list[tuple[str, Piece]]]()
    )

    def __post_init__(self) -> None:
        for rule in self.rules:
            self.programs[_key(rule.id, "", rule.expr)] = compile_expression(
                rule.expr, rule.space, want="bool"
            )
            entries: list[tuple[str, Piece]] = []
            for piece in pieces(rule.expr):
                key = _key(rule.id, "piece", piece.text)
                self.programs[key] = compile_expression(piece.text, rule.space)
                for operand in piece.operands:
                    self.programs.setdefault(
                        _key("", rule.space, operand), compile_expression(operand, rule.space)
                    )
                entries.append((key, piece))
            self.layout[rule.id] = entries

    def evaluate(
        self, frame: pl.DataFrame, references: Mapping[str, pl.DataFrame] | None
    ) -> pl.DataFrame:
        return evaluate(frame, self.programs, references)

    def explain(self, evaluated: pl.DataFrame, rule: scans.Rule, session: date) -> RuleResult:
        """Explain a rule on the row of `session` of a single instrument's evaluated frame."""
        rows = evaluated.filter(pl.col("session") == session)
        if rows.height != 1:
            return RuleResult(rule, session, STATUS[None], ())
        row = rows.row(0, named=True)
        results: list[PieceResult] = []
        for key, piece in self.layout[rule.id]:
            values = tuple(
                (operand, _number(row[_key("", rule.space, operand)])) for operand in piece.operands
            )
            results.append(PieceResult(piece.text, STATUS[_bool(row[key])], values))
        status = STATUS[_bool(row[_key(rule.id, "", rule.expr)])]
        return RuleResult(rule, session, status, tuple(results))


def _key(rule_id: str, kind: str, text: str) -> str:
    return f"{rule_id}|{kind}|{text}"


def _bool(value: object) -> bool | None:
    return None if value is None else bool(value)


def _number(value: object) -> float | None:
    if value is None or isinstance(value, bool):
        return None if value is None else float(value)
    return float(value)  # type: ignore[arg-type]


def render(result: RuleResult, *, failing_only: bool = False) -> list[str]:
    head = f"{result.rule.id} {result.rule.label} — {result.status} (ligne du {result.session})"
    lines = [head]
    for piece in result.pieces:
        if failing_only and piece.status == "VRAI":
            continue
        shown = ", ".join(f"{name} = {_fmt(value)}" for name, value in piece.values)
        lines.append(f"    {piece.status:<7} {piece.text}" + (f"   [{shown}]" if shown else ""))
    return lines


def _fmt(value: float | None) -> str:
    if value is None:
        return "inconnu"
    if abs(value) >= 1e6:
        return f"{value:,.0f}".replace(",", " ")
    return f"{value:.4g}" if abs(value) < 1000 else f"{value:.2f}"


# --- TC2000 parity --------------------------------------------------------------------------

_SYMBOL_HEADERS = ("symbol", "ticker", "sym", "symbole")


def read_export(text: str) -> list[str]:
    """Symbols of a TC2000 export: a CSV with a Symbol column, or one symbol per line."""
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    dialect_chars = [c for c in (",", ";", "\t") if c in lines[0]]
    if dialect_chars:
        reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=dialect_chars[0])
        header = [h.strip().lower() for h in next(reader)]
        column = next((header.index(h) for h in _SYMBOL_HEADERS if h in header), None)
        if column is None:
            raise ValueError(
                f"export TC2000 : aucune colonne {', '.join(_SYMBOL_HEADERS)} dans l'en-tête"
            )
        symbols = [row[column].strip() for row in reader if len(row) > column]
    else:
        symbols = [line.strip() for line in lines]
    return sorted({s.upper() for s in symbols if s and not s.startswith("#")})


def normalise(symbol: str) -> str:
    """Matching key of a symbol: share classes are written BRK.B, BRK/B or BRK-B."""
    return re.sub(r"[^A-Z0-9]", "", symbol.upper())


@dataclass(frozen=True)
class ParityReport:
    scan: str
    session: date
    common: tuple[str, ...]
    ours_only: tuple[str, ...]
    theirs_only: tuple[str, ...]
    unknown: tuple[str, ...]  # TC2000 symbols without an instrument on that session
    details: dict[str, list[str]]  # ticker -> explanation lines


def scan_rules(scan: str) -> tuple[scans.Rule, ...]:
    """Rules whose conjunction defines a scan of the catalogue (SCN-002 = union of W01-W06)."""
    weekly = {r.id: r for r in scans.WEEKLY}
    if scan == scans.BASE.id:
        return (scans.BASE,)
    if scan in weekly:
        return (scans.BASE, weekly[scan])
    if scan == "SCN-002":
        return (scans.BASE, *scans.WEEKLY)
    if scan == scans.GAP.id:
        return (scans.GAP,)
    if scan == scans.POWER.id:
        return (scans.POWER,)
    raise ValueError(f"scan inconnu : {scan} (SCN-001, SCN-002, SC-W01…SC-W06, SCN-003, SCN-004)")


def scan_space(scan: str) -> Space:
    return "open" if scan == scans.GAP.id else "daily"


def selected(evaluated: pl.DataFrame, explainer: Explainer, scan: str) -> pl.Expr:
    """Selection of a scan on evaluated rows (the in_universe column is required)."""
    rules = scan_rules(scan)

    def column(rule: scans.Rule) -> pl.Expr:
        return pl.col(_key(rule.id, "", rule.expr)).fill_null(False)

    member = pl.col("in_universe")
    if scan == "SCN-002":
        weekly = pl.any_horizontal([column(r) for r in scans.WEEKLY])
        return member & column(scans.BASE) & weekly
    return member & pl.all_horizontal([column(r) for r in rules])


def parity(
    evaluated: pl.DataFrame,
    explainer: Explainer,
    scan: str,
    session: date,
    theirs: Iterable[str],
) -> ParityReport:
    """Compare our scan on the row `session` with a list of TC2000 symbols.

    `evaluated` holds, for the row `session`, one row per instrument with `ticker`,
    `in_universe` and the columns of `explainer`.
    """
    day = evaluated.filter(pl.col("session") == session).with_columns(
        selected(evaluated, explainer, scan).alias("__selected")
    )
    by_key = {normalise(t): t for t in day.get_column("ticker").to_list()}
    ours = set(day.filter(pl.col("__selected")).get_column("ticker").to_list())
    their_tickers: set[str] = set()
    unknown: list[str] = []
    for symbol in theirs:
        ticker = by_key.get(normalise(symbol))
        if ticker is None:
            unknown.append(symbol)
        else:
            their_tickers.add(ticker)
    details: dict[str, list[str]] = {}
    for ticker in sorted(ours ^ their_tickers):
        rows = day.filter(pl.col("ticker") == ticker)
        lines: list[str] = []
        if not rows.get_column("in_universe")[0]:
            lines.append("hors univers MAR-001 ce jour-là")
        for rule in scan_rules(scan):
            result = explainer.explain(rows, rule, session)
            if result.status != "VRAI" or ticker in ours:
                lines += render(result, failing_only=ticker not in ours)
        details[ticker] = lines
    return ParityReport(
        scan=scan,
        session=session,
        common=tuple(sorted(ours & their_tickers)),
        ours_only=tuple(sorted(ours - their_tickers)),
        theirs_only=tuple(sorted(their_tickers - ours)),
        unknown=tuple(sorted(unknown)),
        details=details,
    )


def render_parity(report: ParityReport) -> str:
    out = [
        f"Parité {report.scan} au {report.session} :",
        f"  en commun          : {len(report.common)}",
        f"  seulement chez nous : {len(report.ours_only)}",
        f"  seulement TC2000    : {len(report.theirs_only)}",
        f"  symboles TC2000 sans instrument ce jour-là : {len(report.unknown)}",
    ]
    if report.common:
        out.append("En commun : " + ", ".join(report.common))
    for title, tickers in (
        ("Seulement chez nous", report.ours_only),
        ("Seulement chez TC2000", report.theirs_only),
    ):
        if tickers:
            out.append(f"{title} :")
            for ticker in tickers:
                out.append(f"  {ticker}")
                out += [f"    {line}" for line in report.details.get(ticker, [])]
    if report.unknown:
        out.append("Symboles TC2000 inconnus : " + ", ".join(report.unknown))
    return "\n".join(out)


def read_export_file(path: Path) -> list[str]:
    return read_export(path.read_text(encoding="utf-8-sig", errors="replace"))
