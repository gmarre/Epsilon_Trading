"""Declared schemas of the Parquet base (`DATA_ROOT/base/`).

Bump a `*_SCHEMA_VERSION` whenever a schema or its content rules change: partitions
written with another version are no longer valid and are rebuilt.
"""

from __future__ import annotations

import pyarrow as pa

# --- base/minute/date=YYYY-MM-DD/part.parquet ---------------------------------------------
# Regular session only: bars whose start is in [session open, session close], both
# included, per the XNYS calendar (391 bars on a full day, 211 on a 13:00 early close).
# The bar starting at the close carries the closing auction (and some after-hours
# prints of that minute); it is flagged by `is_close_bar`.
MINUTE_SCHEMA_VERSION = 1
MINUTE_SCHEMA = pa.schema(
    [
        pa.field("ticker", pa.dictionary(pa.int32(), pa.string()), nullable=False),
        pa.field("ts", pa.timestamp("ns", tz="UTC"), nullable=False),  # bar start
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.float64(), nullable=False),  # Massive volumes can be fractional
        pa.field("transactions", pa.int64(), nullable=False),
        pa.field("is_close_bar", pa.bool_(), nullable=False),
    ]
)
MINUTE_ROW_GROUP_SIZE = 50_000

# Raw Massive flat-file columns (day and minute aggregates), read without any rounding.
RAW_AGG_COLUMN_TYPES: dict[str, pa.DataType] = {
    "ticker": pa.string(),
    "volume": pa.float64(),
    "open": pa.float64(),
    "close": pa.float64(),
    "high": pa.float64(),
    "low": pa.float64(),
    "window_start": pa.int64(),
    "transactions": pa.int64(),
}

# Key-value metadata stored in every partition footer (self-describing partitions).
META_PREFIX = "noam."

# --- base/daily_raw/year=YYYY/part.parquet --------------------------------------------------
# One row per (session, ticker), unadjusted, sorted by session then ticker (D44, D45).
# - source "day_aggs" (sessions up to 2026-12-04): open, high, low, close and volume are
#   Massive day_aggs: regular-session OHLC with the official close, volume consolidated
#   over the whole day.
# - source "minute" (from 2026-12-07, Massive day bars include the overnight session):
#   rebuilt from base/minute: open = first regular-session bar, high/low = bars before the
#   close bar, close = open of the close bar (closing auction) or else the last close
#   before it, volume = all raw minute bars 04:00-20:00 (under-estimates the consolidated
#   volume by about 7-17 %).
# - volume_rth: sum of base/minute volumes (regular session); null when the ticker has no
#   regular-session minute bar. n_bars: number of those bars.
# - high_rth / low_rth (D63): extremes of the regular-session minute bars after the quality
#   corrections (bad ticks, incidents; close bar included); null without minute bars.
#   When high exceeds high_rth by more than the tolerance of config/data_quality.yaml (1 %),
#   high becomes max(high_rth, open, close) and high_fixed is true; low symmetric. For the
#   "minute" source, *_fixed marks a high/low changed by the minute corrections. Open, close
#   and volume are never changed (D44).
DAILY_RAW_SCHEMA_VERSION = 2
DAILY_RAW_SCHEMA = pa.schema(
    [
        pa.field("session", pa.date32(), nullable=False),
        pa.field("ticker", pa.dictionary(pa.int32(), pa.string()), nullable=False),
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.float64(), nullable=False),  # V, consolidated (D45)
        pa.field("volume_rth", pa.float64(), nullable=True),  # V_RTH (D45)
        pa.field("n_bars", pa.int32(), nullable=False),
        pa.field("source", pa.dictionary(pa.int32(), pa.string()), nullable=False),
        pa.field("high_rth", pa.float64(), nullable=True),
        pa.field("low_rth", pa.float64(), nullable=True),
        pa.field("high_fixed", pa.bool_(), nullable=False),
        pa.field("low_fixed", pa.bool_(), nullable=False),
    ]
)
DAILY_RAW_ROW_GROUP_SIZE = 100_000

# --- base/quality/minute_corrections/year=YYYY/part.parquet (D63, ADR 0013) -----------------
# Corrections applied to base/minute when it is read; base/minute itself is never rewritten.
# field "high" / "low": the extreme is replaced by `corrected` (rule "bad_tick");
# field "bar": the whole bar is ignored (rule "incident:<id>", `corrected` null).
# instrument_id is informative (listings at build time); the read key is (ticker, ts).
QUALITY_SCHEMA_VERSION = 1
MINUTE_CORRECTIONS_SCHEMA = pa.schema(
    [
        pa.field("session", pa.date32(), nullable=False),
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("ts", pa.timestamp("ns", tz="UTC"), nullable=False),  # bar start
        pa.field("instrument_id", pa.string(), nullable=True),
        pa.field("field", pa.string(), nullable=False),  # high | low | bar
        pa.field("raw", pa.float64(), nullable=False),  # raw value (bar: its close)
        pa.field("corrected", pa.float64(), nullable=True),
        pa.field("rule", pa.string(), nullable=False),  # bad_tick | incident:<id>
        pa.field("threshold", pa.float64(), nullable=True),
    ]
)


