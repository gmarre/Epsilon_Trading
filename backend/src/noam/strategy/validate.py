"""Loading and validation of a strategy (docs/STRATEGY_TEMPLATE.md section 5).

`load_strategy(folder)` reads `strategy.yaml` and returns the model and the list of issues:
1. YAML and schema; the ten sections present, in order; meta.id = folder name;
2. every expression compiles, in its space (daily, open, intraday) and with its kind;
3. direction coherence (triggers, initial stop, trailing, borrow fee);
4. account_rules does not loosen config/hard_rules.yaml;
5. research periods do not overlap (schema) and the warm-up covers the longest window;
6. the content hash is given so that the run registry (P1-13) can require a new version.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import ValidationError

from noam.features.expr import ExpressionError, compile_expression
from noam.features.expr.compiler import BASE_VALUE_FUNCS, Kind, Space
from noam.features.expr.syntax import Binary, Call, Compare, Name, Node, Number, Unary, parse
from noam.strategy.blocks.management import ConditionError, check_condition
from noam.strategy.blocks.orders import BandError, check_band
from noam.strategy.hard_rules import HardRules, check_account_rules, load_hard_rules
from noam.strategy.registry import MODELS
from noam.strategy.schema import (
    BONUS,
    SECTIONS,
    TIE_BREAKER,
    DailyLevelBreak,
    FilterStage,
    RankStage,
    RegimeRules,
    StopSwingHigh,
    StopSwingLow,
    Strategy,
    UnionStage,
)

STRATEGY_FILE = "strategy.yaml"

LONG_TRIGGERS = {"opening_range_breakout", "level_breakout", "daily_next_open", "daily_level_break"}
SHORT_TRIGGERS = {
    "opening_range_breakdown",
    "level_breakdown",
    "daily_next_open",
    "daily_level_break",
}
LONG_STOPS = {"lod", "atr_multiple", "swing_low", "expression"}
SHORT_STOPS = {"hod", "atr_multiple", "swing_high", "expression"}


@dataclass(frozen=True)
class Issue:
    level: Literal["error", "warning"]
    where: str
    message: str

    def __str__(self) -> str:
        tag = "ERREUR" if self.level == "error" else "attention"
        return f"[{tag}] {self.where} : {self.message}"


@dataclass
class Loaded:
    path: Path
    strategy: Strategy | None
    issues: list[Issue] = field(default_factory=lambda: list[Issue]())
    content_hash: str = ""
    max_lookback: int = 0

    @property
    def ok(self) -> bool:
        return self.strategy is not None and not any(i.level == "error" for i in self.issues)


# --- loading ------------------------------------------------------------------------------


_TAGS = {tag for family in MODELS.values() for tag in family} | {
    "disabled",
    "us_equities",
    "fixed_symbols",
}


def _location(loc: tuple[int | str, ...], document: Any) -> str:
    """Dotted path of an error, without the union tags Pydantic inserts (`regime.rules`):
    a known tag that is not a key of the current node is skipped."""
    out = ""
    node: Any = document
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
            items = cast(list[Any], node) if isinstance(node, list) else []
            node = items[part] if part < len(items) else None
            continue
        if isinstance(node, dict) and part not in node and part in _TAGS:
            continue
        out += f".{part}" if out else part
        node = cast(dict[str, Any], node).get(part) if isinstance(node, dict) else None
    return out or "(racine)"


def _schema_issues(error: ValidationError, document: dict[str, Any]) -> list[Issue]:
    issues: list[Issue] = []
    seen: set[tuple[str, str]] = set()
    for e in error.errors(include_url=False):
        where = _location(tuple(e["loc"]), document)
        message = e["msg"].removeprefix("Value error, ")
        ctx: dict[str, Any] = e.get("ctx") or {}
        if e["type"] == "extra_forbidden":
            message = "clé inconnue"
        elif e["type"] == "missing":
            message = "clé obligatoire absente"
        elif e["type"] == "union_tag_invalid" and "expected_tags" in ctx:
            message = f"type « {ctx.get('tag')} » inconnu (attendu : {ctx['expected_tags']})"
        if (where, message) not in seen:
            seen.add((where, message))
            issues.append(Issue("error", where, message))
    return issues


def content_hash(document: dict[str, Any]) -> str:
    """Hash of the strategy content (comments and layout excluded)."""
    payload = json.dumps(document, sort_keys=True, default=str, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def load_strategy(folder: Path, hard: HardRules | None = None) -> Loaded:
    """Read and validate `folder/strategy.yaml`. Never raises on a bad document."""
    path = folder / STRATEGY_FILE
    if not path.is_file():
        return Loaded(path, None, [Issue("error", str(path), "fichier introuvable")])
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        return Loaded(path, None, [Issue("error", STRATEGY_FILE, f"YAML illisible : {exc}")])
    if not isinstance(document, dict):
        return Loaded(path, None, [Issue("error", STRATEGY_FILE, "un dictionnaire est attendu")])
    doc: dict[str, Any] = {str(k): v for k, v in cast(dict[Any, Any], document).items()}
    issues: list[Issue] = []
    present = [k for k in doc if k in SECTIONS]
    missing = [s for s in SECTIONS if s not in doc]
    for s in missing:
        issues.append(Issue("error", s, "section absente (les dix sections sont obligatoires)"))
    if not missing and present != list(SECTIONS):
        issues.append(
            Issue(
                "error",
                STRATEGY_FILE,
                f"sections dans le désordre ; ordre attendu : {', '.join(SECTIONS)}",
            )
        )
    try:
        strategy = Strategy.model_validate(doc)
    except ValidationError as exc:
        schema = [i for i in _schema_issues(exc, doc) if i.where not in missing]  # already reported
        return Loaded(path, None, issues + schema, content_hash(doc))
    loaded = Loaded(path, strategy, issues, content_hash(doc))
    # `_template` is copied to strategies/<id>/: its id is a placeholder
    if strategy.meta.id != folder.name and not folder.name.startswith("_"):
        issues.append(
            Issue(
                "error", "meta.id", f"« {strategy.meta.id} » différent du dossier « {folder.name} »"
            )
        )
    validate(loaded, hard if hard is not None else load_hard_rules())
    return loaded


# --- semantic checks ----------------------------------------------------------------------


def _compile(issues: list[Issue], where: str, text: str, space: Space, want: Kind) -> None:
    try:
        program = compile_expression(text, space, want="bool" if want == "bool" else None)
    except ExpressionError as exc:
        issues.append(Issue("error", where, f"« {text} » : {exc.message}"))
        return
    if want == "num" and program.kind != "num":
        issues.append(
            Issue("error", where, f"« {text} » : une valeur est attendue, pas une condition")
        )


def _names(node: Node) -> set[str]:
    match node:
        case Name(name=name):
            return {name}
        case Call(args=args):
            return set[str]().union(*(_names(a) for a in args))
        case Unary(operand=operand):
            return _names(operand)
        case Binary(left=left, right=right):
            return _names(left) | _names(right)
        case Compare(operands=operands):
            return set[str]().union(*(_names(o) for o in operands))
        case Number():
            return set()


def _expressions(s: Strategy, issues: list[Issue]) -> None:
    regime = s.regime
    if isinstance(regime, RegimeRules):
        for name, text in regime.conditions.items():
            _compile(issues, f"regime.conditions.{name}", text, "daily", "bool")
        if regime.activation is not None:
            try:
                unknown = _names(parse(regime.activation)) - {n.upper() for n in regime.conditions}
            except ExpressionError as exc:
                issues.append(Issue("error", "regime.activation", exc.message))
            else:
                if unknown:
                    issues.append(
                        Issue(
                            "error",
                            "regime.activation",
                            f"conditions inconnues : {', '.join(sorted(unknown))}",
                        )
                    )
    for i, stage in enumerate(s.funnel.stages):
        base = f"funnel.stages[{i}]"
        if isinstance(stage, UnionStage):
            for j, branch in enumerate(stage.branches):
                space: Space = "open" if (branch.at or stage.at) == "open" else "daily"
                _compile(issues, f"{base}.branches[{j}].when", branch.when, space, "bool")
            if stage.retention and stage.retention.keep_while:
                _compile(
                    issues,
                    f"{base}.retention.keep_while",
                    stage.retention.keep_while,
                    "daily",
                    "bool",
                )
        elif isinstance(stage, FilterStage):
            space = "open" if stage.at == "open" else "daily"
            for j, criterion in enumerate(stage.all):
                where = f"{base}.all[{j}]" + (".when" if criterion.id else "")
                _compile(issues, where, criterion.when, space, "bool")
            for j, bonus in enumerate(stage.bonus):
                _compile(issues, f"{base}.bonus[{j}].when", bonus.when, space, "bool")
        else:
            for j, text in enumerate(stage.by):
                key = text.strip().removeprefix("-").strip()
                if key not in (TIE_BREAKER, BONUS):
                    _compile(issues, f"{base}.by[{j}]", key, "daily", "num")
    for name, text in s.funnel.levels.items():
        _compile(issues, f"funnel.levels.{name}", text, "daily", "num")
    for j, key in enumerate(s.risk.priority_names()):
        _compile(issues, f"risk.priority[{j}]", key, "daily", "num")
    for j, criterion in enumerate(s.entry.filters):
        where = f"entry.filters[{j}]" + (".when" if criterion.id else "")
        _compile(issues, where, criterion.when, "intraday", "bool")
        for k, note in enumerate(criterion.notes):
            _compile(issues, f"entry.filters[{j}].notes[{k}].when", note.when, "intraday", "bool")
    stop = s.entry.initial_stop
    if stop.type == "expression":
        _compile(issues, "entry.initial_stop.expression", stop.expression, "intraday", "num")
    elif stop.type == "atr_multiple":
        _compile(issues, "entry.initial_stop.atr", stop.atr, "daily", "num")
    for j, rule in enumerate(s.management.rules):
        where = f"management.rules[{j}]"
        if rule.type == "exit_on_close_condition" or rule.type == "opening_range_stop":
            _compile(issues, f"{where}.expression", rule.expression, "daily", "bool")
        elif rule.type == "trailing_atr":
            _compile(issues, f"{where}.atr", rule.atr, "daily", "num")
        elif rule.type == "partial_at_extension":
            _compile(issues, f"{where}.average", rule.average, "daily", "num")
            _compile(issues, f"{where}.atr", rule.atr, "daily", "num")
        elif rule.type == "review_on_day":
            for k, action in enumerate(rule.actions):
                try:
                    check_condition(action.when)
                except (ConditionError, ExpressionError) as exc:
                    message = exc.message if isinstance(exc, ExpressionError) else str(exc)
                    issues.append(Issue("error", f"{where}.actions[{k}].when", message))
    band = s.execution.entry_order.band
    if band is not None:
        try:
            check_band(band)
        except (BandError, ExpressionError) as exc:
            message = exc.message if isinstance(exc, ExpressionError) else str(exc)
            issues.append(Issue("error", "execution.entry_order.band", message))


def _direction(s: Strategy, issues: list[Issue]) -> None:
    short = s.meta.direction == "short"
    triggers, stops = (SHORT_TRIGGERS, SHORT_STOPS) if short else (LONG_TRIGGERS, LONG_STOPS)
    for i, trig in enumerate(s.entry.triggers):
        if trig.type not in triggers:
            issues.append(
                Issue(
                    "error",
                    f"entry.triggers[{i}]",
                    f"déclencheur {trig.type} incompatible avec un {s.meta.direction}",
                )
            )
        if isinstance(trig, DailyLevelBreak) and trig.side != ("below" if short else "above"):
            issues.append(
                Issue(
                    "error",
                    f"entry.triggers[{i}].side",
                    f"{trig.side} incompatible avec un {s.meta.direction}",
                )
            )
    if s.entry.initial_stop.type not in stops:
        issues.append(
            Issue(
                "error",
                "entry.initial_stop",
                f"stop {s.entry.initial_stop.type} incompatible avec un {s.meta.direction}",
            )
        )
    for i, rule in enumerate(s.management.rules):
        if rule.type == "partial_at_extension" and short:
            issues.append(
                Issue(
                    "error",
                    f"management.rules[{i}]",
                    "partial_at_extension (EXT50, DEC 01) n'est défini que pour un long",
                )
            )
        if rule.type == "trailing_atr":
            expected = "lowest_low_since_entry" if short else "highest_high_since_entry"
            if rule.reference != expected:
                issues.append(
                    Issue(
                        "error",
                        f"management.rules[{i}].reference",
                        f"attendu {expected} pour un {s.meta.direction}",
                    )
                )
    if not short and s.execution.borrow_fee_annual_pct > 0:
        issues.append(
            Issue(
                "error", "execution.borrow_fee_annual_pct", "frais d'emprunt sur une stratégie long"
            )
        )
    allowed = "allow_short" if short else "allow_long"
    regime = s.regime
    if isinstance(regime, RegimeRules) and not any(
        getattr(o, allowed) for o in regime.outcomes.values()
    ):
        issues.append(
            Issue(
                "error", "regime.outcomes", f"aucun outcome n'autorise le sens {s.meta.direction}"
            )
        )


def _references(s: Strategy, issues: list[Issue]) -> None:
    levels = set(s.funnel.levels)
    for i, trig in enumerate(s.entry.triggers):
        for attr in ("level", "above_level", "below_level"):
            name = getattr(trig, attr, None)
            if name is not None and name not in levels:
                issues.append(
                    Issue(
                        "error",
                        f"entry.triggers[{i}].{attr}",
                        f"niveau « {name} » absent de funnel.levels",
                    )
                )
    stop = s.entry.initial_stop
    if isinstance(stop, StopSwingHigh | StopSwingLow) and stop.level not in levels:
        issues.append(
            Issue(
                "error",
                "entry.initial_stop.level",
                f"niveau « {stop.level} » absent de funnel.levels",
            )
        )
    n_stops = len(s.risk.tranches.stops)
    for i, rule in enumerate(s.management.rules):
        if rule.type == "move_stops_to_be" and rule.tranches is not None:
            beyond = [t for t in rule.tranches if t > n_stops]
            if beyond:
                issues.append(
                    Issue(
                        "error",
                        f"management.rules[{i}].tranches",
                        f"tranche {beyond[0]} absente de risk.tranches ({n_stops} stops)",
                    )
                )
    seen: list[str] = []
    for i, rule in enumerate(s.management.rules):
        if rule.type == "move_stops_to_be" and rule.after is not None and rule.after not in seen:
            issues.append(
                Issue(
                    "error",
                    f"management.rules[{i}].after",
                    f"« {rule.after} » doit désigner une règle placée avant",
                )
            )
        seen.append(rule.type)
    if s.meta.scope == "multi" and not any(isinstance(st, RankStage) for st in s.funnel.stages):
        issues.append(
            Issue(
                "warning",
                "funnel.stages",
                "aucun étage rank : la liste ACTIONNABLE n'est ni classée ni bornée",
            )
        )


_PATH = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)|\[(\d+)\]")


def resolve_path(document: Any, path: str) -> Any:
    """Value at `funnel.stages[1].all[3]`; raises KeyError or IndexError."""
    node = document
    for part in path.split("."):
        tokens = _PATH.findall(part)
        if not tokens or "".join(k or f"[{i}]" for k, i in tokens) != part:
            raise KeyError(part)
        for key, index in tokens:
            node = node[key] if key else node[int(index)]
    return node


def _tunable(s: Strategy, issues: list[Issue]) -> None:
    document = s.model_dump(by_alias=True)
    for i, t in enumerate(s.research.tunable):
        try:
            current = resolve_path(document, t.path)
        except (KeyError, IndexError, TypeError):
            issues.append(
                Issue(
                    "error",
                    f"research.tunable[{i}].path",
                    f"chemin « {t.path} » introuvable dans la stratégie",
                )
            )
            continue
        if current not in t.values:
            issues.append(
                Issue(
                    "warning",
                    f"research.tunable[{i}].values",
                    "la valeur actuelle ne figure pas parmi les valeurs testées",
                )
            )


# --- warm-up ------------------------------------------------------------------------------

_FIELD = re.compile(r"^(V_RTH|O|H|L|C|V)(\d+)$")
_WINDOW = re.compile(r"^X?AVG(?:V_RTH|O|H|L|C|V)(\d+)$|^(?:MAX|MIN)(?:V_RTH|O|H|L|C|V)(\d+)$")
_PARAM = re.compile(r"^(?:ATR|ADR|RSI|NR|PERF|RS|EXT|DVOL)(\d+)$")
_FIXED = {"MOM": 126, "MOM_RATING": 126}


def lookback(node: Node) -> int:
    """Estimated number of past sessions an expression needs (warm-up check)."""
    match node:
        case Number():
            return 0
        case Name(name=name):
            inner = name.split(".", 1)[-1]
            if inner in _FIXED:
                return _FIXED[inner]
            for pattern in (_FIELD, _WINDOW, _PARAM):
                m = pattern.match(inner)
                if m:
                    n = int(
                        next(g for g in m.groups() if g is not None)
                        if pattern is not _FIELD
                        else m.group(2)
                    )
                    return n + 1 if inner.startswith(("ATR", "EXT")) else n
            return 0
        case Call(func=func, args=args):
            nums = [int(a.value) for a in args if isinstance(a, Number)]
            inner = max((lookback(a) for a in args), default=0)
            if func.startswith("base_"):
                of = 1 if func in BASE_VALUE_FUNCS else 0  # the value comes first
                longest = args[of + 1] if len(args) > of + 1 else None
                if isinstance(longest, Number):
                    window = args[of + 3] if len(args) > of + 3 else None
                    impulse = int(window.value) if isinstance(window, Number) else 20
                    before = int(longest.value)
                    return max(before + impulse + 20, before + inner)
            if func in ("least", "greatest"):
                return inner
            if func == "bear_div" and len(nums) >= 4:
                return nums[3] + nums[0] + nums[1] + 15
            return inner + (nums[-1] if nums and func not in {"rank_pct"} else 0)
        case Unary(operand=operand):
            return lookback(operand)
        case Binary(left=left, right=right):
            return max(lookback(left), lookback(right))
        case Compare(operands=operands):
            return max(lookback(o) for o in operands)


def _all_daily_expressions(s: Strategy) -> list[str]:
    out: list[str] = []
    if isinstance(s.regime, RegimeRules):
        out += list(s.regime.conditions.values())
    for stage in s.funnel.stages:
        if isinstance(stage, UnionStage):
            out += [b.when for b in stage.branches]
            if stage.retention and stage.retention.keep_while:
                out.append(stage.retention.keep_while)
        elif isinstance(stage, FilterStage):
            out += [c.when for c in stage.all] + [b.when for b in stage.bonus]
        else:
            out += [
                t.strip().removeprefix("-")
                for t in stage.by
                if t.strip().removeprefix("-") not in (TIE_BREAKER, BONUS)
            ]
    out += list(s.funnel.levels.values()) + list(s.funnel.context.values())
    out += s.risk.priority_names()
    for r in s.management.rules:
        if r.type == "exit_on_close_condition" or r.type == "opening_range_stop":
            out.append(r.expression)
        elif r.type == "partial_at_extension":
            out += [r.average, r.atr]
        elif r.type == "trailing_atr":
            out.append(r.atr)
    return out


def _warmup(loaded: Loaded, s: Strategy, issues: list[Issue]) -> None:
    longest = 0
    for text in _all_daily_expressions(s):
        try:
            longest = max(longest, lookback(parse(text)))
        except ExpressionError:
            continue  # already reported
    loaded.max_lookback = longest
    if s.research.periods.warmup_sessions < longest:
        issues.append(
            Issue(
                "error",
                "research.periods.warmup_sessions",
                f"{s.research.periods.warmup_sessions} séances ne couvrent pas "
                f"la plus longue fenêtre utilisée (≈ {longest})",
            )
        )


def validate(loaded: Loaded, hard: HardRules) -> None:
    s = loaded.strategy
    if s is None:
        return
    issues = loaded.issues
    _expressions(s, issues)
    _direction(s, issues)
    _references(s, issues)
    _tunable(s, issues)
    _warmup(loaded, s, issues)
    if s.account_rules.enabled:
        overrides = s.account_rules.overrides()
        if not overrides:
            issues.append(Issue("warning", "account_rules", "activé sans aucun durcissement"))
        for where, message in check_account_rules(overrides, hard):
            issues.append(Issue("error", where, message))
    elif s.account_rules.overrides():
        issues.append(
            Issue("warning", "account_rules", "durcissements ignorés : enabled vaut false")
        )
