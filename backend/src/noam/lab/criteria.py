"""Criteria of Noam's strict funnel, kept as columns of the widened dataset (D87).

The widened funnel of `breakout_lab` 0.3.0 lets more stocks through (ADR20 > 3, momentum
rating > 75, TEC-005 and MOM-004 not blocking). Each criterion of the strict funnel (V2) is a
`funnel.context` entry of the strategy named `noam_<id>`, evaluated at the close of D-1 like
the funnel itself; `noam_strict` says whether the row passes them all, so the strict funnel is
a subset of the dataset. The other context entries (values such as AVGC20) are columns too.
The base length (`base_len`) has its own column.
"""

from __future__ import annotations

import polars as pl

from noam.lab.columns import Column
from noam.strategy import schema as s

PREFIX = "noam_"
GROUP = "critères de Noam (D87)"
OWN_COLUMNS = ("base_len",)  # context entries that already have a dataset column
STRICT = Column(
    "noam_strict",
    GROUP,
    "vrai/faux",
    "Entonnoir strict de Noam (V2) : tous les critères noam_* vrais à D-1 ; faux si l'un est "
    "faux, inconnu sinon si l'un est inconnu",
)


def context_names(strategy: s.Strategy) -> list[str]:
    return [n for n in strategy.funnel.context if n not in OWN_COLUMNS]


def criterion_names(strategy: s.Strategy) -> list[str]:
    return [n for n in context_names(strategy) if n.startswith(PREFIX)]


def context_columns(strategy: s.Strategy) -> list[Column]:
    """Dictionary entries of the context columns, then `noam_strict` when there are criteria."""
    out: list[Column] = []
    for name in context_names(strategy):
        text = strategy.funnel.context[name]
        if name.startswith(PREFIX):
            out.append(Column(name, GROUP, "vrai/faux", f"Critère strict à D-1 : {text}"))
        else:
            out.append(Column(name, GROUP, "valeur", f"Valeur à D-1 : {text}"))
    if criterion_names(strategy):
        out.append(STRICT)
    return out


def strict_expr(strategy: s.Strategy, prefix: str = "") -> pl.Expr:
    """`noam_strict` from the criterion columns (named `<prefix><name>`), Kleene logic: true
    when the strategy has no criterion."""
    names = criterion_names(strategy)
    if not names:
        return pl.lit(True)
    return pl.all_horizontal([pl.col(f"{prefix}{n}") for n in names])


def with_context_columns(rows: pl.DataFrame, strategy: s.Strategy) -> pl.DataFrame:
    """Funnel log rows (`ctx_<name>` columns) with the context columns under their own name
    and `noam_strict`."""
    names = context_names(strategy)
    out = rows.rename({f"ctx_{n}": n for n in names})
    if criterion_names(strategy):
        out = out.with_columns(strict_expr(strategy).alias(STRICT.name))
    return out
