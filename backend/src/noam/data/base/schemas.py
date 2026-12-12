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
