"""Compile expression trees into Polars expressions (STRATEGY_TEMPLATE section 4).

**Scale of the day t (ADR 0009).** Prices are read in the split-adjusted space of
`daily_adj`. Each compiled value carries its scale as exponents of adjustment factors:
a price of the instrument is `{adj_factor: -1}` (adjusted / F(t) gives the level at t), a
volume `{adj_factor: +1}`, C x V `{}`. Time-series operations (shift, windows) run in the
adjusted space, where a series is continuous across splits. Values of the same scale are
compared or added as they are (the factor cancels out); otherwise both sides are first
brought to the scale of the evaluated session t, e.g. `C > 5` compares C(t) as quoted at t.
A time-series function over a value already brought to t (such as `count(C > 5, 10)`) would
mix scales across a split: it is refused.

**Three-valued logic.** A missing input gives null, read as UNKNOWN; AND and OR follow
Kleene logic (FALSE AND UNKNOWN = FALSE).

**Ties.** Comparisons use a relative tolerance of 1e-9, so that values equal on paper stay
equal after floating-point rounding (SPEC V24: EXT50 = 5.0 must fail `< 5`).

**Spaces.** `daily` evaluates on the last closed session. `open` is the same row plus the
official open of the next session (`gap_pct`): it is reserved to stages run at 09:30
(SCN-003). `intraday` (entry filters) reads intraday fields and the daily values frozen at
D-1; intraday names are refused in the other spaces (no look-ahead).
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import get_close_matches
from typing import Literal

import polars as pl

from noam.features import library as lib
from noam.features.expr.syntax import (
    Binary,
    Call,
    Compare,
    ExpressionError,
    Name,
    Node,
    Number,
    Unary,
    parse,
    to_text,
)

Space = Literal["daily", "open", "intraday"]
Kind = Literal["num", "bool"]
SPACES: tuple[Space, ...] = ("daily", "open", "intraday")

TOLERANCE = 1e-9
# VIX: regime conditions (STRATEGY_TEMPLATE section 2); wired into evaluation by P1-08.
REFERENCE_SYMBOLS = ("SPY", "QQQ", "IWM", "VIX")
BENCHMARK = "SPY"  # RSL, RS25 (D27, MOM-001)

PRICE_FIELDS = {"O": lib.OPEN, "H": lib.HIGH, "L": lib.LOW, "C": lib.CLOSE}
VOLUME_FIELDS = {"V": lib.VOLUME, "V_RTH": lib.VOLUME_RTH}
FIELDS = PRICE_FIELDS | VOLUME_FIELDS

# Intraday space (STRATEGY_TEMPLATE section 4): entry filters only.
INTRADAY_NAMES = {
    "PRICE",
    "VWAP",
    "RVOL_DAY",
    "OR_HIGH",
    "OR_LOW",
    "LOD",
    "HOD",
    "MINUTES_SINCE_OPEN",
    "GAP_PCT",
    "STOP",
    "ATR_D1",
    "ADR_D1",
    "PIVOT",
}
OPEN_NAMES = {"GAP_PCT"}  # known at 09:30 from the official open

# Indicators defined from other names (STRATEGY_TEMPLATE section 4, SPEC section 2).
MACROS: dict[str, str] = {
    "MOM": "(C - C21) / C21 + (C - C63) / C63 + (C - C126) / C126",
    "RSL": f"C / {BENCHMARK}.C",
    "MOM_RATING": "rank_pct(MOM)",  # MOM-002: rating_metric = percentile(MOM)
}
PATTERN_MACROS: list[tuple[re.Pattern[str], Callable[[int], str]]] = [
    (re.compile(r"PERF(\d+)"), lambda n: f"100 * (C / C{n} - 1)"),
    (re.compile(r"RS(\d+)"), lambda n: f"100 * (RSL / ref(RSL, {n}) - 1)"),
    (
        re.compile(r"EXT(\d+)"),
        lambda n: f"((C - AVGC{n}) / AVGC{n} * 100) / ((ATR14 / C) * 100)",  # DEC 01
    ),
    (re.compile(r"DVOL(\d+)"), lambda n: f"sma(C * V, {n})"),
]
UNKNOWN_NAMES = {"QG_SCORE"}  # P2: unknown until the fundamentals exist
# D69: market cap = shares of the last EDGAR filing known at t x close of t (split-safe)
MARKET_CAP = "MKT_CAP"

_FIELD = re.compile(r"(V_RTH|O|H|L|C|V)(\d*)")
_WINDOW = re.compile(r"(XAVG|AVG|MAX|MIN)(V_RTH|O|H|L|C|V)(\d+)")
_PARAM = re.compile(r"(ATR|ADR|RSI|NR)(\d+)")

TIME_SERIES = {"sma", "ema", "ref", "max", "min", "slope", "count"}
BASE_FUNCS = {"base_high", "base_low", "base_len", "base_impulse", "base_updown"}
# value of an expression over the base, or at the last session before it (D81)
BASE_VALUE_FUNCS = {"base_mean", "base_before"}
HORIZONTAL = {"least", "greatest"}  # smallest or largest of values of the same session
FUNCTIONS = (
    TIME_SERIES
    | BASE_FUNCS
    | BASE_VALUE_FUNCS
    | HORIZONTAL
    | {"rank_pct", "bear_div", "rising_pivots", "known", "abs"}
)
BASE_DEFAULTS = (20.0, 15.0)  # CON-001: impulse_window, impulse_return_min (%)

Scale = tuple[tuple[str, int], ...]


@dataclass(frozen=True)
class Value:
    """A compiled sub-expression: Polars expression in the adjusted space and its scale."""

    expr: pl.Expr
    kind: Kind
    scale: Scale = ()
    at_t: bool = False  # brought to the scale of t: no time-series operation allowed on it
    constant: bool = False


@dataclass(frozen=True)
class RankStage:
    arg_column: str
    pct_column: str
    arg: pl.Expr


@dataclass
class Program:
    """A compiled expression and the columns to materialise before it."""

    text: str
    canonical: str
    space: Space
    kind: Kind
    expr: pl.Expr  # final value, at the scale of t, to run with .over(instrument_id)
    references: dict[str, tuple[str, pl.Expr]] = field(
        default_factory=lambda: dict[str, tuple[str, pl.Expr]]()
    )
    ranks: list[RankStage] = field(default_factory=lambda: list[RankStage]())
    # split exponents of the value before it was brought to the scale of t: a value frozen
    # at D-1 is carried to the scale of D by (F(D) / F(D-1)) ** exponent (pass B)
    scale: Scale = ()
    # optional input columns read beyond the daily base (lib.SHARES for MKT_CAP)
    inputs: frozenset[str] = frozenset()


def _scale(items: dict[str, int]) -> Scale:
    return tuple(sorted((k, v) for k, v in items.items() if v != 0))


def to_t(value: Value) -> Value:
    """Bring a value to the scale of the evaluated session."""
    if not value.scale:
        return value
    expr = value.expr
    for factor, exponent in value.scale:
        for _ in range(abs(exponent)):
            expr = expr * pl.col(factor) if exponent > 0 else expr / pl.col(factor)
    return Value(expr, value.kind, (), at_t=True)


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:12]


class _Compiler:
    def __init__(
        self, text: str, space: Space, *, prefix: str = "", symbol: str | None = None
    ) -> None:
        self.text = text
        self.space: Space = space
        self.prefix = prefix  # "SPY." inside a reference series
        self.symbol = symbol
        self.references: dict[str, tuple[str, pl.Expr]] = {}
        self.ranks: list[RankStage] = []
        self.inputs: set[str] = set()

    # --- helpers ------------------------------------------------------------------------

    def fail(self, message: str, node: Node) -> ExpressionError:
        length = node.length if isinstance(node, Name | Call) else 1
        return ExpressionError(message, self.text, node.pos, length)

    def col(self, name: str) -> pl.Expr:
        return pl.col(name)

    # --- nodes --------------------------------------------------------------------------

    def compile(self, node: Node) -> Value:
        match node:
            case Number(value=v):
                return Value(pl.lit(v, dtype=pl.Float64), "num", constant=True)
            case Name():
                return self.name(node)
            case Call():
                return self.call(node)
            case Unary(op="NOT", operand=operand):
                value = self.compile(operand)
                self.require_bool(value, operand, "NOT")
                return Value(~value.expr, "bool", at_t=value.at_t)
            case Unary(operand=operand):
                value = self.number(self.compile(operand))
                return Value(-value.expr, "num", value.scale, value.at_t, value.constant)
            case Binary(op="AND" | "OR"):
                return self.logical(node)
            case Binary():
                return self.arithmetic(node)
            case Compare():
                return self.compare(node)

    def require_bool(self, value: Value, node: Node, op: str) -> None:
        if value.kind != "bool":
            raise self.fail(f"Condition attendue avec « {op} », valeur numérique trouvée.", node)

    def number(self, value: Value) -> Value:
        if value.kind == "bool":  # a boolean counts 1 or 0 in arithmetic
            return Value(value.expr.cast(pl.Float64), "num", (), value.at_t)
        return value

    def logical(self, node: Binary) -> Value:
        left, right = self.compile(node.left), self.compile(node.right)
        self.require_bool(left, node.left, node.op)
        self.require_bool(right, node.right, node.op)
        expr = left.expr & right.expr if node.op == "AND" else left.expr | right.expr
        return Value(expr, "bool", at_t=left.at_t or right.at_t)

    def unify(self, a: Value, b: Value) -> tuple[Value, Value]:
        if a.scale == b.scale:
            return a, b
        return to_t(a), to_t(b)

    def arithmetic(self, node: Binary) -> Value:
        a = self.number(self.compile(node.left))
        b = self.number(self.compile(node.right))
        constant = a.constant and b.constant
        if node.op in ("+", "-"):
            a, b = self.unify(a, b)
            expr = a.expr + b.expr if node.op == "+" else a.expr - b.expr
            return Value(expr, "num", a.scale, a.at_t or b.at_t, constant)
        sign = 1 if node.op == "*" else -1
        exponents = dict(a.scale)
        for factor, exponent in b.scale:
            exponents[factor] = exponents.get(factor, 0) + sign * exponent
        expr = a.expr * b.expr if node.op == "*" else a.expr / b.expr
        return Value(expr, "num", _scale(exponents), a.at_t or b.at_t, constant)

    def compare(self, node: Compare) -> Value:
        values = [self.number(self.compile(o)) for o in node.operands]
        terms: list[pl.Expr] = []
        at_t = False
        for op, a, b in zip(node.ops, values, values[1:], strict=False):
            a, b = self.unify(a, b)
            at_t = at_t or a.at_t or b.at_t
            terms.append(_tolerant(op, a.expr, b.expr))
        expr = terms[0]
        for term in terms[1:]:
            expr = expr & term
        return Value(expr, "bool", at_t=at_t)

    # --- names --------------------------------------------------------------------------

    def name(self, node: Name) -> Value:
        name = node.name
        if "." in name:
            return self.reference(node)
        if name in INTRADAY_NAMES:
            if self.space == "intraday" or (self.space == "open" and name in OPEN_NAMES):
                return self.intraday_name(name)
            raise self.fail(
                f"« {name} » est un champ intraday, interdit dans un étage {self.space} "
                "(fuite du futur). Il n'est permis que dans les filtres d'entrée.",
                node,
            )
        if self.space == "intraday":  # daily value frozen at D-1, checked in the daily space
            daily = _Compiler(self.text, "daily").compile(node)
            return Value(pl.col(f"D1.{name}"), daily.kind)
        if name in UNKNOWN_NAMES:
            return Value(pl.lit(None, dtype=pl.Float64), "num")
        if name == MARKET_CAP:
            if self.symbol is not None:
                raise self.fail(f"« {name} » : indisponible sur une série de référence.", node)
            self.inputs.add(lib.SHARES)
            # close x shares: price exponent -1 and shares exponent +1, so no scale
            return Value(self.col(lib.CLOSE) * pl.col(lib.SHARES), "num")
        macro = self.macro(name)
        if macro is not None:
            return self.expand(macro, node)
        if (m := _FIELD.fullmatch(name)) is not None:
            field_name, offset = m.group(1), int(m.group(2) or 0)
            return self.field(field_name, offset)
        if (m := _WINDOW.fullmatch(name)) is not None:
            kind, field_name, n = m.group(1), m.group(2), int(m.group(3))
            self.check_window(n, node)
            base = self.field(field_name, 0)
            op = {"AVG": lib.sma, "XAVG": lib.ema, "MAX": lib.rolling_max, "MIN": lib.rolling_min}
            return Value(op[kind](base.expr, n), "num", base.scale)
        if (m := _PARAM.fullmatch(name)) is not None:
            kind, n = m.group(1), int(m.group(2))
            self.check_window(n, node, minimum=2 if kind in ("NR", "RSI") else 1)
            if kind == "ATR":
                return Value(lib.atr(n), "num", _scale({lib.FACTOR: -1}))
            if kind == "ADR":
                return Value(lib.adr(n), "num")
            if kind == "RSI":
                return Value(lib.rsi(n), "num")
            return Value(lib.narrow_range(n), "bool")
        raise self.fail(self.unknown_message(name), node)

    def field(self, name: str, offset: int) -> Value:
        expr = lib.ref(self.col(FIELDS[name]), offset) if offset else self.col(FIELDS[name])
        exponent = -1 if name in PRICE_FIELDS else 1
        return Value(expr, "num", _scale({lib.FACTOR: exponent}))

    def macro(self, name: str) -> str | None:
        if name in MACROS:
            return MACROS[name]
        for pattern, build in PATTERN_MACROS:
            if (m := pattern.fullmatch(name)) is not None:
                return build(int(m.group(1)))
        return None

    def expand(self, source: str, node: Name) -> Value:
        try:
            return self.compile_text(source)
        except ExpressionError as exc:
            raise self.fail(f"« {node.name} » : {exc.message}", node) from None

    def compile_text(self, source: str) -> Value:
        inner = _Compiler(source, self.space, prefix=self.prefix, symbol=self.symbol)
        value = inner.compile(parse(source))
        self.references.update(inner.references)
        self.inputs |= inner.inputs
        for stage in inner.ranks:
            self.add_rank(stage)
        return value

    def intraday_name(self, name: str) -> Value:
        if name == "GAP_PCT" and self.space == "open":
            close = self.col(lib.CLOSE)
            return Value(100.0 * (pl.col(lib.NEXT_OPEN) / close - 1.0), "num")
        return Value(pl.col(name.lower()), "num")

    def reference(self, node: Name) -> Value:
        symbol, inner_name = node.name.split(".", 1)
        if self.symbol is not None:
            raise self.fail("Série de référence imbriquée dans une autre.", node)
        if symbol not in REFERENCE_SYMBOLS:
            known = ", ".join(REFERENCE_SYMBOLS)
            raise self.fail(f"Série de référence « {symbol} » inconnue ({known}).", node)
        if self.space == "intraday":
            return Value(pl.col(f"D1.{node.name}"), "num")
        inner = _Compiler(inner_name, "daily", symbol=symbol)
        try:
            value = inner.compile(Name(inner_name, 0, len(inner_name)))
        except ExpressionError as exc:
            raise self.fail(f"« {node.name} » : {exc.message}", node) from None
        if inner.ranks:
            raise self.fail(f"« {node.name} » : rang impossible sur une série de référence.", node)
        column = f"{symbol}.{inner_name}"
        factor = f"{symbol}.{lib.FACTOR}"
        self.references[column] = (symbol, value.expr)
        self.references[factor] = (symbol, pl.col(lib.FACTOR))
        scale = _scale({factor if k == lib.FACTOR else k: e for k, e in value.scale})
        return Value(pl.col(column), value.kind, scale)

    def check_window(self, n: int, node: Node, minimum: int = 1) -> None:
        if n < minimum:
            raise self.fail(f"Fenêtre de {n} séance(s) : au moins {minimum} attendue(s).", node)

    def unknown_message(self, name: str) -> str:
        known = [
            "O", "H", "L", "C", "V", "V_RTH", "AVGC50", "AVGV50", "XAVGC21", "MAXH252",
            "MINL20", "ATR14", "ADR20", "RSI14", "PERF126", "MOM", "RSL", "RS25", "EXT50",
            "DVOL20", "NR7", "MOM_RATING", "MKT_CAP", "QG_SCORE", "AVGV_RTH50", "C25",
        ]  # fmt: skip
        close = get_close_matches(name, known, n=1, cutoff=0.6)
        hint = f" Vouliez-vous dire « {close[0]} » ?" if close else ""
        return f"« {name} » : champ ou indicateur inconnu.{hint}"

    # --- functions ----------------------------------------------------------------------

    def call(self, node: Call) -> Value:
        func = node.func
        if func not in FUNCTIONS:
            close = get_close_matches(func, sorted(FUNCTIONS), n=1, cutoff=0.6)
            hint = f" Vouliez-vous dire « {close[0]}( » ?" if close else ""
            raise self.fail(f"Fonction « {func} » inconnue.{hint}", node)
        if func in HORIZONTAL:
            return self.horizontal(node)
        if func == "known":
            return self.known(node)
        if func == "abs":
            self.arity(node, 1, 1)
            value = self.number(self.compile(node.args[0]))
            return Value(value.expr.abs(), "num", value.scale, value.at_t, value.constant)
        if self.space == "intraday":
            raise self.fail(
                f"« {func}( » : fonction daily, à calculer dans un étage daily du funnel "
                "(niveau figé) plutôt que dans un filtre d'entrée.",
                node,
            )
        if func in TIME_SERIES:
            return self.time_series(node)
        if func == "rank_pct":
            return self.rank(node)
        if func in BASE_FUNCS:
            return self.base(node)
        if func in BASE_VALUE_FUNCS:
            return self.base_value(node)
        if func == "rising_pivots":
            self.arity(node, 3, 3)
            left, right, window = (int(self.literal(node, i)) for i in range(3))
            return Value(lib.rising_pivots(left, right, window), "bool")
        return self.divergence(node)

    def literal(self, node: Call, index: int, *, integer: bool = True, minimum: float = 1) -> float:
        arg = node.args[index]
        if not isinstance(arg, Number) or (integer and not arg.value.is_integer()):
            what = "un entier" if integer else "un nombre"
            raise self.fail(
                f"« {node.func}( » : l'argument {index + 1} doit être {what} écrit en clair.", arg
            )
        if arg.value < minimum:
            raise self.fail(
                f"« {node.func}( » : l'argument {index + 1} doit valoir au moins {minimum:g}.",
                arg,
            )
        return arg.value

    def arity(self, node: Call, low: int, high: int) -> None:
        if not low <= len(node.args) <= high:
            expected = str(low) if low == high else f"{low} à {high}"
            raise self.fail(
                f"« {node.func}( » attend {expected} argument(s), {len(node.args)} reçu(s).",
                node,
            )

    def time_series(self, node: Call) -> Value:
        self.arity(node, 2, 2)
        n = int(self.literal(node, 1))
        value = self.compile(node.args[0])
        if value.at_t:
            raise self.fail(
                f"« {node.func}( » sur une valeur ramenée à l'échelle du jour (prix comparé à "
                "une constante, par exemple) : les séances antérieures à un split seraient "
                "mélangées. Comparez deux prix entre eux, ou sortez la constante.",
                node.args[0],
            )
        if node.func == "count":
            self.require_bool(value, node.args[0], "count(")
            return Value(lib.count_true(value.expr, n), "num")
        if value.kind == "bool" and node.func != "ref":
            value = self.number(value)
        expr = value.expr
        match node.func:
            case "sma":
                out = lib.sma(expr, n)
            case "ema":
                out = lib.ema(expr, n)
            case "max":
                out = lib.rolling_max(expr, n)
            case "min":
                out = lib.rolling_min(expr, n)
            case "ref":
                out = lib.ref(expr, n)
            case _:  # slope: x / ref(x, n) - 1, dimensionless
                return Value(expr / lib.ref(expr, n) - 1.0, "num")
        return Value(out, value.kind, value.scale)

    def rank(self, node: Call) -> Value:
        self.arity(node, 1, 1)
        if self.symbol is not None:
            raise self.fail("Rang impossible sur une série de référence.", node)
        value = to_t(self.number(self.compile(node.args[0])))
        key = short_hash(to_text(node.args[0]) + "|" + self.space)
        stage = RankStage(f"__arg_{key}", f"__pct_{key}", value.expr)
        self.add_rank(stage)
        return Value(pl.col(stage.pct_column), "num")

    def add_rank(self, stage: RankStage) -> None:
        if all(s.pct_column != stage.pct_column for s in self.ranks):
            self.ranks.append(stage)

    def horizontal(self, node: Call) -> Value:
        """least(a, b, ...) / greatest(a, b, ...): per row; null when one value is null."""
        self.arity(node, 2, 8)
        values = [self.number(self.compile(a)) for a in node.args]
        if any(v.scale != values[0].scale for v in values):
            values = [to_t(v) for v in values]
        exprs = [v.expr for v in values]
        pick = pl.min_horizontal(exprs) if node.func == "least" else pl.max_horizontal(exprs)
        # min_horizontal ignores nulls: an unknown value keeps the result unknown
        expr = pl.when(pl.all_horizontal([e.is_not_null() for e in exprs])).then(pick)
        return Value(
            expr,
            "num",
            values[0].scale,
            any(v.at_t for v in values),
            all(v.constant for v in values),
        )

    def known(self, node: Call) -> Value:
        """known(x): TRUE when x has a value at the session, FALSE otherwise; never unknown
        (D69: `known(MKT_CAP) AND MKT_CAP >= ...` is FALSE, not UNKNOWN, without a cap)."""
        self.arity(node, 1, 1)
        value = self.compile(node.args[0])
        expr = value.expr.is_not_null()
        if value.kind == "num":
            expr = expr & value.expr.is_finite().fill_null(False)
        return Value(expr, "bool", at_t=value.at_t)

    def base(self, node: Call) -> Value:
        what = node.func.removeprefix("base_")
        expr = lib.base(what, *self.base_window(node, 0))
        scale = _scale({lib.FACTOR: -1}) if what in ("high", "low") else ()
        return Value(expr, "num", scale)

    def base_value(self, node: Call) -> Value:
        """base_mean(x, ...): mean of x over the sessions of the base. base_before(x, ...): x at
        the last session before the base, so computed on the sessions before it only."""
        window = self.base_window(node, 1)
        value = self.compile(node.args[0])
        if value.at_t:
            raise self.fail(
                f"« {node.func}( » sur une valeur ramenée à l'échelle du jour (prix comparé à "
                "une constante, par exemple) : les séances antérieures à un split seraient "
                "mélangées.",
                node.args[0],
            )
        if node.func == "base_before":
            return Value(
                lib.base_value(lambda n: lib.ref(value.expr, n), *window), value.kind, value.scale
            )
        number = self.number(value)
        return Value(
            lib.base_value(lambda n: lib.sma(number.expr, n), *window), "num", number.scale
        )

    def base_window(self, node: Call, at: int) -> tuple[int, int, float | pl.Expr, int, float]:
        """Definition of the base, from argument `at`: min_len, max_len, max_range_pct and
        optionally impulse_window, impulse_min_pct."""
        self.arity(node, at + 3, at + 5)
        min_len = int(self.literal(node, at))
        max_len = int(self.literal(node, at + 1))
        if max_len < min_len:
            raise self.fail(f"« {node.func}( » : longueur maximale < longueur minimale.", node)
        max_range = self.max_range(node, at + 2)
        more = len(node.args) - at
        window = int(self.literal(node, at + 3)) if more > 3 else int(BASE_DEFAULTS[0])
        impulse = (
            self.literal(node, at + 4, integer=False, minimum=-100)
            if more > 4
            else BASE_DEFAULTS[1]
        )
        return min_len, max_len, max_range, window, impulse

    def max_range(self, node: Call, at: int) -> float | pl.Expr:
        """max_range_pct of base_*: a number, or a dimensionless expression of the evaluated
        session (`least(4 * ADR20, 35)`), in percent."""
        arg = node.args[at]
        if isinstance(arg, Number):
            return self.literal(node, at, integer=False, minimum=0)
        value = self.compile(arg)
        if value.kind != "num" or value.scale or value.at_t:
            raise self.fail(
                f"« {node.func}( » : l'amplitude maximale est un pourcentage, un nombre ou une "
                "valeur sans dimension (ADR20, least(4 * ADR20, 35)…), pas un prix ni une "
                "condition.",
                arg,
            )
        return value.expr

    def divergence(self, node: Call) -> Value:
        self.arity(node, 4, 4)
        left, right = int(self.literal(node, 0)), int(self.literal(node, 1))
        delta = self.literal(node, 2, integer=False, minimum=0)
        age = int(self.literal(node, 3))
        return Value(lib.bearish_divergence(left, right, delta, age), "bool")


def _tolerant(op: str, a: pl.Expr, b: pl.Expr) -> pl.Expr:
    diff = a - b
    tol = TOLERANCE * pl.max_horizontal(pl.lit(1.0), a.abs(), b.abs())
    # max_horizontal ignores nulls: keep the comparison null when an operand is null.
    tol = pl.when(a.is_not_null() & b.is_not_null()).then(tol)
    match op:
        case ">":
            return diff > tol
        case ">=":
            return diff >= -tol
        case "<":
            return diff < -tol
        case "<=":
            return diff <= tol
        case "==":
            return diff.abs() <= tol
        case _:
            return diff.abs() > tol


def compile_expression(text: str, space: Space = "daily", *, want: Kind | None = None) -> Program:
    """Compile an expression of the language; raise ExpressionError with a readable message."""
    if space not in SPACES:
        raise ValueError(f"unknown space: {space}")
    tree = parse(text)
    compiler = _Compiler(text, space)
    value = compiler.compile(tree)
    if want == "bool" and value.kind != "bool":
        raise ExpressionError(
            "Une condition est attendue (comparaison, AND, OR…), pas une valeur.", text, 0,
            len(text),
        )  # fmt: skip
    scale = value.scale
    if value.kind == "num":
        value = to_t(value)
    return Program(
        text=text,
        canonical=to_text(tree),
        space=space,
        kind=value.kind,
        expr=value.expr,
        references=compiler.references,
        ranks=compiler.ranks,
        scale=scale,
        inputs=frozenset(compiler.inputs),
    )
