"""Measures of a candidate at the close of D-1 (D83, ADR 0032).

Every measure is a Polars expression over the daily rows of one instrument, in the
split-adjusted space, evaluated on the row of D-1: it reads this row and the rows before it,
never a later one (tests/unit/lab/test_measures.py). Units: distances, rises and slopes are
divided by the ADR20 of D-1, so that 1 is an ordinary daily range of the stock. Each value is
a ratio: it does not depend on the split factor.

The impulse at the scale n is the last leg « pivot low -> pivot high »: the pivot high is
strictly above the n Highs before it and the two Highs after it (TEC-001 confirms a pivot with
two sessions, D61: a tie breaks it), the pivot low is the last pivot of the same kind on the
Lows that comes before the pivot high.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

from noam.features import library as lib
from noam.features.expr.compiler import Program, compile_expression
from noam.lab.columns import Column

WINDOWS = (3, 5, 10, 15, 20)
CONFIRMATION = 2  # sessions after a pivot before it is known (TEC-001)
REFERENCE_SCALE = 10  # impulse the ranges, bodies and volumes of the windows are compared to
HIGH_WINDOWS = (3, 5, 20, 252)  # 252: 52 weeks
SMA_WINDOWS = (10, 20, 50)
TREND_WINDOWS = (20, 50)  # moving averages whose slope is measured
TREND_SESSIONS = 5
CLOSE_SESSIONS = 5
UPDOWN_SESSIONS = 20
# D86, measures added for candidates_v3
WICK_WINDOWS = (3, 5)
R2_WINDOWS = (20, 50)
EFFICIENCY_SESSIONS = 20
STAIR_SESSIONS = 30  # window where the breakouts of small consolidations are counted
STAIR_LOOKBACK = 5  # a breakout closes above the highest body of the 5 sessions before it
STAIR_NARROW = 3  # after 3 narrow sessions: each range under the ADR20 known before it
DRY_SESSIONS = 5


@dataclass(frozen=True)
class Measure:
    column: Column
    expr: pl.Expr


def _adr() -> pl.Expr:
    adr = lib.adr(20)
    return pl.when(adr > 0).then(adr)


def _pct_in_adr(pct: pl.Expr) -> pl.Expr:
    return pct / _adr()


def range_pct() -> pl.Expr:
    low = pl.col(lib.LOW)
    return pl.when(low > 0).then(100.0 * (pl.col(lib.HIGH) / low - 1.0))


def body_pct() -> pl.Expr:
    o = pl.col(lib.OPEN)
    return pl.when(o > 0).then(100.0 * (pl.col(lib.CLOSE) / o - 1.0).abs())


def upper_wick_pct() -> pl.Expr:
    """Upper wick of each session, 100 x (H / max(O, C) - 1)."""
    top = pl.max_horizontal(pl.col(lib.OPEN), pl.col(lib.CLOSE))
    return pl.when(top > 0).then(100.0 * (pl.col(lib.HIGH) / top - 1.0))


def r_squared(values: Sequence[pl.Expr]) -> pl.Expr:
    """R² of the least squares line through `values`, the oldest first; null when one of them
    is missing or when they are all equal."""
    n = len(values)
    centre = (n - 1) / 2.0
    sxx = sum((i - centre) ** 2 for i in range(n))
    total, cross = pl.lit(0.0), pl.lit(0.0)
    for i, y in enumerate(values):
        total = total + y
        cross = cross + (i - centre) * y
    mean = total / n
    squares = pl.lit(0.0)
    for y in values:
        squares = squares + (y - mean) ** 2
    explained = cross * cross / sxx
    return pl.when(squares > 0).then(pl.min_horizontal(explained / squares, pl.lit(1.0)))


def stair_breakouts() -> pl.Expr:
    """1 on a session that closes above the highest body of the STAIR_LOOKBACK sessions before
    it, after STAIR_NARROW sessions whose range is each under the ADR20 known before it."""
    body_top = pl.max_horizontal(pl.col(lib.OPEN), pl.col(lib.CLOSE))
    above = pl.col(lib.CLOSE) > lib.rolling_max(body_top, STAIR_LOOKBACK).shift(1)
    narrow = [range_pct().shift(k) < lib.adr(20).shift(k + 1) for k in range(1, STAIR_NARROW + 1)]
    return pl.all_horizontal([above, *narrow]).cast(pl.Int32)


def close_position() -> pl.Expr:
    """(C - L) / (H - L) of each session: 1 at its high; null when H = L."""
    high, low = pl.col(lib.HIGH), pl.col(lib.LOW)
    return pl.when(high > low).then((pl.col(lib.CLOSE) - low) / (high - low))


def regression(values: Sequence[pl.Expr]) -> tuple[pl.Expr, pl.Expr]:
    """(slope per session, standard deviation of the residuals) of the least squares line
    through `values`, the oldest first; null when one of them is missing."""
    n = len(values)
    centre = (n - 1) / 2.0
    sxx = sum((i - centre) ** 2 for i in range(n))
    total, cross, squares = pl.lit(0.0), pl.lit(0.0), pl.lit(0.0)
    for i, y in enumerate(values):
        total = total + y
        cross = cross + (i - centre) * y
    mean = total / n
    for y in values:
        squares = squares + (y - mean) ** 2
    slope = cross / sxx
    residual = pl.max_horizontal(squares - slope * cross, pl.lit(0.0))
    return slope, pl.when(squares.is_not_null()).then((residual / n).sqrt())


@dataclass(frozen=True)
class Leg:
    """Last leg at one scale, known at the evaluated session (null without one)."""

    top: pl.Expr  # adjusted High of the pivot high
    bottom: pl.Expr  # adjusted Low of the pivot low
    top_at: pl.Expr  # row index of the pivot high
    bottom_at: pl.Expr

    @property
    def duration(self) -> pl.Expr:
        return self.top_at - self.bottom_at


def _pivot(x: pl.Expr, left: int) -> pl.Expr:
    centre = x.shift(CONFIRMATION)
    sides = [centre > x.shift(CONFIRMATION + k) for k in range(1, left + 1)]
    sides += [centre > x.shift(CONFIRMATION - k) for k in range(1, CONFIRMATION + 1)]
    return pl.all_horizontal(sides).fill_null(False)


def last_leg(scale: int) -> Leg:
    high, low = pl.col(lib.HIGH), pl.col(lib.LOW)
    is_top, is_bottom = _pivot(high, scale), _pivot(-low, scale)

    def at_top(x: pl.Expr) -> pl.Expr:
        return pl.when(is_top).then(x).forward_fill()

    def at_bottom(x: pl.Expr) -> pl.Expr:
        # the last pivot low strictly before the pivot high: confirmed the day before at most
        known = pl.when(is_bottom).then(x.shift(CONFIRMATION)).forward_fill().shift(1)
        return at_top(known)

    index = lib.row_index()
    has = at_bottom(index).is_not_null()
    return Leg(
        top=pl.when(has).then(at_top(high.shift(CONFIRMATION))),
        bottom=at_bottom(low),
        top_at=pl.when(has).then(at_top(index.shift(CONFIRMATION))),
        bottom_at=at_bottom(index),
    )


def leg_mean(x: pl.Expr, scale: int) -> pl.Expr:
    """Mean of x over the sessions of the last leg: after the pivot low, up to the pivot high."""
    high, low = pl.col(lib.HIGH), pl.col(lib.LOW)
    is_top, is_bottom = _pivot(high, scale), _pivot(-low, scale)
    total = x.fill_null(0.0).cum_sum().shift(CONFIRMATION)
    at_low = pl.when(is_bottom).then(total).forward_fill().shift(1)
    gained = pl.when(is_top).then(total - at_low).forward_fill()
    return gained / last_leg(scale).duration


def daily_measures() -> list[Measure]:
    """The measures computed from the rows of the instrument alone."""
    out: list[Measure] = []

    def add(name: str, group: str, unit: str, text: str, expr: pl.Expr) -> None:
        out.append(Measure(Column(name, group, unit, text), expr))

    close, volume = pl.col(lib.CLOSE), pl.col(lib.VOLUME)
    high, low = pl.col(lib.HIGH), pl.col(lib.LOW)

    group = "impulsion"
    index = lib.row_index()
    for n in WINDOWS:
        leg = last_leg(n)
        scale = (
            f"échelle {n} : pivots au-delà des {n} séances qui précèdent, confirmés en 2 séances"
        )
        add(
            f"imp{n}_rise_adr",
            group,
            "ADR",
            f"Hausse de la dernière jambe creux pivot → sommet pivot ({scale})",
            _pct_in_adr(100.0 * (leg.top / leg.bottom - 1.0)),
        )
        add(
            f"imp{n}_days",
            group,
            "séances",
            f"Durée de la jambe, du creux au sommet ({scale})",
            leg.duration.cast(pl.Float64),
        )
        add(
            f"imp{n}_age",
            group,
            "séances",
            f"Séances écoulées depuis le sommet de la jambe, D-1 compris ({scale})",
            (index - leg.top_at).cast(pl.Float64),
        )
        add(
            f"imp{n}_top_dist_adr",
            group,
            "ADR",
            "Distance de la clôture au sommet de la jambe ; négative si la clôture est "
            f"au-dessus ({scale})",
            _pct_in_adr(100.0 * (leg.top / close - 1.0)),
        )

    group = "canal"
    for n in WINDOWS:
        relative = [close.shift(k) / close - 1.0 for k in range(n - 1, -1, -1)]
        slope, deviation = regression(relative)
        add(
            f"chan{n}_slope_adr",
            group,
            "ADR par séance",
            f"Pente de la droite de régression des {n} dernières clôtures",
            _pct_in_adr(100.0 * slope),
        )
        add(
            f"chan{n}_width_adr",
            group,
            "ADR",
            f"Écart-type des résidus autour de cette droite, {n} dernières clôtures",
            _pct_in_adr(100.0 * deviation),
        )

    group = "resserrement"
    leg_text = f"séances de la jambe d'échelle {REFERENCE_SCALE}"
    leg_range = leg_mean(range_pct(), REFERENCE_SCALE)
    leg_body = leg_mean(body_pct(), REFERENCE_SCALE)
    for n in WINDOWS:
        add(
            f"range{n}_to_imp",
            group,
            "rapport",
            f"Amplitude moyenne (100 x (H/L - 1)) des {n} dernières séances / celle des {leg_text}",
            _ratio(lib.sma(range_pct(), n), leg_range),
        )
        add(
            f"body{n}_to_imp",
            group,
            "rapport",
            f"Corps moyen (100 x |C/O - 1|) des {n} dernières séances / celui des {leg_text}",
            _ratio(lib.sma(body_pct(), n), leg_body),
        )
    for n in (4, 7):
        add(
            f"nr{n}",
            group,
            "vrai/faux",
            f"NR{n} strict : amplitude H - L de D-1 sous celle des {n - 1} séances précédentes",
            lib.narrow_range(n),
        )
    add(
        "inside_bar",
        group,
        "vrai/faux",
        "Bougie de D-1 incluse dans la précédente : H ≤ H de D-2 et L ≥ L de D-2",
        (high <= high.shift(1)) & (low >= low.shift(1)),
    )

    group = "volume"
    leg_volume = leg_mean(volume, REFERENCE_SCALE)
    for n in WINDOWS:
        mean = lib.sma(volume, n)
        slope, _ = regression([volume.shift(k) for k in range(n - 1, -1, -1)])
        add(
            f"vol{n}_slope",
            group,
            "part par séance",
            f"Pente de la régression du volume sur {n} séances / volume moyen de ces séances",
            _ratio(slope, mean),
        )
        add(
            f"vol{n}_to_imp",
            group,
            "rapport",
            f"Volume moyen des {n} dernières séances / celui des {leg_text}",
            _ratio(mean, leg_volume),
        )
        add(
            f"vol{n}_to_avg50",
            group,
            "rapport",
            f"Volume moyen des {n} dernières séances / AVGV50",
            _ratio(mean, lib.sma(volume, 50)),
        )
    add(
        f"vol{DRY_SESSIONS}_min_to_avg50",
        group,
        "rapport",
        f"Plus petit volume des {DRY_SESSIONS} dernières séances / AVGV50 (assèchement, D86)",
        _ratio(lib.rolling_min(volume, DRY_SESSIONS), lib.sma(volume, 50)),
    )
    add(
        f"updown{UPDOWN_SESSIONS}_vol",
        group,
        "rapport",
        f"Volume moyen des séances en hausse (C > O) / celui des séances en baisse (C < O), "
        f"{UPDOWN_SESSIONS} dernières séances (définition de TEC-007)",
        lib.updown(UPDOWN_SESSIONS),
    )

    group = "position"
    for n in HIGH_WINDOWS:
        add(
            f"high{n}_dist_adr",
            group,
            "ADR",
            f"Distance de la clôture au plus haut des {n} dernières séances",
            _pct_in_adr(100.0 * (lib.rolling_max(high, n) / close - 1.0)),
        )
    for n in SMA_WINDOWS:
        add(
            f"sma{n}_dist_adr",
            group,
            "ADR",
            f"Distance de la clôture à sa SMA{n} ; positive si la clôture est au-dessus",
            _pct_in_adr(100.0 * (close / lib.sma(close, n) - 1.0)),
        )
    for n in TREND_WINDOWS:
        average = lib.sma(close, n)
        add(
            f"sma{n}_slope_adr",
            group,
            "ADR par séance",
            f"Pente de la SMA{n} sur {TREND_SESSIONS} séances : sa variation depuis "
            f"{TREND_SESSIONS} séances, divisée par {TREND_SESSIONS}",
            _pct_in_adr(100.0 * (average / average.shift(TREND_SESSIONS) - 1.0)) / TREND_SESSIONS,
        )
    add(
        f"close_pos{CLOSE_SESSIONS}",
        group,
        "part",
        "Position de la clôture dans la bougie, (C - L) / (H - L), en moyenne sur "
        f"{CLOSE_SESSIONS} séances ; 1 = au plus haut",
        lib.sma(close_position(), CLOSE_SESSIONS),
    )

    group = "mèches"
    wick = upper_wick_pct()
    leg_wick = leg_mean(wick, REFERENCE_SCALE)
    for n in WICK_WINDOWS:
        add(
            f"wick{n}_adr",
            group,
            "ADR",
            f"Mèche haute moyenne, 100 x (H / max(O, C) - 1), des {n} dernières séances (D86)",
            _pct_in_adr(lib.sma(wick, n)),
        )
        add(
            f"wick{n}_to_imp",
            group,
            "rapport",
            f"Mèche haute moyenne des {n} dernières séances / celle des {leg_text} (D86)",
            _ratio(lib.sma(wick, n), leg_wick),
        )

    group = "tendance"
    for n in R2_WINDOWS:
        add(
            f"r2_{n}",
            group,
            "part",
            f"R² de la droite de régression des {n} dernières clôtures ; 1 = alignées (D86)",
            r_squared([close.shift(k) / close for k in range(n - 1, -1, -1)]),
        )
    moves = lib.rolling_sum((close - close.shift(1)).abs(), EFFICIENCY_SESSIONS)
    add(
        f"er{EFFICIENCY_SESSIONS}",
        group,
        "part",
        f"Ratio d'efficacité sur {EFFICIENCY_SESSIONS} séances : |C - C il y a "
        f"{EFFICIENCY_SESSIONS} séances| / somme des |variations| ; 1 = sans retour (D86)",
        _ratio((close - close.shift(EFFICIENCY_SESSIONS)).abs(), moves),
    )
    add(
        f"stair{STAIR_SESSIONS}",
        group,
        "nombre",
        f"Escalier : cassures de petites consolidations sur les {STAIR_SESSIONS} dernières "
        f"séances, D-1 comprise ; une cassure = clôture au-dessus du plus haut corps des "
        f"{STAIR_LOOKBACK} séances précédentes, après {STAIR_NARROW} séances dont l'amplitude "
        "est chacune sous l'ADR20 connu la veille (D86)",
        lib.rolling_sum(stair_breakouts(), STAIR_SESSIONS).cast(pl.Float64),
    )
    return out


def _ratio(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    return pl.when(b > 0).then(a / b)


# Measures written in the expression language: (column, expression).
LANGUAGE_MEASURES: tuple[tuple[Column, str], ...] = (
    (Column("rs25", "contexte", "%", "RS25 : surperformance sur le SPY en 25 séances"), "RS25"),
    (
        Column("ext50", "contexte", "ATR14", "EXT50 : extension au-dessus de la SMA50 (DEC 01)"),
        "EXT50",
    ),
    (
        Column("adr20", "contexte", "%", "ADR20 : amplitude quotidienne moyenne sur 20 séances"),
        "ADR20",
    ),
    (
        Column("mom_rating", "contexte", "percentile", "Rating de momentum 1-3-6 mois (MOM-002)"),
        "MOM_RATING",
    ),
    (Column("rsi14", "contexte", "points", "RSI14 de Wilder (TEC-004)"), "RSI14"),
    (Column("close_d1", "contexte", "USD", "Clôture de D-1, prix coté ce jour-là"), "C"),
    (
        Column("dvol20", "contexte", "USD", "Volume en dollars moyen sur 20 séances (MAR-002)"),
        "DVOL20",
    ),
    (
        Column(
            "mkt_cap",
            "contexte",
            "USD",
            "Capitalisation (D69) : actions du dernier dépôt EDGAR connu à D-1 x clôture de D-1 ; "
            "inconnue sans dépôt récent",
        ),
        "MKT_CAP",
    ),
)


def language_programs() -> dict[str, Program]:
    return {c.name: compile_expression(text, "daily") for c, text in LANGUAGE_MEASURES}


def measure_columns() -> list[Column]:
    return [m.column for m in daily_measures()] + [c for c, _ in LANGUAGE_MEASURES]


def with_daily_measures(frame: pl.DataFrame) -> pl.DataFrame:
    """`frame` (prepared rows, `features.evaluate.prepare`) with one column per measure."""
    return frame.with_columns(
        [m.expr.over(lib.GROUP).alias(m.column.name) for m in daily_measures()]
    )
