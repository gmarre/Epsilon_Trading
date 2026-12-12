"""Per-year report of the Parquet base (base/minute and base/daily_raw), read-only."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow.parquet as pq

from noam.data.base.daily_raw import daily_raw_dir
from noam.data.base.minute import PART_NAME, minute_base_dir
from noam.data.ingest.runlog import human_size


@dataclass(frozen=True)
class MinuteYear:
    year: int
    partitions: int
    rows: int
    bytes: int


def minute_by_year(data_root: Path) -> dict[int, MinuteYear]:
    """Partitions, rows (from footers) and size of base/minute, by year."""
    acc: dict[int, list[int]] = {}
    for part in sorted(minute_base_dir(data_root).glob(f"date=*/{PART_NAME}")):
        year = date.fromisoformat(part.parent.name.removeprefix("date=")).year
        a = acc.setdefault(year, [0, 0, 0])
        a[0] += 1
        a[1] += pq.read_metadata(part).num_rows
        a[2] += part.stat().st_size
    return {y: MinuteYear(y, *a) for y, a in acc.items()}


def daily_by_year(data_root: Path) -> pl.DataFrame:
    """One row per year of base/daily_raw with session and ticker counts."""
    parts = sorted(daily_raw_dir(data_root).glob(f"year=*/{PART_NAME}"))
    if not parts:
        return pl.DataFrame()
    frames: list[pl.DataFrame] = []
    for part in parts:
        df = pl.read_parquet(part, columns=["session", "ticker", "volume_rth", "source"])
        per_session = df.group_by("session").agg(
            pl.len().alias("tickers"), pl.col("volume_rth").is_not_null().sum().alias("with_rth")
        )
        frames.append(
            pl.DataFrame(
                {
                    "year": [int(part.parent.name.removeprefix("year="))],
                    "sessions": [per_session.height],
                    "first": [df["session"].min()],
                    "last": [df["session"].max()],
                    "tickers_min": [per_session["tickers"].min()],
                    "tickers_median": [per_session["tickers"].median()],
                    "tickers_max": [per_session["tickers"].max()],
                    "with_rth_median": [per_session["with_rth"].median()],
                    "rows": [df.height],
                    "rows_minute_source": [(df["source"].cast(pl.String) == "minute").sum()],
                    "rows_without_rth": [df["volume_rth"].is_null().sum()],
                    "bytes": [part.stat().st_size],
                }
            )
        )
    return pl.concat(frames)


def render_base_report(data_root: Path) -> str:
    minute = minute_by_year(data_root)
    daily = daily_by_year(data_root)
    lines = [
        "Base Parquet par année",
        "",
        "base/minute (séance normale, barre de 16:00 incluse) :",
        f"{'année':<7}{'séances':>9}{'lignes':>16}{'lignes/séance':>15}{'taille':>12}",
    ]
    for y in sorted(minute):
        m = minute[y]
        lines.append(
            f"{y:<7}{m.partitions:>9}{m.rows:>16,}{m.rows // max(m.partitions, 1):>15,}"
            f"{human_size(m.bytes):>12}"
        )
    if minute:
        total = sum(m.rows for m in minute.values())
        size = sum(m.bytes for m in minute.values())
        n = sum(m.partitions for m in minute.values())
        lines.append(f"{'total':<7}{n:>9}{total:>16,}{total // n:>15,}{human_size(size):>12}")
    lines += [
        "",
        "base/daily_raw (titres par séance : min / médiane / max ; avec V_RTH = titres ayant",
        "au moins une barre minute de séance ; source minute à partir du 2026-12-07) :",
        f"{'année':<7}{'séances':>9}{'première':>12}{'dernière':>12}{'titres/séance':>22}"
        f"{'avec V_RTH':>12}{'lignes':>13}{'src minute':>12}{'sans V_RTH':>12}{'taille':>11}",
    ]
    for r in daily.iter_rows(named=True):
        spread = f"{r['tickers_min']:,} / {r['tickers_median']:,.0f} / {r['tickers_max']:,}"
        lines.append(
            f"{r['year']:<7}{r['sessions']:>9}{r['first']!s:>12}{r['last']!s:>12}{spread:>22}"
            f"{r['with_rth_median']:>12,.0f}{r['rows']:>13,}{r['rows_minute_source']:>12,}"
            f"{r['rows_without_rth']:>12,}{human_size(r['bytes']):>11}"
        )
    if daily.height:
        lines.append(
            f"{'total':<7}{daily['sessions'].sum():>9}{'':>12}{'':>12}{'':>22}{'':>12}"
            f"{daily['rows'].sum():>13,}{daily['rows_minute_source'].sum():>12,}"
            f"{daily['rows_without_rth'].sum():>12,}{human_size(int(daily['bytes'].sum())):>11}"
        )
    return "\n".join(lines)
