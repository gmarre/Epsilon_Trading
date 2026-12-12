"""Stable instrument identity across symbols (ADR 0008).

Rules, applied to the monthly snapshot rows:

1. rows sharing a `share_class_figi` are one instrument (FB -> META keeps its share class);
2. rows sharing a `composite_figi` are one instrument;
3. the same symbol in two consecutive snapshots is one instrument when its identifiers do
   not conflict (no pair of different non-null CIK/FIGI) and at least one identifier or,
   failing that, the name is equal: a symbol reused by another company starts another
   instrument;
   a successor security under the same symbol (holding reorganisation, redomiciliation,
   reverse split with a new CUSIP) gets a new share-class FIGI and is therefore a new
   instrument here; it is linked to the old one later, from the prices (`successors`,
   rule 5 of ADR 0008);
4. without FIGI, a symbol that disappears is continued by a symbol that appears in the next
   snapshot when both carry the same CIK, which has no other listing changing that month.

The id is derived from the anchor of the resulting group: `figi:<share_class_figi>` (the
earliest seen), else `cfigi:<composite_figi>`, else `cik:<cik>:<first symbol>:<first
snapshot>`, else `tkr:<first symbol>:<first snapshot>`. It only depends on the raw
snapshots: rebuilding from the same files gives the same ids.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Hashable, Iterable
from datetime import date

import polars as pl

IDENTIFIERS = ("cik", "composite_figi", "share_class_figi")
KEY = ("ticker", "cik", "composite_figi", "share_class_figi", "name")

Key = tuple[str, str | None, str | None, str | None, str | None]


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[Hashable, Hashable] = {}

    def find(self, x: Hashable) -> Hashable:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:  # path compression
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: Hashable, b: Hashable) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb, key=repr)] = min(ra, rb, key=repr)  # deterministic


def compatible(a: Key, b: Key) -> bool:
    """Same symbol, consecutive snapshots: same listing unless an identifier conflicts."""
    pairs = list(zip(a[1:4], b[1:4], strict=True))
    if any(x is not None and y is not None and x != y for x, y in pairs):
        return False
    if any(x is not None and x == y for x, y in pairs):
        return True
    return a[4] is not None and a[4] == b[4]


def _link_ticker_changes(
    uf: UnionFind, appearances: dict[Key, list[int]], dates: list[date]
) -> int:
    """Rule 4: same CIK, one symbol ends at snapshot k and another starts at k + 1."""
    ends: dict[tuple[str, int], list[Key]] = defaultdict(list)
    starts: dict[tuple[str, int], list[Key]] = defaultdict(list)
    by_ticker: dict[str, set[int]] = defaultdict(set)
    for key, idx in appearances.items():
        by_ticker[key[0]].update(idx)
    for key, idx in appearances.items():
        cik = key[1]
        if cik is None or key[2] is not None or key[3] is not None:
            continue  # FIGI rows are linked by rules 1 and 2
        seen = by_ticker[key[0]]
        last, first = max(idx), min(idx)
        if last + 1 < len(dates) and last + 1 not in seen:
            ends[(cik, last)].append(key)
        if first > 0 and first - 1 not in seen:
            starts[(cik, first - 1)].append(key)
    linked = 0
    for (cik, k), gone in ends.items():
        new = starts.get((cik, k), [])
        if len(gone) == 1 and len(new) == 1:
            uf.union(gone[0], new[0])
            linked += 1
    return linked


def assign_instruments(snapshots: pl.DataFrame) -> pl.DataFrame:
    """Add `instrument_id` to every snapshot row (rules in the module docstring)."""
    dates = sorted(snapshots["snap_date"].unique().to_list())
    index = {d: i for i, d in enumerate(dates)}
    appearances: dict[Key, list[int]] = defaultdict(list)
    for row in snapshots.select("snap_date", *KEY).iter_rows():
        appearances[(row[1], row[2], row[3], row[4], row[5])].append(index[row[0]])

    uf = UnionFind()
    by_identifier: dict[tuple[str, str], Key] = {}
    for key in appearances:
        uf.find(key)
        for field, value in (("share_class_figi", key[3]), ("composite_figi", key[2])):
            if value is None:
                continue
            first = by_identifier.setdefault((field, value), key)
            uf.union(first, key)

    per_ticker: dict[str, dict[int, Key]] = defaultdict(dict)
    for key, idx in appearances.items():
        for i in idx:
            per_ticker[key[0]][i] = key
    for occurrences in per_ticker.values():
        for i, key in occurrences.items():
            previous = occurrences.get(i - 1)
            if previous is not None and previous != key and compatible(previous, key):
                uf.union(previous, key)
    _link_ticker_changes(uf, appearances, dates)

    groups: dict[Hashable, list[Key]] = defaultdict(list)
    for key in appearances:
        groups[uf.find(key)].append(key)
    ids: dict[Key, str] = {}
    for members in groups.values():
        anchor = _anchor(members, appearances, dates)
        for key in members:
            ids[key] = anchor
    mapping = pl.DataFrame(
        {
            **{name: [k[i] for k in ids] for i, name in enumerate(KEY)},
            "instrument_id": list(ids.values()),
        },
        schema={**dict.fromkeys(KEY, pl.String), "instrument_id": pl.String},
    )
    return snapshots.join(mapping, on=list(KEY), how="left", nulls_equal=True)


def _anchor(members: Iterable[Key], appearances: dict[Key, list[int]], dates: list[date]) -> str:
    ordered = sorted(members, key=lambda k: (min(appearances[k]), k[0], repr(k)))
    for position, prefix in ((3, "figi"), (2, "cfigi")):  # share_class_figi, composite_figi
        for key in ordered:
            if key[position] is not None:
                return f"{prefix}:{key[position]}"
    first = ordered[0]
    first_date = dates[min(appearances[first])].isoformat()
    ciks = [k[1] for k in ordered if k[1] is not None]
    if ciks:
        return f"cik:{ciks[0]}:{first[0]}:{first_date}"
    return f"tkr:{first[0]}:{first_date}"


def smooth_transient(snapshots: pl.DataFrame, column: str, max_run: int = 6) -> pl.DataFrame:
    """Undo provider glitches: a run of at most `max_run` snapshots of an instrument whose
    `column` differs from the same value before and after takes that value back.

    Example: about 440 closed-end funds are typed CS instead of FUND in the Massive
    snapshots of 2019-04-30 to 2019-07-31 only. A lasting change is never touched.
    Adds `<column>_smoothed` (bool).
    """
    ordered = snapshots.sort("instrument_id", "snap_date")
    value = pl.col(column).fill_null("\0")
    runs = ordered.with_columns(
        _run=(value != value.shift(1))
        .fill_null(True)
        .cast(pl.Int32)
        .cum_sum()
        .over("instrument_id")
    )
    stats = (
        runs.group_by("instrument_id", "_run")
        .agg(pl.len().alias("_len"), pl.col(column).first().alias("_value"))
        .sort("instrument_id", "_run")
        .with_columns(
            _before=pl.col("_value").shift(1).over("instrument_id"),
            _after=pl.col("_value").shift(-1).over("instrument_id"),
            _has_before=pl.col("_run").shift(1).over("instrument_id").is_not_null(),
            _has_after=pl.col("_run").shift(-1).over("instrument_id").is_not_null(),
        )
        .with_columns(
            _fix=(pl.col("_len") <= max_run)
            & pl.col("_has_before")
            & pl.col("_has_after")
            & pl.col("_before").is_not_null()
            & (pl.col("_before") == pl.col("_after"))
        )
    )
    return (
        runs.join(
            stats.select("instrument_id", "_run", "_fix", "_before"), on=["instrument_id", "_run"]
        )
        .with_columns(
            pl.when(pl.col("_fix")).then(pl.col("_before")).otherwise(pl.col(column)).alias(column),
            pl.col("_fix").alias(f"{column}_smoothed"),
        )
        .drop("_run", "_fix", "_before")
    )
