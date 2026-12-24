"""Build base/reference (instruments, listings, splits, sic, universe) and base/daily_adj.

Three passes over daily_raw, one year at a time (memory):

1. attribute every (session, symbol) to an instrument (snapshots, ADR 0008), then link the
   successor securities that take a symbol over on the next session (rule 5);
2. map and check the splits against the attributed raw prices; cumulative factors F(s);
3. write daily_adj (ADR 0009) and the MAR-001 universe, year by year; then keep one row
   per (instrument, session) in daily_adj (one_row.py, data_issues.md § 14).

Everything here is regenerable from raw/ and base/daily_raw.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import polars as pl
import pyarrow as pa

from noam.data.base.daily_compare import xnys_sessions
from noam.data.base.daily_raw import daily_partition
from noam.data.base.minute import write_partition
from noam.data.base.schemas import (
    DAILY_ADJ_ROW_GROUP_SIZE,
    DAILY_ADJ_SCHEMA,
    INSTRUMENT_CIKS_SCHEMA,
    INSTRUMENTS_SCHEMA,
    LISTINGS_SCHEMA,
    META_PREFIX,
    REFERENCE_SCHEMA_VERSION,
    SPLIT_JUMPS_SCHEMA,
    SPLITS_SCHEMA,
    SUCCESSORS_SCHEMA,
    UNIVERSE_SCHEMA,
)
from noam.data.ingest.layout import RawLayout
from noam.data.ingest.runlog import human_duration
from noam.data.memory import describe_peak_memory
from noam.data.reference import jumps, sources, successors
from noam.data.reference.attribution import attribute, switch_boundaries
from noam.data.reference.classify import (
    DEFAULT_CLASSES,
    DEFAULT_EXCHANGES,
    INCLUDE_WHEN_ISSUED,
    SPAC_SIC,
    security_class_expr,
    spac_name_expr,
    test_symbol_expr,
    when_issued_expr,
)
from noam.data.reference.identity import assign_instruments, smooth_transient
from noam.data.reference.one_row import KEY, choose, duplicated
from noam.data.reference.snapshots import load_snapshots, snapshot_files
from noam.data.reference.splits import factor_steps, map_and_check, raw_splits, with_factors

DAILY_COLUMNS = ["session", "ticker", "open", "high", "low", "close", "volume", "volume_rth"]


def reference_dir(data_root: Path) -> Path:
    return data_root / "base" / "reference"


def universe_partition(data_root: Path, year: int) -> Path:
    return reference_dir(data_root) / "universe" / f"year={year}" / "part.parquet"


def daily_adj_partition(data_root: Path, year: int) -> Path:
    return data_root / "base" / "daily_adj" / f"year={year}" / "part.parquet"


@dataclass
class YearStats:
    year: int
    sessions: int = 0
    members_min: int = 0
    members_median: float = 0.0
    members_max: int = 0
    instruments: int = 0  # distinct members over the year
    excluded: dict[str, int] = field(default_factory=dict)  # distinct instruments per reason
    spac_instrument_sessions: int = 0
    unattributed_rows: int = 0
    switch_unknown_rows: int = 0
    daily_adj_rows: int = 0
    duplicate_rows_dropped: int = 0  # one row per (instrument, session), one_row.py


@dataclass
class BuildResult:
    skipped: bool
    years: list[YearStats]
    instruments: int = 0
    multi_ticker_instruments: int = 0
    reused_tickers: int = 0
    smoothed: dict[str, int] = field(default_factory=dict)
    splits_status: dict[str, int] = field(default_factory=dict)
    rejected_splits: pl.DataFrame | None = None
    successors: pl.DataFrame | None = None
    shifted_splits: pl.DataFrame | None = None
    split_jumps: pl.DataFrame | None = None
    split_jump_sessions: int = 0
    seconds: float = 0.0


def _inputs(layout: RawLayout, years: Sequence[int]) -> list[Path]:
    run = sources.api_run(layout)
    paths = list(snapshot_files(layout).values())
    if run is not None:
        paths += sorted(p for p in run.rglob("*") if p.is_file())
    paths += sorted(layout.sec_dir.glob("*_submissions.zip"))[-1:]
    paths += [daily_partition(layout.data_root, y) for y in years]
    return paths


def fingerprint(paths: Sequence[Path]) -> str:
    digest = hashlib.sha256(f"schema={REFERENCE_SCHEMA_VERSION}".encode())
    for path in paths:
        size = path.stat().st_size if path.exists() else -1
        digest.update(f"{path.name}:{size}\n".encode())
    return digest.hexdigest()


def _write(
    df: pl.DataFrame,
    schema: pa.Schema,
    path: Path,
    meta: dict[str, str],
    row_group_size: int = 100_000,
) -> None:
    table = df.select(schema.names).to_arrow().cast(schema)
    write_partition(
        table,
        path,
        {f"{META_PREFIX}{k}": v for k, v in meta.items()},
        row_group_size=row_group_size,
        dictionary_columns=(),
    )


def _read_meta(path: Path) -> dict[str, str]:
    import pyarrow.parquet as pq

    if not path.is_file():
        return {}
    kv = pq.read_metadata(path).metadata or {}
    return {k.decode().removeprefix(META_PREFIX): v.decode() for k, v in kv.items()}


def _read_daily(data_root: Path, year: int) -> pl.DataFrame:
    return pl.read_parquet(daily_partition(data_root, year), columns=DAILY_COLUMNS).with_columns(
        pl.col("ticker").cast(pl.String)
    )


def _merge_listings(parts: pl.DataFrame) -> pl.DataFrame:
    """One row per (instrument, symbol) from partial (instrument, symbol) spans."""
    return (
        parts.sort("first_session")
        .group_by("instrument_id", "ticker")
        .agg(
            pl.col("first_session").min(),
            pl.col("last_session").max(),
            pl.col("n_sessions").sum().cast(pl.Int32),
            pl.col("exchange").last(),
            pl.col("type").last(),
            pl.col("name").last(),
        )
        .sort("instrument_id", "first_session")
    )


def _list_dates(details: pl.DataFrame) -> pl.DataFrame:
    return (
        details.filter(pl.col("list_date").is_not_null())
        .select("ticker", "share_class_figi", "cik", "list_date")
        .unique(["ticker", "share_class_figi", "cik"], keep="first")
    )


def build_reference(
    data_root: Path,
    years: Sequence[int],
    *,
    exchanges: Sequence[str] = DEFAULT_EXCHANGES,
    classes: Sequence[str] = DEFAULT_CLASSES,
    include_when_issued: bool = INCLUDE_WHEN_ISSUED,
    split_jump_sessions: int = jumps.EXCLUSION_SESSIONS,
    force: bool = False,
    log: logging.Logger,
) -> BuildResult:
    started = time.monotonic()
    layout = RawLayout(data_root)
    out = reference_dir(data_root)
    print_key = fingerprint(_inputs(layout, years))
    params = (
        f"exchanges={','.join(exchanges)};classes={','.join(classes)};"
        f"when_issued={include_when_issued};split_jump_sessions={split_jump_sessions}"
    )
    marker = out / "instruments.parquet"
    meta_now = _read_meta(marker)
    if (
        not force
        and meta_now.get("inputs_sha256") == print_key
        and meta_now.get("params") == params
    ):
        log.info("Référentiel à jour (entrées inchangées) : rien à refaire.")
        return BuildResult(skipped=True, years=[])

    log.info("Instantanés et identité des instruments…")
    snaps = assign_instruments(load_snapshots(layout))
    snaps = smooth_transient(smooth_transient(snaps, "type"), "exchange")
    smoothed = {c: int(snaps[f"{c}_smoothed"].sum()) for c in ("type", "exchange")}
    log.info(
        "  anomalies transitoires lissées : type %d lignes, place %d lignes",
        smoothed["type"],
        smoothed["exchange"],
    )
    details = sources.load_details(layout)
    events = sources.load_events(layout)
    boundaries = switch_boundaries(snaps, events, _list_dates(details))
    log.info(
        "  %d lignes d'instantanés, %d instruments ; %d détails, %d événements ; "
        "%d changements de société dans le mois, dont %d datés.",
        snaps.height,
        snaps["instrument_id"].n_unique(),
        details.height,
        events.height,
        boundaries.height,
        boundaries["switch"].is_not_null().sum(),
    )

    # pass 1: attribution, slim trades for the splits, listing aggregates
    log.info("Passe 1 : attribution des séances…")
    trades: list[pl.DataFrame] = []
    listing_parts: list[pl.DataFrame] = []
    stats = {y: YearStats(y) for y in years}
    for year in years:
        attributed = attribute(_read_daily(data_root, year), snaps, boundaries)
        stats[year].unattributed_rows = int(attributed["instrument_id"].null_count())
        stats[year].switch_unknown_rows = int(attributed["switch_unknown"].sum())
        known = attributed.filter(pl.col("instrument_id").is_not_null())
        trades.append(
            known.select(
                "session",
                pl.col("ticker").cast(pl.Categorical),
                pl.col("instrument_id").cast(pl.Categorical),
                "open",
                "close",
            )
        )
        listing_parts.append(
            known.sort("session")
            .group_by("instrument_id", "ticker")
            .agg(
                pl.col("session").min().alias("first_session"),
                pl.col("session").max().alias("last_session"),
                pl.len().alias("n_sessions"),
                pl.col("exchange").last(),
                pl.col("type").last(),
                pl.col("name").last(),
            )
        )
        log.info(
            "  %d : %d lignes, %d non attribuées",
            year,
            attributed.height,
            stats[year].unattributed_rows,
        )
    listings = _merge_listings(pl.concat(listing_parts))
    log.info("  %s", describe_peak_memory())
    all_trades = pl.concat(trades).with_columns(
        pl.col("ticker").cast(pl.String), pl.col("instrument_id").cast(pl.String)
    )
    del trades
    split_path, split_rows = sources.latest_splits(layout)
    splits = raw_splits(split_rows)

    # successor securities under the same symbol (ADR 0008, rule 5)
    log.info("Titres successeurs sous le même symbole…")
    sessions = xnys_sessions(date(min(years), 1, 1), date(max(years), 12, 31))
    pairs = successors.candidates(listings, sessions)
    pair_ids = pl.concat([pairs["instrument_a"], pairs["instrument_b"]]).to_list()
    pair_ciks = snaps.filter(
        pl.col("instrument_id").is_in(pair_ids)
        & security_class_expr("type").is_in(["common", "adr"])
    )["cik"].drop_nulls()
    decisions = successors.evaluate(
        pairs,
        snaps,
        all_trades,
        splits.with_columns(ratio=pl.col("split_to") / pl.col("split_from")),
        sources.sec_bankruptcy_filings(layout, pair_ciks.unique().to_list()),
        sessions,
    )
    mapping = successors.links(decisions)
    snaps = successors.remap(snaps, mapping)
    all_trades = successors.remap(all_trades, mapping)
    listings = _merge_listings(successors.remap(listings, mapping))
    log.info(
        "  %d candidats ; %s",
        decisions.height,
        dict(sorted(decisions.group_by("decision").len().iter_rows())),
    )
    log.info("  %s", describe_peak_memory())

    # pass 2: splits
    log.info("Passe 2 : splits…")
    checked = map_and_check(splits, all_trades)
    del all_trades
    steps = factor_steps(checked)
    status_counts = dict(checked.group_by("status").len().iter_rows())
    log.info("  %s : %s", split_path.name, status_counts)
    log.info("  %s", describe_peak_memory())

    # instruments and SIC
    ciks = snaps["cik"].drop_nulls().unique().to_list()
    sic = sources.sec_sic(layout, ciks)
    instruments = _instruments(snaps, listings, details, sic)
    spac_ciks = set(sic.filter(pl.col("sic") == SPAC_SIC)["cik"].to_list())
    unit_issuers = (
        snaps.filter(pl.col("type") == "UNIT")
        .select("snap_date", "cik")
        .drop_nulls()
        .unique()
        .with_columns(unit_sibling=pl.lit(True))
    )

    # pass 3: daily_adj and universe
    log.info("Passe 3 : daily_adj et univers…")
    meta = {
        "schema_version": str(REFERENCE_SCHEMA_VERSION),
        "inputs_sha256": print_key,
        "params": params,
        "splits_source": split_path.name,
    }
    carry = pl.DataFrame()
    index = jumps.session_index(sessions)
    jump_carry = pl.DataFrame()
    found_jumps: list[pl.DataFrame] = []
    removed: list[pl.DataFrame] = []
    for year in years:
        attributed = attribute(_read_daily(data_root, year), snaps, boundaries).filter(
            pl.col("instrument_id").is_not_null()
        )
        year_jumps, jump_carry = jumps.detect(attributed, jump_carry)
        found_jumps.append(jumps.unexplained(year_jumps, checked, index))
        adj = (
            with_factors(attributed, steps)
            .with_columns(
                close_raw=pl.col("close"),
                open=pl.col("open") * pl.col("adj_factor"),
                high=pl.col("high") * pl.col("adj_factor"),
                low=pl.col("low") * pl.col("adj_factor"),
                close=pl.col("close") * pl.col("adj_factor"),
                volume=pl.col("volume") / pl.col("adj_factor"),
                volume_rth=pl.col("volume_rth") / pl.col("adj_factor"),
            )
            .sort("session", "instrument_id")
        )
        _write(
            adj,
            DAILY_ADJ_SCHEMA,
            daily_adj_partition(data_root, year),
            {**meta, "year": str(year), "rows": str(adj.height)},
            row_group_size=DAILY_ADJ_ROW_GROUP_SIZE,
        )
        stats[year].daily_adj_rows = adj.height

        state = attributed.select(
            "session", "ticker", "instrument_id", "name", "type", "exchange", "cik", "snap_date"
        )
        if carry.height:
            state = pl.concat([carry, state])
        members, excluded, spac_sessions = _universe_year(
            year,
            listings,
            state,
            spac_ciks,
            unit_issuers,
            exchanges,
            classes,
            include_when_issued,
        )
        carry = (
            state.sort("session").group_by("instrument_id", "ticker").last().select(state.columns)
        )
        # Rises at a split ratio without a validated split: out of the universe (jumps.py).
        out_pairs = jumps.excluded_sessions(
            pl.concat([f.select("instrument_id", "session", "direction") for f in found_jumps]),
            index,
            split_jump_sessions,
        )
        dropped = members.join(out_pairs, on=["instrument_id", "session"], how="semi")
        members = members.join(out_pairs, on=["instrument_id", "session"], how="anti")
        excluded["saut_split"] = dropped["instrument_id"].n_unique()
        removed.append(dropped.select("instrument_id", "session"))
        found_jumps[-1] = (
            found_jumps[-1]
            .join(
                members.select("instrument_id", "session", in_universe=pl.lit(True)).vstack(
                    dropped.select("instrument_id", "session", in_universe=pl.lit(True))
                ),
                on=["instrument_id", "session"],
                how="left",
            )
            .with_columns(pl.col("in_universe").fill_null(False))
        )
        _write(
            members,
            UNIVERSE_SCHEMA,
            universe_partition(data_root, year),
            {**meta, "year": str(year), "rows": str(members.height)},
        )
        per_session = members.group_by("session").len()["len"]
        s = stats[year]
        s.sessions = per_session.len()
        s.members_min = int(per_session.min() or 0)  # type: ignore[arg-type]
        s.members_median = float(per_session.median() or 0)  # type: ignore[arg-type]
        s.members_max = int(per_session.max() or 0)  # type: ignore[arg-type]
        s.instruments = members["instrument_id"].n_unique()
        s.excluded = excluded
        s.spac_instrument_sessions = spac_sessions
        log.info(
            "  %d : univers %d / %.0f / %d titres par séance",
            year,
            s.members_min,
            s.members_median,
            s.members_max,
        )

    log.info("Une ligne par titre et par séance dans daily_adj…")
    dropped_rows = _one_row_daily_adj(data_root, years, meta)
    for year, n in dropped_rows.items():
        stats[year].daily_adj_rows -= n
        stats[year].duplicate_rows_dropped = n
    log.info("  lignes retirées : %s", dropped_rows or "aucune")

    split_jumps = _jump_table(
        pl.concat(found_jumps), pl.concat(removed), index, split_jump_sessions
    )
    _write(split_jumps, SPLIT_JUMPS_SCHEMA, out / "split_jumps.parquet", meta)
    _write(listings, LISTINGS_SCHEMA, out / "listings.parquet", meta)
    _write(checked, SPLITS_SCHEMA, out / "splits.parquet", meta)
    _write(decisions, SUCCESSORS_SCHEMA, out / "successors.parquet", meta)
    _write(_instrument_ciks(snaps), INSTRUMENT_CIKS_SCHEMA, out / "instrument_ciks.parquet", meta)
    _write(
        sic, pa.schema([pa.field(c, pa.string()) for c in sic.columns]), out / "sic.parquet", meta
    )
    _write(instruments, INSTRUMENTS_SCHEMA, marker, meta)  # written last: build marker

    ticker_counts = listings.group_by("instrument_id").len()
    return BuildResult(
        skipped=False,
        years=[stats[y] for y in years],
        instruments=instruments.height,
        multi_ticker_instruments=ticker_counts.filter(pl.col("len") > 1).height,
        reused_tickers=listings.group_by("ticker").len().filter(pl.col("len") > 1).height,
        smoothed=smoothed,
        splits_status=status_counts,
        rejected_splits=checked.filter(pl.col("status") == "rejected"),
        successors=decisions,
        shifted_splits=checked.filter(pl.col("offset").fill_null(0) != 0),
        split_jumps=split_jumps,
        split_jump_sessions=split_jump_sessions,
        seconds=time.monotonic() - started,
    )


def _one_row_daily_adj(
    data_root: Path, years: Sequence[int], meta: dict[str, str]
) -> dict[int, int]:
    """Keep one row per (instrument, session) in the daily_adj partitions just written
    (one_row.py, data_issues.md § 14); rows dropped per year. Run once every year is
    written: the symbol an instrument keeps may only show in the next year."""
    adj_paths = [daily_adj_partition(data_root, y) for y in years]
    adj = pl.scan_parquet(adj_paths)
    ids = adj.group_by(KEY).len().filter(pl.col("len") > 1).select("instrument_id").unique()
    rows = adj.select(*KEY, "ticker", "volume").join(ids, on="instrument_id").collect()
    if rows.height == 0:
        return {}
    universe = (
        pl.scan_parquet([universe_partition(data_root, y) for y in years])
        .select(*KEY, "ticker")
        .join(ids, on="instrument_id")
        .collect()
    )
    kept = choose(rows, universe)
    drop = duplicated(rows).join(kept.select(*KEY, "ticker"), on=[*KEY, "ticker"], how="anti")
    out: dict[int, int] = {}
    for year, path in zip(years, adj_paths, strict=True):
        part = drop.filter(pl.col("session").dt.year() == year).select(*KEY, "ticker")
        if part.height == 0:
            continue
        adj_year = pl.read_parquet(path).join(part, on=[*KEY, "ticker"], how="anti")
        _write(
            adj_year,
            DAILY_ADJ_SCHEMA,
            path,
            {**meta, "year": str(year), "rows": str(adj_year.height)},
            row_group_size=DAILY_ADJ_ROW_GROUP_SIZE,
        )
        out[year] = part.height
    return out


def _jump_table(
    found: pl.DataFrame, removed: pl.DataFrame, index: pl.DataFrame, exclusion_sessions: int
) -> pl.DataFrame:
    """Jumps with the number of universe sessions each rise removed."""
    indexed = found.join(index, on="session", how="left").with_row_index("jump")
    rises = indexed.filter(pl.col("direction") == "up")
    counts = (
        rises.select("jump", "instrument_id", "k_session")
        .join(removed.join(index, on="session"), on="instrument_id", suffix="_out")
        .filter(
            pl.col("k_session_out").is_between(
                pl.col("k_session"), pl.col("k_session") + exclusion_sessions
            )
        )
        .group_by("jump")
        .len("excluded_sessions")
    )
    return (
        indexed.join(counts, on="jump", how="left")
        .with_columns(pl.col("excluded_sessions").fill_null(0).cast(pl.Int32))
        .sort("session", "instrument_id")
        .select(SPLIT_JUMPS_SCHEMA.names)
    )


def _universe_year(
    year: int,
    listings: pl.DataFrame,
    state: pl.DataFrame,
    spac_ciks: set[str],
    unit_issuers: pl.DataFrame,
    exchanges: Sequence[str],
    classes: Sequence[str],
    include_when_issued: bool,
) -> tuple[pl.DataFrame, dict[str, int], int]:
    """Members of the universe for every session of the year, and exclusion counts."""
    sessions = pl.DataFrame(
        {"session": xnys_sessions(date(year, 1, 1), date(year, 12, 31))},
        schema={"session": pl.Date},
    )
    live = listings.filter(
        (pl.col("first_session") <= date(year, 12, 31))
        & (pl.col("last_session") >= date(year, 1, 1))
    ).select("instrument_id", "ticker", "first_session", "last_session")
    grid = (
        live.join(sessions, how="cross")
        .filter(pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")))
        .sort("session")
        .join_asof(
            state.sort("session").rename({"session": "state_session"}),
            left_on="session",
            right_on="state_session",
            by=["instrument_id", "ticker"],
            strategy="backward",
            check_sortedness=False,  # sorted just above
        )
        .join(unit_issuers, on=["snap_date", "cik"], how="left")
        .with_columns(
            security_class=security_class_expr("type"),
            test=test_symbol_expr("ticker"),
            when_issued=when_issued_expr("ticker") & pl.lit(not include_when_issued),
            spac=spac_name_expr("name")
            | pl.col("cik").is_in(sorted(spac_ciks)).fill_null(False)
            | pl.col("unit_sibling").fill_null(False),
        )
    )
    reasons = {
        "place": ~pl.col("exchange").fill_null("").is_in(list(exchanges)),
        "type_autre": pl.col("security_class") == "other",
        "type_inconnu": pl.col("security_class") == "unknown",
        "test": pl.col("test"),
        "when_issued": pl.col("when_issued"),
        "spac": pl.col("spac")
        & pl.col("exchange").fill_null("").is_in(list(exchanges))
        & pl.col("security_class").is_in(list(classes)),
    }
    excluded = {
        name: grid.filter(expr)["instrument_id"].n_unique() for name, expr in reasons.items()
    }
    eligible = (
        pl.col("exchange").is_in(list(exchanges))
        & pl.col("security_class").is_in(list(classes))
        & ~pl.col("test")
        & ~pl.col("when_issued")
        & ~pl.col("spac")
    )
    spac_sessions = grid.filter(reasons["spac"]).height
    members = (
        grid.filter(eligible)
        # the symbol breaks a tie of first sessions (ZF and ZTR): the same pick every build
        .sort("session", "instrument_id", "first_session", "ticker")
        .unique(["session", "instrument_id"], keep="last", maintain_order=True)
        .select("session", "instrument_id", "ticker", "exchange", "security_class")
    )
    return members, excluded, spac_sessions


def _instrument_ciks(snaps: pl.DataFrame) -> pl.DataFrame:
    return (
        snaps.filter(pl.col("cik").is_not_null())
        .group_by("instrument_id", "cik")
        .agg(
            pl.col("snap_date").min().alias("first_snapshot"),
            pl.col("snap_date").max().alias("last_snapshot"),
        )
        .sort("instrument_id", "first_snapshot")
    )


def _instruments(
    snaps: pl.DataFrame, listings: pl.DataFrame, details: pl.DataFrame, sic: pl.DataFrame
) -> pl.DataFrame:
    last = (
        snaps.sort("snap_date")
        .group_by("instrument_id")
        .agg(
            pl.col("name").drop_nulls().last(),
            pl.col("type").drop_nulls().last(),
            pl.col("cik").drop_nulls().last(),
            pl.col("composite_figi").drop_nulls().last(),
            pl.col("share_class_figi").drop_nulls().last(),
        )
    )
    spans = (
        listings.sort("first_session", "ticker")  # the symbol breaks a tie, as in the universe
        .group_by("instrument_id")
        .agg(
            pl.col("ticker").first().alias("first_ticker"),
            pl.col("ticker").sort_by("last_session", "ticker").last().alias("last_ticker"),
            pl.col("first_session").min(),
            pl.col("last_session").max(),
            pl.len().cast(pl.Int32).alias("n_tickers"),
        )
    )
    listed = (
        details.filter(pl.col("list_date").is_not_null() & pl.col("share_class_figi").is_not_null())
        .group_by("share_class_figi")
        .agg(pl.col("list_date").min())
    )
    sic_by_cik = sic.select(pl.col("cik"), pl.col("sic"), pl.col("sic_description"))
    return (
        spans.join(last, on="instrument_id", how="left")
        .join(listed, on="share_class_figi", how="left")
        .join(sic_by_cik, on="cik", how="left")  # Massive and SEC CIKs: 10 digits
        .sort("instrument_id")
    )


def universe(data_root: Path, session: date) -> pl.DataFrame:
    """Members of the MAR-001 universe at a session (built by build_reference)."""
    return pl.read_parquet(universe_partition(data_root, session.year)).filter(
        pl.col("session") == session
    )


def human(result: BuildResult) -> str:
    return human_duration(result.seconds)
