"""Security classification rules of the universe (MAR-001, D13).

Pure functions and Polars expressions; the universe itself is built in `universe.py`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

import polars as pl

# Massive ticker types -> security class (owner decision 12/12/2026: OS is an ordinary
# share, NYRS and GDR are depositary receipts like ADRs)
SECURITY_CLASS: Mapping[str, str] = {
    "CS": "common",
    "OS": "common",
    "ADRC": "adr",
    "NYRS": "adr",
    "GDR": "adr",
}
UNKNOWN_CLASS = "unknown"  # untyped listing: UNKNOWN on a mandatory filter blocks
OTHER_CLASS = "other"  # ETF, ETN, warrant, right, unit, preferred, fund, ...

# MAR-001 parameters (exchanges = [NYSE, NASDAQ]; NYSE American excluded by default)
DEFAULT_EXCHANGES: tuple[str, ...] = ("XNYS", "XNAS")
DEFAULT_CLASSES: tuple[str, ...] = ("common", "adr")

# Exchange test symbols seen in day_aggs (none is ever in a Massive snapshot) and the
# patterns published by the exchanges: NYSE/NYSE American/Arca ATEST, CTEST, MTEST, NTEST,
# PTEST (with share-class suffixes), Nasdaq Z*ZZT and ZXYZ.A, IEX ZIEXT/ZXIET, Cboe ZVV,
# ZTST, ZBZX.
TEST_SYMBOLS: frozenset[str] = frozenset({"ATEST.G", "ZXZZT", "ZXYZ.A", "ZVV", "ZBZX", "ZTST"})
TEST_PATTERN = r"^(?:[ACMNP]TEST(?:\..+)?|Z[A-Z]ZZT|ZIEXT|ZXIET|ZXYZ\..+|ZVV|ZBZX|ZTST)$"
_TEST_RE = re.compile(TEST_PATTERN)

# SPAC heuristic (owner decision 12/12/2026), on the name in force at the date, the current
# SIC (6770 Blank Checks, kept by SPACs that never merged) and a unit listed by the same
# issuer in the same snapshot (SPACs list units; operating companies rarely do).
# Heuristic accepted by the owner (not an exchange flag); exclusions per year are reported.
# When-issued trading before a spin-off or a share distribution: Massive suffixes the symbol
# with a lowercase "w" (POSTw, BRBRw, KVUEw), typed CS like the regular-way share.
# Excluded (decision D48 of 12/12/2026: duplicates of the regular-way share, not yet
# issued), parameter --include-when-issued kept.
INCLUDE_WHEN_ISSUED = False


# Extended on 24/12/2026 (owner, after data_issues.md § 14): Nasdaq when-issued symbols, four
# letters and a fifth "V" (AIMCV, DISHV, FVEVV), and the NYSE suffixes ".WD" (when distributed)
# and ".WI". Checked on the universe of 2017-2026: the 44 five-letter symbols ending in V all
# traded 1 to 30 sessions around a spin-off or a reverse split; MKC.V (McCormick voting shares)
# has a dot and stays.
WHEN_ISSUED_PATTERN = r"^[A-Z]{4}V$|\.W[DI]$"


def when_issued_expr(column: str = "ticker") -> pl.Expr:
    col = pl.col(column)
    # regular-way symbols are upper case: a lowercase "w" is Massive's when-issued suffix
    return col.str.ends_with("w") | col.str.contains(WHEN_ISSUED_PATTERN)


SPAC_SIC = "6770"
SPAC_NAME_PATTERN = (
    r"(?i)\b(?:acquisition|merger|blank check)\s+(?:corp(?:oration)?|co(?:mpany)?|inc|ltd|"
    r"limited|holdings?|group|sub)\b"
    r"|\b(?:capital|growth|opportunit(?:y|ies)|holdings?|technology|tech)\s+corp(?:oration)?"
    r"\.?\s+[IVX]+\b"
    r"|\bspac\b"
)
_SPAC_RE = re.compile(SPAC_NAME_PATTERN)


def security_class(massive_type: str | None) -> str:
    if massive_type is None:
        return UNKNOWN_CLASS
    return SECURITY_CLASS.get(massive_type, OTHER_CLASS)


def security_class_expr(column: str = "type") -> pl.Expr:
    return (
        pl.when(pl.col(column).is_null())
        .then(pl.lit(UNKNOWN_CLASS))
        .otherwise(
            pl.col(column).replace_strict(
                dict(SECURITY_CLASS), default=OTHER_CLASS, return_dtype=pl.String
            )
        )
    )


def is_test_symbol(ticker: str) -> bool:
    return ticker in TEST_SYMBOLS or _TEST_RE.match(ticker) is not None


def test_symbol_expr(column: str = "ticker") -> pl.Expr:
    return pl.col(column).is_in(sorted(TEST_SYMBOLS)) | pl.col(column).str.contains(TEST_PATTERN)


def spac_name(name: str | None) -> bool:
    return bool(name) and _SPAC_RE.search(name or "") is not None


def spac_name_expr(column: str = "name") -> pl.Expr:
    return pl.col(column).fill_null("").str.contains(SPAC_NAME_PATTERN)
