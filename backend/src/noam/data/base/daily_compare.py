"""Compare Massive daily bars (day_aggs) with aggregates of the minute bars (P1-02, step B).

Aggregates per (ticker, session):
- A1 `rth`        : regular session without the close bar, [open, close[ (base/minute)
- A2 `rth_close`  : regular session with the close bar, [open, close] (base/minute)
- A3 `full_day`   : every raw minute bar of the file, 04:00-20:00 ET (raw/, read only)

O = first open, H = max high, L = min low, C = last close, V = sum of volumes.
Liquidity: DVOL20 = mean of close x volume (day_aggs) over the 20 previous XNYS
sessions (a missing session counts as 0), so it only uses data known before the session.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import polars as pl

from noam.data.base.minute import minute_partition, raw_minute_path, read_raw_aggs
from noam.data.ingest.layout import RawLayout

AGGREGATES: dict[str, str] = {
    "rth": "A1 séance sans 16:00",
    "rth_close": "A2 séance avec 16:00",
    "full_day": "A3 journée 04:00-20:00",
}
LIQUID_DVOL = 20e6
OHLCV = ("open", "high", "low", "close", "volume")
_REL_TOL = 1e-9


def raw_day_path(data_root: Path, session: date) -> Path:
    return (
        RawLayout(data_root).dataset_dir("day")
        / f"{session:%Y}"
        / f"{session:%m}"
        / f"{session.isoformat()}.csv.gz"
    )


def _agg_exprs() -> list[pl.Expr]:
    return [
        pl.col("open").sort_by("ts").first().alias("open"),
        pl.col("high").max().alias("high"),
        pl.col("low").min().alias("low"),
        pl.col("close").sort_by("ts").last().alias("close"),
        pl.col("volume").sum().alias("volume"),
        pl.len().alias("n_bars"),
    ]


def minute_aggregates(data_root: Path, session: date) -> dict[str, pl.DataFrame]:
    """A1, A2 (from base/minute) and A3 (from raw) for one session, keyed by aggregate name."""
    minute = pl.read_parquet(minute_partition(data_root, session)).with_columns(
        pl.col("ticker").cast(pl.String)
    )
    a2 = minute.group_by("ticker").agg(
        *_agg_exprs(),
        pl.col("volume").filter(pl.col("is_close_bar")).sum().alias("close_bar_volume"),
        *(
            pl.col(c).filter(pl.col("is_close_bar")).first().alias(f"close_bar_{c}")
            for c in ("open", "high", "low", "close")
        ),
    )
    a1 = minute.filter(~pl.col("is_close_bar")).group_by("ticker").agg(*_agg_exprs())
    raw = pl.from_arrow(read_raw_aggs(raw_minute_path(data_root, session)))
    assert isinstance(raw, pl.DataFrame)
    a3 = raw.rename({"window_start": "ts"}).group_by("ticker").agg(*_agg_exprs())
    return {"rth": a1, "rth_close": a2, "full_day": a3}


def read_day_aggs(data_root: Path, session: date) -> pl.DataFrame:
    table = read_raw_aggs(raw_day_path(data_root, session))
    df = pl.from_arrow(table)
    assert isinstance(df, pl.DataFrame)
    return df.select("ticker", "open", "high", "low", "close", "volume")


def xnys_sessions(start: date, end: date) -> list[date]:
    import exchange_calendars as xcals

    margin = timedelta(days=14)
    cal = xcals.get_calendar(
        "XNYS", start=(start - margin).isoformat(), end=(end + margin).isoformat()
    )
    return [ts.date() for ts in cal.sessions_in_range(start.isoformat(), end.isoformat())]


def dvol20(data_root: Path, sessions: Sequence[date]) -> pl.DataFrame:
    """(session, ticker, dvol20) for the target sessions, from the 20 previous sessions."""
    first = min(sessions)
    history = xnys_sessions(first - timedelta(days=45), max(sessions))
    frames = []
    for s in history:
        path = raw_day_path(data_root, s)
        if path.is_file():
            frames.append(
                read_day_aggs(data_root, s).select(
                    pl.lit(s).alias("session"),
                    "ticker",
                    (pl.col("close") * pl.col("volume")).alias("dollar_volume"),
                )
            )
    daily = pl.concat(frames)
    out = []
    for target in sessions:
        idx = history.index(target)
        window = history[max(0, idx - 20) : idx]
        dv = (
            daily.filter(pl.col("session").is_in(window))
            .group_by("ticker")
            .agg((pl.col("dollar_volume").sum() / 20).alias("dvol20"))
            .with_columns(pl.lit(target).alias("session"))
        )
        out.append(dv)
    return pl.concat(out).select("session", "ticker", "dvol20")


def build_comparison(data_root: Path, sessions: Sequence[date]) -> pl.DataFrame:
    """One row per (session, ticker, aggregate) joined with day_aggs (inner join on ticker)."""
    rows = []
    for session in sessions:
        day = read_day_aggs(data_root, session).rename(
            {c: f"day_{c}" for c in ("open", "high", "low", "close", "volume")}
        )
        for name, agg in minute_aggregates(data_root, session).items():
            joined = day.join(agg, on="ticker", how="inner").with_columns(
                pl.lit(session).alias("session"), pl.lit(name).alias("aggregate")
            )
            rows.append(joined)
    comparison = pl.concat(rows, how="diagonal")
    liquidity = dvol20(data_root, sessions)
    return comparison.join(liquidity, on=["session", "ticker"], how="left").with_columns(
        (pl.col("dvol20").fill_null(0.0) > LIQUID_DVOL).alias("liquid")
    )


# --- statistics ---------------------------------------------------------------------------


def _same(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    return (a - b).abs() <= _REL_TOL * pl.max_horizontal(pl.lit(1.0), b.abs())


@dataclass(frozen=True)
class AggregateStats:
    aggregate: str
    n: int
    same_open: float
    same_high: float
    same_low: float
    same_close: float
    day_high_above: float
    day_low_below: float
    close_diff_median: float
    close_diff_p95: float
    volume_ratio_p05: float
    volume_ratio_median: float
    volume_ratio_p95: float
    volume_within_01pct: float


def aggregate_stats(df: pl.DataFrame, aggregate: str) -> AggregateStats:
    sub = df.filter(pl.col("aggregate") == aggregate).with_columns(
        ((pl.col("day_close") / pl.col("close") - 1) * 100).abs().alias("close_diff_pct"),
        (pl.col("day_volume") / pl.col("volume")).alias("volume_ratio"),
    )
    s = sub.select(
        pl.len().alias("n"),
        _same(pl.col("day_open"), pl.col("open")).mean().alias("same_open"),
        _same(pl.col("day_high"), pl.col("high")).mean().alias("same_high"),
        _same(pl.col("day_low"), pl.col("low")).mean().alias("same_low"),
        _same(pl.col("day_close"), pl.col("close")).mean().alias("same_close"),
        (pl.col("day_high") > pl.col("high") * (1 + _REL_TOL)).mean().alias("day_high_above"),
        (pl.col("day_low") < pl.col("low") * (1 - _REL_TOL)).mean().alias("day_low_below"),
        pl.col("close_diff_pct").median().alias("close_diff_median"),
        pl.col("close_diff_pct").quantile(0.95).alias("close_diff_p95"),
        pl.col("volume_ratio").quantile(0.05).alias("volume_ratio_p05"),
        pl.col("volume_ratio").median().alias("volume_ratio_median"),
        pl.col("volume_ratio").quantile(0.95).alias("volume_ratio_p95"),
        ((pl.col("volume_ratio") - 1).abs() <= 0.001).mean().alias("volume_within_01pct"),
    ).row(0, named=True)
    values = {k: float(v) if v is not None else float("nan") for k, v in s.items() if k != "n"}
    return AggregateStats(aggregate=aggregate, n=int(s["n"]), **values)


def close_bar_share(df: pl.DataFrame) -> tuple[float, float]:
    """(median, p95) of the close-bar volume share in the regular-session volume (A2).

    A missing close bar counts as a share of 0.
    """
    sub = df.filter(pl.col("aggregate") == "rth_close", pl.col("volume") > 0).select(
        (pl.col("close_bar_volume") / pl.col("volume")).alias("share")
    )
    row = sub.select(
        pl.col("share").median().alias("median"), pl.col("share").quantile(0.95).alias("p95")
    ).row(0)
    return float(row[0] or 0.0), float(row[1] or 0.0)


def _pct(x: float) -> str:
    return f"{x * 100:6.2f} %"


def render_block(df: pl.DataFrame, title: str) -> list[str]:
    lines = [
        f"--- {title} : {df.filter(pl.col('aggregate') == 'rth').height:,} (ticker, séance) ---"
    ]
    lines.append(
        f"{'agrégat':<26}{'O =':>9}{'H =':>9}{'L =':>9}{'C =':>9}{'H day>':>9}{'L day<':>9}"
        f"{'|ΔC| méd':>10}{'|ΔC| p95':>10}{'V p05':>8}{'V méd':>8}{'V p95':>8}{'V±0,1%':>9}"
    )
    for name, label in AGGREGATES.items():
        s = aggregate_stats(df, name)
        lines.append(
            f"{label:<26}{_pct(s.same_open):>9}{_pct(s.same_high):>9}{_pct(s.same_low):>9}"
            f"{_pct(s.same_close):>9}{_pct(s.day_high_above):>9}{_pct(s.day_low_below):>9}"
            f"{s.close_diff_median:>9.4f}%{s.close_diff_p95:>9.4f}%"
            f"{s.volume_ratio_p05:>8.3f}{s.volume_ratio_median:>8.3f}{s.volume_ratio_p95:>8.3f}"
            f"{_pct(s.volume_within_01pct):>9}"
        )
    median, p95 = close_bar_share(df)
    lines.append(
        f"Part du volume de la barre de clôture dans le volume de séance (A2, 0 si absente) : "
        f"médiane {median * 100:.2f} %, p95 {p95 * 100:.2f} %"
    )
    return lines


_WIDE_INDEX = ["session", "ticker", *(f"day_{c}" for c in OHLCV), "dvol20", "liquid"]
_CLOSE_BAR = [f"close_bar_{c}" for c in OHLCV]


def wide(df: pl.DataFrame) -> pl.DataFrame:
    """One row per (session, ticker): day_*, <field>_<aggregate> and close_bar_* columns."""
    out = df.pivot(on="aggregate", index=_WIDE_INDEX, values=list(OHLCV))
    bars = df.filter(pl.col("aggregate") == "rth_close").select("session", "ticker", *_CLOSE_BAR)
    return out.join(bars, on=["session", "ticker"], how="left").with_columns(
        pl.when(pl.col("close_bar_open").is_null())
        .then(None)
        .otherwise(pl.col("close_bar_volume"))
        .alias("close_bar_volume")
    )


@dataclass(frozen=True)
class ExtendedStats:
    """Does day_aggs follow the regular session (A2) or the full day (A3)?"""

    high_cases: int  # A3 high above A2 high
    high_is_session: float
    high_is_full_day: float
    low_cases: int  # A3 low below A2 low
    low_is_session: float
    low_is_full_day: float
    volume_ge_full_day: float  # day volume >= A3 volume (-0.1 %)
    close_bar_present: float
    close_is_bar_open: float  # when the 16:00 bar exists
    close_in_bar_range: float
    close_bar_share_median: float  # when the 16:00 bar exists
    close_bar_share_p95: float
    close_is_rth_close_without_bar: float


def extended_stats(w: pl.DataFrame) -> ExtendedStats:
    def eq(a: str, b: str) -> pl.Expr:
        return _same(pl.col(a), pl.col(b))

    def mean(frame: pl.DataFrame, expr: pl.Expr) -> float:
        value = frame.select(expr.mean()).item() if frame.height else None
        return float(value) if value is not None else float("nan")

    hx = w.filter(pl.col("high_full_day") > pl.col("high_rth_close") * (1 + _REL_TOL))
    lx = w.filter(pl.col("low_full_day") < pl.col("low_rth_close") * (1 - _REL_TOL))
    has = w.filter(pl.col("close_bar_open").is_not_null())
    share = has.select(
        (pl.col("close_bar_volume") / pl.col("volume_rth_close")).median().alias("median"),
        (pl.col("close_bar_volume") / pl.col("volume_rth_close")).quantile(0.95).alias("p95"),
    ).row(0)
    in_range = (pl.col("day_close") >= pl.col("close_bar_low") * (1 - _REL_TOL)) & (
        pl.col("day_close") <= pl.col("close_bar_high") * (1 + _REL_TOL)
    )
    return ExtendedStats(
        high_cases=hx.height,
        high_is_session=mean(hx, eq("day_high", "high_rth_close")),
        high_is_full_day=mean(hx, eq("day_high", "high_full_day")),
        low_cases=lx.height,
        low_is_session=mean(lx, eq("day_low", "low_rth_close")),
        low_is_full_day=mean(lx, eq("day_low", "low_full_day")),
        volume_ge_full_day=mean(w, pl.col("day_volume") >= pl.col("volume_full_day") * 0.999),
        close_bar_present=has.height / w.height if w.height else float("nan"),
        close_is_bar_open=mean(has, eq("day_close", "close_bar_open")),
        close_in_bar_range=mean(has, in_range),
        close_bar_share_median=float(share[0]) if share[0] is not None else float("nan"),
        close_bar_share_p95=float(share[1]) if share[1] is not None else float("nan"),
        close_is_rth_close_without_bar=mean(
            w.filter(pl.col("close_bar_open").is_null()), eq("day_close", "close_rth")
        ),
    )


def render_extended(w: pl.DataFrame, title: str) -> list[str]:
    s = extended_stats(w)
    return [
        f"--- {title} : {w.height:,} (ticker, séance) ---",
        f"High journée > High séance : {s.high_cases:,} cas ; High day_aggs = séance "
        f"{_pct(s.high_is_session)}, = journée {_pct(s.high_is_full_day)}",
        f"Low journée < Low séance   : {s.low_cases:,} cas ; Low day_aggs = séance "
        f"{_pct(s.low_is_session)}, = journée {_pct(s.low_is_full_day)}",
        f"Volume day_aggs >= volume journée 04:00-20:00 : {_pct(s.volume_ge_full_day)}",
        f"Barre 16:00 présente : {_pct(s.close_bar_present)} ; quand présente : Close day_aggs = "
        f"Open 16:00 {_pct(s.close_is_bar_open)}, dans [Low, High] 16:00 "
        f"{_pct(s.close_in_bar_range)}, part de volume médiane {_pct(s.close_bar_share_median)}"
        f", p95 {_pct(s.close_bar_share_p95)}",
        f"Sans barre 16:00 : Close day_aggs = Close 15:59 {_pct(s.close_is_rth_close_without_bar)}",
    ]


def examples(w: pl.DataFrame, n: int = 5) -> pl.DataFrame:
    """Liquid (ticker, session), one per ticker, where the full day exceeds the session most."""
    score = pl.max_horizontal(
        pl.col("high_full_day") / pl.col("high_rth_close") - 1,
        1 - pl.col("low_full_day") / pl.col("low_rth_close"),
    )
    return (
        w.filter(pl.col("liquid"))
        .with_columns(score.alias("score"))
        .drop_nulls("score")
        .sort(["score", "session", "ticker"], descending=[True, False, False])
        .unique("ticker", keep="first", maintain_order=True)
        .head(n)
    )


def _example_line(label: str, row: dict[str, Any], prefix: str) -> str:
    o, h, lo, c, v = (row[f"{prefix}{f}" if prefix else f] for f in OHLCV)
    return f"  {label:<24}{o:>12.4f}{h:>12.4f}{lo:>12.4f}{c:>12.4f}{v:>16,.0f}"


def render_examples(ex: pl.DataFrame) -> list[str]:
    lines: list[str] = []
    for row in ex.iter_rows(named=True):
        lines.append(f"{row['ticker']} {row['session']} (DVOL20 {row['dvol20'] / 1e6:,.0f} M$)")
        lines.append(f"  {'':<24}{'Open':>12}{'High':>12}{'Low':>12}{'Close':>12}{'Volume':>16}")
        lines.append(_example_line("day_aggs", row, "day_"))
        for name, label in AGGREGATES.items():
            fields = {f: row[f"{f}_{name}"] for f in OHLCV}
            lines.append(_example_line(label, fields, ""))
        if row["close_bar_open"] is not None:
            lines.append(_example_line("barre 16:00 seule", row, "close_bar_"))
    return lines


def render_report(df: pl.DataFrame, periods: Mapping[str, Sequence[date]]) -> str:
    lines = [
        "Comparaison day_aggs Massive / agrégats de la minute",
        "Colonnes : part identique de O, H, L, C ; H day> = High day_aggs au-dessus de l'agrégat ;",
        "L day< = Low day_aggs en dessous ; |ΔC| = écart relatif de Close en % ;",
        "V = ratio Volume day_aggs / Volume agrégat ; V±0,1% = part des ratios à ±0,1 %.",
        f"Liquides : DVOL20 > {LIQUID_DVOL / 1e6:.0f} M$ "
        "(moyenne Close x Volume des 20 séances précédentes).",
        "",
    ]
    w = wide(df)
    for label, sessions in periods.items():
        sub = df.filter(pl.col("session").is_in(list(sessions)))
        lines += render_block(sub, f"{label} — tous les titres")
        lines += render_block(sub.filter(pl.col("liquid")), f"{label} — titres liquides")
        lines.append("")
    lines.append("day_aggs inclut-il le prémarket ou l'after-hours ? Barre de 16:00 et clôture :")
    for label, sessions in periods.items():
        sub = w.filter(pl.col("session").is_in(list(sessions)))
        lines += render_extended(sub, f"{label} — tous les titres")
        lines += render_extended(sub.filter(pl.col("liquid")), f"{label} — titres liquides")
    lines.append("")
    lines.append(
        "Exemples (titres liquides, un par titre, plus forts dépassements journée / séance) :"
    )
    lines += render_examples(examples(w))
    return "\n".join(lines)
