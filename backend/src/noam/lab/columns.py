"""Columns of the dataset and their dictionary (D83, ADR 0032).

`known_at` says when a value is known: `D-1` (close of D-1), `open` (official open of D),
`entry` (signal or fill) or `after` (a result: never an input of a model).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

KnownAt = Literal["D-1", "open", "entry", "after"]
KNOWN_FR = {"D-1": "D-1", "open": "ouverture de D", "entry": "entrée", "after": "après (résultat)"}

FIRST, ENTERED = "sig", "ent"
WHICH_FR = {
    FIRST: "premier signal du jour, filtres ignorés",
    ENTERED: "premier signal exécuté qui passe ENT-002 et ENT-003",
}


@dataclass(frozen=True)
class Column:
    name: str
    group: str
    unit: str
    text: str  # French definition
    known_at: KnownAt = "D-1"


@dataclass(frozen=True)
class Field:
    """One column per pivot and kept signal: `<pivot>_<sig | ent>_<name>`."""

    name: str
    dtype: Any
    unit: str
    text: str
    known_at: KnownAt = "entry"


FIELDS = (
    Field("minute", pl.Int32, "minutes", "Minute du signal depuis 09:30"),
    Field(
        "threshold", pl.Float64, "USD", "Seuil franchi : max(High de 09:30-09:35, pivot) + 1 tick"
    ),
    Field("stop", pl.Float64, "USD", "Stop initial : plus bas du jour connu au signal - 1 tick"),
    Field("stop_atr", pl.Float64, "ATR14", "Distance seuil - stop (ENT-003 : au plus 0,60)"),
    Field("rvol", pl.Float64, "%", "RVOL cumulé au signal (D37)"),
    Field("ent002", pl.String, "statut", "Filtre RVOL ENT-002 : TRUE, FALSE ou UNKNOWN"),
    Field(
        "ent002_note",
        pl.String,
        "motif",
        "`cap_unknown` si ENT-002 est FAUX avec une capitalisation inconnue",
    ),
    Field("ent003", pl.String, "statut", "Filtre de distance ENT-003 : TRUE, FALSE ou UNKNOWN"),
    Field(
        "outcome",
        pl.String,
        "statut",
        "Ordre sans les filtres (EXE-003) : filled, not_filled ou no_order",
    ),
    Field("fill", pl.Float64, "USD", "Open de la minute suivante, si l'ordre est exécuté"),
    Field("note", pl.Float64, "points", "Note de séance à l'exécution (Holdings neutre)"),
    Field("sa", pl.Float64, "multiplicateur", "SA à l'exécution"),
    Field(
        "hr04",
        pl.Boolean,
        "vrai/faux",
        "HR-04 : annonce de résultats proche, l'entrée serait refusée",
    ),
    Field(
        "cost_to_risk",
        pl.Float64,
        "rapport",
        "Commissions prévues / risque planifié (EXE-004 refuse au-delà de 0,20)",
    ),
    Field(
        "flagged",
        pl.Boolean,
        "vrai/faux",
        "Seuil, entrée, stop ou sortie sur une barre corrigée ou exemptée (D63)",
        "after",
    ),
    Field(
        "r_net",
        pl.Float64,
        "R",
        "Résultat net du trade simulé, commissions IBKR Fixed et slippage compris",
        "after",
    ),
    Field(
        "mfe_r",
        pl.Float64,
        "R",
        "Meilleur moment du trade (MFE) ; inconnu si l'exécution est au stop ou dessous",
        "after",
    ),
    Field(
        "mae_r",
        pl.Float64,
        "R",
        "Pire moment du trade (MAE) ; inconnu si l'exécution est au stop ou dessous",
        "after",
    ),
    Field("exit_type", pl.String, "type", "Type de la dernière sortie", "after"),
    Field("exit_session", pl.Date, "date", "Séance de la dernière sortie", "after"),
    Field("days", pl.Int32, "séances", "Durée du trade, séance d'entrée comprise", "after"),
)

IDENTITY = (
    Column("session", "identité", "date", "Séance D, celle où l'entrée est possible"),
    Column("d1", "identité", "date", "Séance D-1 : les mesures sont prises à sa clôture"),
    Column("instrument_id", "identité", "texte", "Identifiant permanent du titre (ADR 0008)"),
    Column("ticker", "identité", "texte", "Symbole à D"),
    Column(
        "scans",
        "identité",
        "liste",
        "Scans Weekly et Power qui retiennent le titre pour D (information, jamais une condition)",
    ),
)
BASE_LEN = Column(
    "base_len", "position", "séances", "Durée de la base CON-001 de la V2 ; 0 sans base"
)
SESSION = (
    Column("hr03", "séance D", "vrai/faux", "HR-03 : veille d'un événement macro, entrée refusée"),
    Column(
        "gap_pct", "séance D", "%", "Gap de D : ouverture officielle / clôture de D-1 - 1", "open"
    ),
)
PIVOT_FR = {
    "pivot3": "plus haut des 3 dernières séances",
    "pivot5": "plus haut des 5 dernières séances",
    "pivot_base": "plus haut de la base CON-001 de la V2, inconnu sans base",
}


def result_schema(pivots: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"session": pl.Date, "instrument_id": pl.String}
    for p in pivots:
        out[f"{p}_signals"] = pl.Int32
        for which in WHICH_FR:
            out |= {f"{p}_{which}_{f.name}": f.dtype for f in FIELDS}
    return out


def pivot_columns(pivot: str) -> list[Column]:
    group = f"pivot {pivot}"
    label = PIVOT_FR.get(pivot, pivot)
    out = [
        Column(pivot, group, "USD", f"Pivot, à l'échelle de D : {label}"),
        Column(f"{pivot}_signals", group, "nombre", "Nombre de signaux dans la séance D", "after"),
    ]
    for which, text in WHICH_FR.items():
        out += [
            Column(f"{pivot}_{which}_{f.name}", group, f.unit, f"{f.text} ({text})", f.known_at)
            for f in FIELDS
        ]
    return out


def dictionary_text(columns: Sequence[Column], name: str) -> str:
    lines = [
        f"# Dictionnaire des colonnes de `{name}.parquet`",
        "",
        "Une ligne = un titre et une séance D. « Connu à » : D-1, ouverture de D, entrée, ou "
        "après (résultat : jamais une entrée d'un modèle). 1 ADR = ADR20 de D-1. "
        "Définitions : ADR 0032.",
    ]
    for group in dict.fromkeys(c.group for c in columns):
        lines += ["", f"## {group}", ""]
        lines += ["| Colonne | Unité | Connu à | Définition |", "|---|---|---|---|"]
        lines += [
            f"| `{c.name}` | {c.unit} | {KNOWN_FR[c.known_at]} | {c.text} |"
            for c in columns
            if c.group == group
        ]
    return "\n".join(lines)
