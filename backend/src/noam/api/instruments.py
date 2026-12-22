"""Read-only views of an instrument for the Data screen: search, card, bars (ADR 0020).

Prices come from the base, never recomputed:

- `session` (shown as raw, as traded): each bar at the scale of its session. Daily: the
  adjusted rows put back at that scale (x close_raw / close); the range fix of D63 is already
  in the daily base. Intraday: `base/minute` with the corrections of D63 applied
  (`read_clean_minute`), each corrected bar marked `corrected`. A bar has a single raw value:
  there is no separate scale for the values before the corrections, listed in the card.
- `adjusted` (continuous): daily from `base/daily_adj` (split-adjusted to the scale of the last
  session, ADR 0009); intraday: session prices divided by the product of the later validated
  splits.

Intraday bars come by window (`from`, a few sessions): ten years of minutes do not fit a
response.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from threading import Lock
from typing import Any, Literal, cast

import polars as pl

from noam.api.market import MarketNotFound, MarketViews
from noam.core.calendar import TradingCalendar
from noam.data.base.minute import minute_partition
from noam.data.base.quality import corrections_partition, read_clean_minute, read_corrections
from noam.data.events.earnings import earnings_path
from noam.data.reference.build import daily_adj_partition, reference_dir, universe_partition
from noam.engine.session_note import off_watchlist_ids, watchlist_expr
from noam.features.store import bucket_of

Timeframe = Literal["1d", "5m", "1m"]
Prices = Literal["session", "adjusted"]

SEARCH_LIMIT = 30
WINDOW_SESSIONS: dict[str, int] = {"5m": 5, "1m": 1}
MAX_WINDOW_SESSIONS = 20
MAX_CORRECTIONS = 500
DAILY_COLUMNS = ("session", "ticker", "open", "high", "low", "close", "volume", "close_raw")
DAILY_CACHE = 16
REASONS = {"bad_tick": "bad tick minute (D63)", "bar": "barre écartée (D63)"}


class InstrumentNotFound(LookupError):
    pass


@dataclass(frozen=True)
class _Tables:
    stamp: tuple[float, float]
    instruments: pl.DataFrame
    listings: pl.DataFrame
    data_first: date | None
    data_last: date | None


class InstrumentViews:
    def __init__(self, data_root: Path, market: MarketViews) -> None:
        self.data_root = data_root
        self.market = market
        self._tables: _Tables | None = None
        self._daily_cache: dict[str, pl.DataFrame] = {}
        self._lock = Lock()

    @property
    def calendar(self) -> TradingCalendar:
        return self.market.calendar

    # --- reference tables, cached while the files do not change ----------------------------

    def _reference(self) -> _Tables:
        ref = reference_dir(self.data_root)
        paths = (ref / "instruments.parquet", ref / "listings.parquet")
        if not all(p.is_file() for p in paths):
            raise InstrumentNotFound(
                "référentiel absent (base/reference) : lancez `noam data build reference`"
            )
        stamp = (paths[0].stat().st_mtime, paths[1].stat().st_mtime)
        with self._lock:
            if self._tables is not None and self._tables.stamp == stamp:
                return self._tables
        instruments = pl.read_parquet(paths[0])
        listings = pl.read_parquet(paths[1]).sort("instrument_id", "last_session")
        tables = _Tables(
            stamp,
            instruments,
            listings,
            cast(date | None, instruments.get_column("first_session").min()),
            cast(date | None, instruments.get_column("last_session").max()),
        )
        with self._lock:
            self._tables = tables
        return tables

    def _row(self, instrument_id: str) -> dict[str, Any]:
        rows = self._reference().instruments.filter(pl.col("instrument_id") == instrument_id)
        if rows.height == 0:
            raise InstrumentNotFound(f"instrument {instrument_id} introuvable")
        return rows.row(0, named=True)

    def _listings(self, instrument_id: str) -> pl.DataFrame:
        return self._reference().listings.filter(pl.col("instrument_id") == instrument_id)

    # --- GET /instruments?q= ----------------------------------------------------------------

    def search(self, query: str, limit: int = SEARCH_LIMIT) -> list[dict[str, Any]]:
        t = self._reference()
        q = query.strip().upper()
        last = t.listings.group_by("instrument_id").agg(
            pl.col("exchange").last().alias("exchange"),
            pl.col("ticker").alias("tickers"),
        )
        rows = t.instruments.join(last, on="instrument_id", how="left")
        if q:
            ticker_hit = pl.col("tickers").list.eval(pl.element().str.starts_with(q)).list.any()
            rows = rows.filter(
                ticker_hit | pl.col("name").str.to_uppercase().str.contains(q, literal=True)
            ).with_columns(
                (pl.col("last_ticker") == q).alias("__exact"),
                pl.col("tickers").list.contains(q).alias("__any"),
                pl.col("last_ticker").str.starts_with(q).alias("__prefix"),
            )
            rows = rows.sort(
                ["__exact", "__any", "__prefix", "last_session", "last_ticker"],
                descending=[True, True, True, True, False],
            )
        else:
            rows = rows.sort(["last_session", "last_ticker"], descending=[True, False])
        return [
            {
                "id": r["instrument_id"],
                "symbol": r["last_ticker"],
                "name": r["name"] or "",
                "exchange": r["exchange"] or "",
                "type": r["type"],
                "delisted_at": _delisted(r["last_session"], t.data_last),
            }
            for r in rows.head(limit).iter_rows(named=True)
        ]

    # --- GET /instruments/{id} --------------------------------------------------------------

    def detail(self, instrument_id: str, strategy_id: str | None = None) -> dict[str, Any]:
        t = self._reference()
        r = self._row(instrument_id)
        listings = self._listings(instrument_id)
        exchange = listings.get_column("exchange").drop_nulls()
        first, last = cast(date, r["first_session"]), cast(date, r["last_session"])
        list_date = cast(date | None, r["list_date"])
        span = {"from": first, "to": last}
        return {
            "id": instrument_id,
            "symbol": r["last_ticker"],
            "name": r["name"] or "",
            "exchange": str(exchange[-1]) if exchange.len() else "",
            "type": r["type"] or "",
            "cik": r["cik"],
            "tickers": [
                {"symbol": s, "from": f, "to": u}
                for s, f, u in listings.select("ticker", "first_session", "last_session")
                .sort("first_session")
                .iter_rows()
            ],
            "listed_since": list_date or first,
            "listed_before_data": first == t.data_first
            and (list_date is None or list_date < first),
            "delisted_at": _delisted(last, t.data_last),
            "sic": f"{r['sic']} · {r['sic_description'] or ''}".rstrip(" ·") if r["sic"] else None,
            "dvol20": self._dvol20(instrument_id, last),
            "splits": self._splits(instrument_id),
            "earnings": self._earnings(instrument_id),
            "corrections": self._corrections(instrument_id, first, last),
            "coverage": {"1d": span, "5m": span, "1m": span},
            "funnel": self._presence(instrument_id, strategy_id),
        }

    def _dvol20(self, instrument_id: str, last: date) -> float | None:
        stored = self._daily_from_store_cached(instrument_id)
        if stored is not None:
            tail = stored.tail(20)
            value = tail.select((pl.col("close") * pl.col("volume")).mean()).item()
            return None if value is None else round(float(value), 0)
        frames: list[pl.DataFrame] = []
        for year in (last.year, last.year - 1):
            path = daily_adj_partition(self.data_root, year)
            if path.is_file():
                frames.append(
                    pl.scan_parquet(path)
                    .filter(pl.col("instrument_id") == instrument_id)
                    .select("session", "close", "volume")
                    .collect()
                )
        if not frames:
            return None
        rows = pl.concat(frames).sort("session").tail(20)
        if rows.height == 0:
            return None
        value = rows.select((pl.col("close") * pl.col("volume")).mean()).item()
        return None if value is None else round(float(value), 0)

    def _split_rows(self, instrument_id: str) -> pl.DataFrame:
        path = reference_dir(self.data_root) / "splits.parquet"
        if not path.is_file():
            return pl.DataFrame(schema={"session": pl.Date, "split_from": pl.Float64})
        return (
            pl.scan_parquet(path)
            .filter((pl.col("instrument_id") == instrument_id) & pl.col("applied"))
            .select("session", "split_from", "split_to", "ratio")
            .sort("session")
            .collect()
        )

    def _splits(self, instrument_id: str) -> list[dict[str, Any]]:
        return [
            {"date": s, "ratio": f"{_num(to)}:{_num(fr)}", "factor": ratio}
            for s, fr, to, ratio in self._split_rows(instrument_id).iter_rows()
        ]

    def _earnings(self, instrument_id: str) -> list[dict[str, Any]]:
        path = earnings_path(self.data_root)
        if not path.is_file():
            return []
        rows = (
            pl.scan_parquet(path)
            .filter(pl.col("instrument_id") == instrument_id)
            .select("session", "form", "timing")
            .sort("session")
            .collect()
        )
        return [{"date": s, "form": str(f), "timing": t} for s, f, t in rows.iter_rows()]

    def _corrections(self, instrument_id: str, first: date, last: date) -> list[dict[str, Any]]:
        frames: list[pl.DataFrame] = []
        for year in range(first.year, last.year + 1):
            if corrections_partition(self.data_root, year).is_file():
                frames.append(
                    read_corrections(self.data_root, year).filter(
                        pl.col("instrument_id") == instrument_id
                    )
                )
        if not frames:
            return []
        # a dropped bar (`field` = bar) has no corrected value: only replaced extremes here
        rows = pl.concat(frames).filter(pl.col("field") != "bar").sort("ts").tail(MAX_CORRECTIONS)
        return [
            {
                "date": r["session"],
                "time": _iso(r["ts"]),
                "field": r["field"],
                "raw": r["raw"],
                "corrected": r["corrected"],
                "reason": _reason(str(r["rule"])),
            }
            for r in rows.iter_rows(named=True)
        ]

    def _presence(self, instrument_id: str, strategy_id: str | None) -> list[dict[str, Any]]:
        """Runs of sessions at each level of the funnel, over the pass A output shown in
        the Market screen."""
        try:
            view, output = self.market.resolve(strategy_id)
        except MarketNotFound:
            return []
        sessions = cast(
            list[date],
            pl.read_parquet(output.sessions_path, columns=["session"])
            .get_column("session")
            .sort()
            .to_list(),
        )
        log = (
            pl.scan_parquet(output.log_path)
            .filter(pl.col("instrument_id") == instrument_id)
            .select(
                "session",
                "actionable",
                watchlist_expr(off_watchlist_ids(view.strategy)).alias("in"),
            )
            .collect()
        )
        level: dict[date, str] = {}
        stored = self._daily_from_store_cached(instrument_id)
        if stored is not None:
            days = stored.filter(pl.col("in_universe").fill_null(False)).get_column("session")
            level.update(dict.fromkeys(cast(list[date], days.to_list()), "universe"))
        for year in range(output.start.year, output.end.year + 1):
            if stored is not None:
                break
            path = universe_partition(self.data_root, year)
            if path.is_file():
                days = (
                    pl.scan_parquet(path)
                    .filter(pl.col("instrument_id") == instrument_id)
                    .select("session")
                    .collect()
                    .get_column("session")
                )
                level.update(dict.fromkeys(cast(list[date], days.to_list()), "universe"))
        for day, actionable, in_watchlist in log.iter_rows():
            if actionable or in_watchlist:
                level[day] = "actionable" if actionable else "watchlist"
            else:  # found by a `watchlist: false` scan only (D79)
                level.setdefault(day, "universe")
        out: list[dict[str, Any]] = []
        for day in sessions:
            current = level.get(day)
            if current is None:
                continue
            if out and out[-1]["level"] == current and out[-1]["__next"] == day:
                out[-1]["to"] = day
            else:
                out.append({"from": day, "to": day, "level": current})
            out[-1]["__next"] = _next(sessions, day)
        for item in out:
            item.pop("__next", None)
        return out

    # --- GET /instruments/{id}/bars ---------------------------------------------------------

    def bars(
        self,
        instrument_id: str,
        tf: Timeframe,
        prices: Prices,
        start: date | None = None,
        sessions: int | None = None,
    ) -> dict[str, Any]:
        r = self._row(instrument_id)
        first, last = cast(date, r["first_session"]), cast(date, r["last_session"])
        if tf == "1d":
            rows = self._daily(instrument_id, prices, first, last)
        else:
            n = min(sessions or WINDOW_SESSIONS[tf], MAX_WINDOW_SESSIONS)
            days = self._window(first, last, start, n)
            rows = self._intraday(instrument_id, tf, prices, days)
        return {
            "instrument_id": instrument_id,
            "symbol": r["last_ticker"],
            "tf": tf,
            "prices": prices,
            "bars": rows,
        }

    def _stores(self) -> list[Path]:
        """Built feature stores, the one of the Market output first: their buckets hold the
        daily rows of the extended universe by instrument (fast to read)."""
        root = self.data_root / "features"
        if not root.is_dir():
            return []
        built = sorted(
            (d for d in root.iterdir() if (d / "DONE.json").is_file()),
            key=lambda d: (d / "DONE.json").stat().st_mtime,
            reverse=True,
        )
        try:
            _, output = self.market.resolve(None)
            named = root / (output.feature_store or "")
            if named in built:
                built.remove(named)
                built.insert(0, named)
        except MarketNotFound:
            pass
        return built[:2]

    def _daily_rows(self, instrument_id: str) -> pl.DataFrame:
        """Daily rows split-adjusted to today with the factor F of each session
        (session price = adjusted / F, ADR 0009), `in_universe` when known."""
        with self._lock:
            if instrument_id in self._daily_cache:
                return self._daily_cache[instrument_id]
        rows = self._daily_from_store(instrument_id)
        if rows is None:
            rows = self._daily_from_base(instrument_id)
        with self._lock:
            self._daily_cache[instrument_id] = rows
            while len(self._daily_cache) > DAILY_CACHE:
                self._daily_cache.pop(next(iter(self._daily_cache)))
        return rows

    def _daily_from_store(self, instrument_id: str) -> pl.DataFrame | None:
        bucket = bucket_of(instrument_id)
        for folder in self._stores():
            path = folder / "buckets" / f"bucket={bucket:02d}.parquet"
            if not path.is_file():
                continue
            rows = (
                pl.scan_parquet(path)
                .filter(pl.col("instrument_id") == instrument_id)
                .select(*DAILY_COLUMNS[:7], pl.col("adj_factor").alias("factor"), "in_universe")
                .collect()
            )
            if rows.height:
                return rows.sort("session")
        return None

    def _daily_from_base(self, instrument_id: str) -> pl.DataFrame:
        r = self._row(instrument_id)
        first, last = cast(date, r["first_session"]), cast(date, r["last_session"])
        frames: list[pl.DataFrame] = []
        for year in range(first.year, last.year + 1):
            path = daily_adj_partition(self.data_root, year)
            if path.is_file():
                frames.append(
                    pl.scan_parquet(path)
                    .filter(pl.col("instrument_id") == instrument_id)
                    .select(
                        *DAILY_COLUMNS[:7],
                        (pl.col("close") / pl.col("close_raw")).alias("factor"),
                        pl.lit(None, pl.Boolean).alias("in_universe"),
                    )
                    .collect()
                )
        if not frames:
            return pl.DataFrame(
                schema={
                    "session": pl.Date,
                    "factor": pl.Float64,
                    **dict.fromkeys(("open", "high", "low", "close", "volume"), pl.Float64),
                }
            )
        return pl.concat(frames, how="vertical_relaxed").sort("session")

    def _daily_from_store_cached(self, instrument_id: str) -> pl.DataFrame | None:
        """The store rows of an instrument (cached), None outside the extended universe:
        the card never waits for a scan of the whole daily base."""
        with self._lock:
            cached = self._daily_cache.get(instrument_id)
        if cached is not None:
            return cached if cached["in_universe"].null_count() == 0 else None
        rows = self._daily_from_store(instrument_id)
        if rows is not None:
            with self._lock:
                self._daily_cache[instrument_id] = rows
        return rows

    def _daily(self, instrument_id: str, prices: Prices, first: date, last: date) -> list[Any]:
        rows = self._daily_rows(instrument_id)
        if rows.height == 0:
            return []
        fixed = {c["date"] for c in self._corrections(instrument_id, first, last)}
        if prices != "adjusted":
            # each session at its own scale. The range fix of D63 is already in the daily
            # base; a session with a corrected minute bar is marked.
            f = pl.col("factor")
            rows = rows.with_columns(
                *[(pl.col(c) / f).alias(c) for c in ("open", "high", "low", "close")],
                (pl.col("volume") * f).alias("volume"),
            )
        return [
            {
                "time": s.isoformat(),
                "open": _price(o),
                "high": _price(h),
                "low": _price(lo),
                "close": _price(c),
                "volume": round(v or 0),
                "corrected": s in fixed,
            }
            for s, o, h, lo, c, v in rows.select(
                "session", "open", "high", "low", "close", "volume"
            ).iter_rows()
        ]

    def _window(self, first: date, last: date, start: date | None, n: int) -> list[date]:
        cal = self.calendar
        if start is None:
            days = cal.sessions_in_range(max(first, _back(last, n)), last)
            return days[-n:]
        begin = max(first, start)
        if begin > last:
            return []
        return cal.sessions_in_range(begin, min(last, _ahead(begin, n)))[:n]

    def _ticker_at(self, instrument_id: str, day: date) -> str | None:
        rows = self._listings(instrument_id).filter(
            (pl.col("first_session") <= day) & (pl.col("last_session") >= day)
        )
        return None if rows.height == 0 else str(rows.get_column("ticker")[-1])

    def _intraday(
        self, instrument_id: str, tf: Timeframe, prices: Prices, days: list[date]
    ) -> list[Any]:
        splits = self._split_rows(instrument_id) if prices == "adjusted" else None
        corrections: dict[int, pl.DataFrame] = {}
        out: list[Any] = []
        for day in days:
            ticker = self._ticker_at(instrument_id, day)
            if ticker is None or not minute_partition(self.data_root, day).is_file():
                continue
            if day.year not in corrections:
                corrections[day.year] = read_corrections(self.data_root, day.year)
            bars = read_clean_minute(self.data_root, day, corrections[day.year], tickers=[ticker])
            if "is_close_bar" in bars.columns:
                bars = bars.filter(~pl.col("is_close_bar").fill_null(False))
            bars = bars.sort("ts").select(
                "ts", "open", "high", "low", "close", "volume", "corrected"
            )
            if tf == "5m":
                bars = bars.group_by_dynamic("ts", every="5m", closed="left", label="left").agg(
                    pl.col("open").first(),
                    pl.col("high").max(),
                    pl.col("low").min(),
                    pl.col("close").last(),
                    pl.col("volume").sum(),
                    pl.col("corrected").any(),
                )
            divisor = 1.0
            if splits is not None and splits.height:
                later = splits.filter(pl.col("session") > day).get_column("ratio")
                for ratio in later.to_list():
                    divisor *= float(ratio)
            for ts, o, h, lo, c, v, k in bars.iter_rows():
                out.append(
                    {
                        "time": _iso(ts),
                        "open": o / divisor,
                        "high": h / divisor,
                        "low": lo / divisor,
                        "close": c / divisor,
                        "volume": round((v or 0) * divisor),
                        "corrected": bool(k),
                    }
                )
        return out


def _delisted(last: date, data_last: date | None) -> date | None:
    return last if data_last is not None and last < data_last else None


def _num(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else f"{value:g}"


def _iso(ts: datetime) -> str:
    utc = ts.astimezone(UTC) if ts.tzinfo else ts.replace(tzinfo=UTC)
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _next(sessions: list[date], day: date) -> date | None:
    i = bisect_right(sessions, day)
    return sessions[i] if i < len(sessions) else None


def _back(day: date, n: int) -> date:
    return day - timedelta(days=2 * n + 7)


def _ahead(day: date, n: int) -> date:
    return day + timedelta(days=2 * n + 7)


def _price(value: float | None) -> float | None:
    return None if value is None else round(value, 6)


def _reason(rule: str) -> str:
    if rule.startswith("incident:"):
        return f"incident {rule.removeprefix('incident:')} (D63)"
    return REASONS.get(rule, rule)
