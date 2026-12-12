"""Raw data ingestion (formerly the S1 kit).

- `flatfiles`: Massive flat files (day and minute aggregates) over S3.
- `reference`: Massive reference data (tickers, types, splits, monthly snapshots).
- `free_sources`: CBOE VIX history and SEC EDGAR bulk files.
- `integrity`: integrity report of the raw archive.
- `connections`: pre-flight check of every source.

`DATA_ROOT/raw/` is append-only: existing files are never modified or deleted,
except a file whose size differs from the source when `--repair` is given.
"""