# --- base/reference/ and base/daily_adj/ (P1-03, ADR 0008, ADR 0009) -------------------------
# instrument_id: stable id independent of the symbol (ADR 0008), e.g. "figi:BBG001SQCQC5".
REFERENCE_SCHEMA_VERSION = 5  # 5: one row per (instrument, session) in daily_adj

INSTRUMENTS_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("first_ticker", pa.string(), nullable=False),
        pa.field("last_ticker", pa.string(), nullable=False),
        pa.field("name", pa.string(), nullable=True),  # last known name
        pa.field("type", pa.string(), nullable=True),  # last known Massive type
        pa.field("cik", pa.string(), nullable=True),
        pa.field("composite_figi", pa.string(), nullable=True),
        pa.field("share_class_figi", pa.string(), nullable=True),
        pa.field("first_session", pa.date32(), nullable=False),  # first trade in daily_raw
        pa.field("last_session", pa.date32(), nullable=False),  # last trade in daily_raw
        pa.field("n_tickers", pa.int32(), nullable=False),
        pa.field("list_date", pa.date32(), nullable=True),  # Massive details
        pa.field("sic", pa.string(), nullable=True),  # current SIC, not point-in-time
        pa.field("sic_description", pa.string(), nullable=True),
    ]
)

# One row per (instrument, symbol): first and last trading session under that symbol.
LISTINGS_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("first_session", pa.date32(), nullable=False),
        pa.field("last_session", pa.date32(), nullable=False),
        pa.field("n_sessions", pa.int32(), nullable=False),
        pa.field("exchange", pa.string(), nullable=True),  # last known venue
        pa.field("type", pa.string(), nullable=True),  # last known Massive type
        pa.field("name", pa.string(), nullable=True),
    ]
)

SPLITS_SCHEMA = pa.schema(
    [
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("execution_date", pa.date32(), nullable=False),
        pa.field("split_from", pa.float64(), nullable=False),
        pa.field("split_to", pa.float64(), nullable=False),
        pa.field("adjustment_type", pa.string(), nullable=True),
        pa.field("ratio", pa.float64(), nullable=False),  # split_to / split_from
        pa.field("instrument_id", pa.string(), nullable=True),
        pa.field("session", pa.date32(), nullable=True),  # session where the split applies
        pa.field("offset", pa.int32(), nullable=True),  # sessions from the Massive date
        pa.field("open", pa.float64(), nullable=True),
        pa.field("prev_close", pa.float64(), nullable=True),
        pa.field("price_ratio", pa.float64(), nullable=True),  # prev_close / open
        pa.field("status", pa.string(), nullable=False),  # validated|small|rejected|unmapped
        pa.field("applied", pa.bool_(), nullable=False),
    ]
)

# base/reference/split_jumps.parquet: sessions whose raw close moved at a split ratio with
# the volume in the inverse ratio and no validated split within 2 sessions (jumps.py). Rises
# exclude the instrument from the universe for `excluded_sessions` universe sessions.
SPLIT_JUMPS_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("session", pa.date32(), nullable=False),
        pa.field("prev_session", pa.date32(), nullable=False),
        pa.field("prev_close", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("price_ratio", pa.float64(), nullable=False),  # close / prev_close (raw)
        pa.field("volume_ratio", pa.float64(), nullable=False),  # volume / prev volume (raw)
        pa.field("k", pa.float64(), nullable=False),  # matched split ratio
        pa.field("direction", pa.string(), nullable=False),  # up | down
        pa.field("in_universe", pa.bool_(), nullable=False),  # member on the jump session
        pa.field("excluded_sessions", pa.int32(), nullable=False),  # universe sessions removed
    ]
)

# Every (instrument, CIK) pair seen in the snapshots, with the first and last snapshot:
# a linked successor can carry the CIK of each issuer (SEC events are keyed by CIK).
INSTRUMENT_CIKS_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("cik", pa.string(), nullable=False),
        pa.field("first_snapshot", pa.date32(), nullable=False),
        pa.field("last_snapshot", pa.date32(), nullable=False),
    ]
)

