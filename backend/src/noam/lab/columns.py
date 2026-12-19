"""Columns of the dataset and their dictionary (D83, ADR 0032).

`known_at` says when a value is known: `D-1` (close of D-1), `open` (official open of D),
`09:35` (end of the opening range, before any signal), `entry` (signal or fill) or `after` (a
result, or a date observed afterwards: never an input of a model).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import polars as pl

KnownAt = Literal["D-1", "open", "09:35", "entry", "after"]
KNOWN_FR = {
    "D-1": "D-1",
    "open": "ouverture de D",
    "09:35": "09:35 de D",
    "entry": "entrée",
    "after": "après (jamais une entrée)",
}
BEFORE_ENTRY: tuple[KnownAt, ...] = ("D-1", "open", "09:35")

FIRST, ENTERED, MARKET = "sig", "ent", "mkt"
WHICH_FR = {
    FIRST: "premier signal du jour, filtres ignorés",
    ENTERED: "premier signal exécuté qui passe ENT-002 et ENT-003",
    MARKET: "premier signal du jour, filtres ignorés, exécuté au marché : Open de la minute "
    "suivante, sans limite de prix",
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
    """One column per pivot and kept signal: `<pivot>_<sig | ent | mkt>_<name>`."""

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
        "Ordre sans les filtres : filled, not_filled (Open au-dessus de la limite EXE-003, ou "
        "aucune barre) ou no_order",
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

# the columns of `mkt` start at the order: its signal is the one of `sig`
SIGNAL_FIELDS = (
    "minute",
    "threshold",
    "stop",
    "stop_atr",
    "rvol",
    "ent002",
    "ent002_note",
    "ent003",
)


def fields_of(which: str) -> tuple[Field, ...]:
    if which != MARKET:
        return FIELDS
    return tuple(f for f in FIELDS if f.name not in SIGNAL_FIELDS)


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
LINE_SCALES = (5, 10)  # impulse scales of the resistance line (D84, ADR 0033)


def line_pivot(scale: int) -> str:
    return f"pivot_line{scale}"


LINE_V1 = "pivot_line_v1"  # last segment of the envelope of the bodies (D86, ADR 0033)
ENVELOPE_WINDOW = 20  # sessions up to D-1 of the v1 line
LINE_PIVOTS = (*(line_pivot(n) for n in LINE_SCALES), LINE_V1)
PIVOT_FR = (
    {
        "pivot3": "plus haut des 3 dernières séances",
        "pivot5": "plus haut des 5 dernières séances",
        "pivot_base": "plus haut de la base CON-001 de la V2, inconnu sans base",
        "pivot_body3": "plus haut des corps, max(Open, Close), des 3 dernières séances",
        "pivot_body5": "plus haut des corps, max(Open, Close), des 5 dernières séances",
    }
    | {
        line_pivot(n): "valeur à D de la droite de résistance sur les corps, depuis le sommet de "
        f"l'impulsion d'échelle {n} (ADR 0033, v0)"
        for n in LINE_SCALES
    }
    | {
        LINE_V1: "valeur à D de la droite de résistance v1 : dernier segment de l'enveloppe des "
        f"corps des {ENVELOPE_WINDOW} dernières séances (D86, ADR 0033)"
    }
)


CEILING_SESSIONS = 60  # sessions up to D-1 where the ceiling above a pivot is sought (D86)


def ceiling_names(pivot: str) -> tuple[str, str, str]:
    """Distance in ADR, age and count of the bodies above the pivot (D86)."""
    return (
        f"{pivot}_ceil{CEILING_SESSIONS}_dist_adr",
        f"{pivot}_ceil{CEILING_SESSIONS}_age",
        f"{pivot}_ceil{CEILING_SESSIONS}_above",
    )


def ceiling_columns(pivot: str) -> list[Column]:
    group, n = f"pivot {pivot}", CEILING_SESSIONS
    dist, age, above = ceiling_names(pivot)
    body = "corps, max(Open, Close)"
    return [
        Column(
            dist,
            group,
            "ADR",
            f"Plafond : distance du plus haut {body} des {n} dernières séances au pivot ; "
            "négative si tous les corps sont sous le pivot (D86)",
        ),
        Column(
            age,
            group,
            "séances",
            "Âge de ce plus haut corps, 0 = D-1 ; le plus récent en cas d'égalité (D86)",
        ),
        Column(
            above,
            group,
            "nombre",
            f"Séances, parmi les {n} dernières, dont le corps dépasse le pivot (D86)",
        ),
    ]


def result_schema(pivots: Sequence[str]) -> dict[str, Any]:
    out: dict[str, Any] = {"session": pl.Date, "instrument_id": pl.String}
    for p in pivots:
        out[f"{p}_signals"] = pl.Int32
        for which in WHICH_FR:
            out |= {f"{p}_{which}_{f.name}": f.dtype for f in fields_of(which)}
    return out


def pivot_columns(pivot: str) -> list[Column]:
    group = f"pivot {pivot}"
    label = PIVOT_FR.get(pivot, pivot)
    out = [
        Column(pivot, group, "USD", f"Pivot, à l'échelle de D : {label}"),
        *ceiling_columns(pivot),
        Column(f"{pivot}_signals", group, "nombre", "Nombre de signaux dans la séance D", "after"),
    ]
    for which, text in WHICH_FR.items():
        out += [
            Column(f"{pivot}_{which}_{f.name}", group, f.unit, f"{f.text} ({text})", f.known_at)
            for f in fields_of(which)
        ]
    return out


def dictionary_text(columns: Sequence[Column], name: str) -> str:
    lines = [
        f"# Dictionnaire des colonnes de `{name}.parquet`",
        "",
        "Une ligne = un titre et une séance D. « Connu à » : D-1, ouverture de D, 09:35, entrée, "
        "ou après (résultat ou date constatée : jamais une entrée d'un modèle). "
        "1 ADR = ADR20 de D-1. "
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
