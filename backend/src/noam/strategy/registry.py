"""Registry of strategy blocks (P1-07).

Each family lists the block types the format accepts, with the Pydantic model of their
parameters (taken from `noam.strategy.schema`). The engine tasks attach the pure functions
that run them (`register`): entry triggers and initial stops in P1-09, management rules in
P1-10, regimes and funnel stages in P1-08. `missing_implementations` tells which types a
strategy uses that the engine cannot run yet.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, get_args

from pydantic import BaseModel

from noam.strategy import schema as s

Family = Literal["regime", "stage", "trigger", "initial_stop", "management", "slippage"]


def _types(models: tuple[type[BaseModel], ...], tag: str) -> dict[str, type[BaseModel]]:
    out: dict[str, type[BaseModel]] = {}
    for model in models:
        annotation = model.model_fields[tag].annotation
        for value in get_args(annotation):
            out[str(value)] = model
    return out


def _union(annotated: Any) -> tuple[type[BaseModel], ...]:
    union = get_args(annotated)[0]
    return tuple(get_args(union))


MODELS: dict[Family, dict[str, type[BaseModel]]] = {
    "regime": _types((s.RegimeRules, s.RegimeSituationalAwareness), "type"),
    "stage": _types(_union(s.Stage), "kind"),
    "trigger": _types(_union(s.Trigger), "type"),
    "initial_stop": _types(_union(s.InitialStop), "type"),
    "management": _types(_union(s.ManagementRule), "type"),
    "slippage": _types((s.SlippageTiers, s.SlippageFixed), "model"),
}


@dataclass
class Registry:
    implementations: dict[tuple[Family, str], Callable[..., Any]] = field(
        default_factory=lambda: dict[tuple[Family, str], Callable[..., Any]]()
    )

    def register(self, family: Family, block_type: str, fn: Callable[..., Any]) -> None:
        if block_type not in MODELS[family]:
            raise KeyError(f"type de bloc inconnu : {family}/{block_type}")
        self.implementations[(family, block_type)] = fn

    def get(self, family: Family, block_type: str) -> Callable[..., Any] | None:
        return self.implementations.get((family, block_type))


REGISTRY = Registry()


def used_blocks(strategy: s.Strategy) -> set[tuple[Family, str]]:
    used: set[tuple[Family, str]] = set()
    regime = strategy.regime
    if not isinstance(regime, s.RegimeDisabled):
        used.add(("regime", regime.type))
    used |= {("stage", st.kind) for st in strategy.funnel.stages}
    used |= {("trigger", t.type) for t in strategy.entry.triggers}
    used.add(("initial_stop", strategy.entry.initial_stop.type))
    used |= {("management", r.type) for r in strategy.management.rules}
    used.add(("slippage", strategy.execution.slippage.model))
    return used


ENGINE_MODULES = (
    "noam.engine.funnel",
    "noam.engine.signals",
    "noam.engine.paths",
)  # register their blocks on import


def load_engine_blocks() -> None:
    for module in ENGINE_MODULES:
        importlib.import_module(module)


def missing_implementations(strategy: s.Strategy, registry: Registry = REGISTRY) -> list[str]:
    if registry is REGISTRY:
        load_engine_blocks()
    return sorted(f"{f}/{t}" for f, t in used_blocks(strategy) if registry.get(f, t) is None)