# Successor securities under the same symbol (ADR 0008, rule 5): one row per candidate.
SUCCESSORS_SCHEMA = pa.schema(
    [
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("instrument_a", pa.string(), nullable=False),
        pa.field("instrument_b", pa.string(), nullable=False),
        pa.field("last_session_a", pa.date32(), nullable=False),
        pa.field("first_session_b", pa.date32(), nullable=False),
        pa.field("name_a", pa.string(), nullable=True),
        pa.field("name_b", pa.string(), nullable=True),
        pa.field("type_a", pa.string(), nullable=True),
        pa.field("type_b", pa.string(), nullable=True),
        pa.field("cik_a", pa.string(), nullable=True),
        pa.field("cik_b", pa.string(), nullable=True),
        pa.field("close_a", pa.float64(), nullable=True),
        pa.field("open_b", pa.float64(), nullable=True),
        pa.field("jump", pa.float64(), nullable=True),  # close_a / open_b
        pa.field("split_ratio", pa.float64(), nullable=True),  # split explaining the jump
        pa.field("bankruptcy_filing", pa.date32(), nullable=True),  # 8-K item 1.03
        pa.field("decision", pa.string(), nullable=False),  # linked_* or the blocking clue
    ]
)

# Universe MAR-001 / D13, one row per (session, instrument) member.
UNIVERSE_SCHEMA = pa.schema(
    [
        pa.field("session", pa.date32(), nullable=False),
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("exchange", pa.string(), nullable=False),
        pa.field("security_class", pa.string(), nullable=False),  # common | adr
    ]
)

# base/daily_adj/year=YYYY/part.parquet: daily_raw rows attributed to an instrument, with
# split-adjusted prices and volumes (scale of the last session) and the factor F(s);
# indicators at t use price x F(s) / F(t) (ADR 0009). Raw prices stay in daily_raw.
DAILY_ADJ_SCHEMA = pa.schema(
    [
        pa.field("session", pa.date32(), nullable=False),
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.float64(), nullable=False),
        pa.field("volume_rth", pa.float64(), nullable=True),
        pa.field("adj_factor", pa.float64(), nullable=False),  # F(s)
        pa.field("close_raw", pa.float64(), nullable=False),
    ]
)
DAILY_ADJ_ROW_GROUP_SIZE = 100_000

# --- base/market/ (P1-04) -----------------------------------------------------------------
MARKET_SCHEMA_VERSION = 1

# CBOE VIX index, one row per XNYS session (sessions missing from the CBOE file are absent).
VIX_SCHEMA = pa.schema(
    [
        pa.field("session", pa.date32(), nullable=False),
        pa.field("open", pa.float64(), nullable=True),
        pa.field("high", pa.float64(), nullable=True),
        pa.field("low", pa.float64(), nullable=True),
        pa.field("close", pa.float64(), nullable=False),
    ]
)

# Reference ETFs (SPY, QQQ, IWM, SPDR sector ETFs) from daily_adj: split-adjusted at the
# scale of the last session (ADR 0009), raw close kept.
PROXIES_SCHEMA = pa.schema(
    [
        pa.field("session", pa.date32(), nullable=False),
        pa.field("ticker", pa.string(), nullable=False),
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("open", pa.float64(), nullable=False),
        pa.field("high", pa.float64(), nullable=False),
        pa.field("low", pa.float64(), nullable=False),
        pa.field("close", pa.float64(), nullable=False),
        pa.field("volume", pa.float64(), nullable=False),
        pa.field("volume_rth", pa.float64(), nullable=True),
        pa.field("adj_factor", pa.float64(), nullable=False),
        pa.field("close_raw", pa.float64(), nullable=False),
    ]
)

# --- events/ (P1-05) ----------------------------------------------------------------------
EVENTS_SCHEMA_VERSION = 2

# Earnings announcements (8-K item 2.02), one row per (instrument, announcement session).
EARNINGS_SCHEMA = pa.schema(
    [
        pa.field("instrument_id", pa.string(), nullable=False),
        pa.field("cik", pa.string(), nullable=False),
        pa.field("session", pa.date32(), nullable=False),  # session of the announcement
        pa.field("reaction_session", pa.date32(), nullable=False),  # first session to react
        pa.field("timing", pa.string(), nullable=False),  # before_open|during_session|...
        pa.field("accepted_at", pa.timestamp("us", tz="UTC"), nullable=True),
        pa.field("filing_date", pa.date32(), nullable=False),
        pa.field("form", pa.string(), nullable=False),  # 8-K | 10-Q | 10-K | 6-K
        pa.field("accession", pa.string(), nullable=False),
        pa.field("source", pa.string(), nullable=False),  # 8k_202 | 10q_proxy | 6k_exhibit
        pa.field("proxy", pa.bool_(), nullable=False),  # approximate date (10q_proxy only)
    ]
)
