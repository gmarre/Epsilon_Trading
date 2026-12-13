"""Global hard rules (config/hard_rules.yaml, D25) and the check of `account_rules`.

A strategy may tighten a hard rule, never loosen it (CLAUDE.md rule 4). Each parameter has a
direction: `max` (a lower value is stricter), `min` (a higher value is stricter),
`true_is_stricter`, `false_is_stricter`, `superset` (adding items is stricter). A parameter
without a known direction may only be repeated with the same value.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from noam.settings import REPO_ROOT

HARD_RULES_FILE = REPO_ROOT / "config" / "hard_rules.yaml"

Direction = Literal["max", "min", "true_is_stricter", "false_is_stricter", "superset"]

# (rule id, parameter) -> direction. Missing: the value may not change.
DIRECTIONS: dict[tuple[str, str], Direction] = {
    ("HR-01", "max_risky"): "max",
    ("HR-01", "free_if_all_stops_at_or_above_entry"): "false_is_stricter",
    ("HR-02", "max_new"): "max",
    ("HR-03", "events"): "superset",
    ("HR-03", "block_event_day"): "true_is_stricter",
    ("HR-04", "days"): "min",
    ("HR-04", "unknown_date_blocks"): "true_is_stricter",
    ("HR-04", "proxy_blackout_days"): "min",
    ("HR-05", "adr_multiple"): "min",
}


class HardRule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^HR-\d{2}$")
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    description: str
    enabled: bool
    params: dict[str, Any]
    spec_refs: list[str] = Field(default_factory=list[str])


class HardRules(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1]
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    rules: list[HardRule] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique(self) -> HardRules:
        for attr in ("id", "name"):
            values = [getattr(r, attr) for r in self.rules]
            dup = sorted({v for v in values if values.count(v) > 1})
            if dup:
                raise ValueError(f"hard rules : {attr} en double ({', '.join(dup)})")
        return self

    def find(self, key: str) -> HardRule | None:
        return next((r for r in self.rules if key in (r.id, r.name)), None)


def load_hard_rules(path: Path = HARD_RULES_FILE) -> HardRules:
    return HardRules.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def _looser(direction: Direction | None, base: Any, value: Any) -> bool:
    match direction:
        case "max":
            return value > base
        case "min":
            return value < base
        case "true_is_stricter":
            return bool(base) and not value
        case "false_is_stricter":
            return (not base) and bool(value)
        case "superset":
            return not set(base) <= set(value)
        case None:
            return value != base


def check_account_rules(overrides: dict[str, Any], hard: HardRules) -> list[tuple[str, str]]:
    """(where, message) for each override that is unknown, malformed or looser than its rule."""
    errors: list[tuple[str, str]] = []
    for key, raw in overrides.items():
        rule = hard.find(key)
        if rule is None:
            errors.append((f"account_rules.{key}", "hard rule inconnue"))
            continue
        if isinstance(raw, dict):
            params: dict[str, Any] = dict(raw)  # pyright: ignore[reportUnknownArgumentType]
        elif len(rule.params) == 1:
            params = {next(iter(rule.params)): raw}
        else:
            errors.append(
                (
                    f"account_rules.{key}",
                    f"{rule.id} a plusieurs paramètres, donner un dictionnaire "
                    f"({', '.join(rule.params)})",
                )
            )
            continue
        if params.get("enabled") is False and rule.enabled:
            errors.append((f"account_rules.{key}", f"désactiver {rule.id} est un assouplissement"))
        for name, value in params.items():
            if name == "enabled":
                continue
            if name not in rule.params:
                errors.append((f"account_rules.{key}.{name}", f"paramètre inconnu de {rule.id}"))
                continue
            base = rule.params[name]
            direction = DIRECTIONS.get((rule.id, name))
            if type(value) is not type(base) and not (
                isinstance(value, int | float) and isinstance(base, int | float)
            ):
                errors.append(
                    (f"account_rules.{key}.{name}", f"type attendu {type(base).__name__}")
                )
            elif _looser(direction, base, value):
                how = "ne peut pas changer" if direction is None else "assouplit la hard rule"
                errors.append(
                    (f"account_rules.{key}.{name}", f"{value!r} {how} ({rule.id} : {base!r})")
                )
    return errors
