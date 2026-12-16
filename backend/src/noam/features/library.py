"""Indicator primitives as Polars expressions (STRATEGY_TEMPLATE section 4, SPEC v1.1 section 2).

Every function returns an expression meant to run inside one instrument's rows, sorted by
session: the caller wraps the final expression in `.over("instrument_id")` once (window
expressions must not be nested). Windows count rows, so a window of n sessions skips the
days the instrument did not trade (SPEC section 2, "1D et 1W").

Values are in the split-adjusted space of `daily_adj`; the expression compiler rescales
levels in dollars to the session t (ADR 0009). Ratios do not depend on the scale.

A window that is not full, or that contains a missing value, gives null (UNKNOWN).
"""

from __future__ import annotations

from collections.abc import Callable

import polars as pl

GROUP = "instrument_id"
SESSION = "session"

# Columns of a prepared daily frame (noam.features.frame).
OPEN, HIGH, LOW, CLOSE = "open", "high", "low", "close"
VOLUME, VOLUME_RTH = "volume", "volume_rth"
FACTOR = "adj_factor"
IN_UNIVERSE = "in_universe"
NEXT_OPEN = "next_open"
# shares outstanding of the last filing known at the session (D69), split-adjusted like a
# volume: shares at the scale of t = SHARES x F(t)
SHARES = "shares_out"


def row_index() -> pl.Expr:
    """Position of the row within the instrument (0 for its first session)."""
    return pl.int_range(pl.len(), dtype=pl.Int64)


def ref(x: pl.Expr, n: int) -> pl.Expr:
    """Value n sessions before (C25 = ref(C, 25))."""
    return x.shift(n)


def sma(x: pl.Expr, n: int) -> pl.Expr:
    return x.rolling_mean(n, min_samples=n)


def rolling_max(x: pl.Expr, n: int) -> pl.Expr:
    """Highest value of the last n sessions, current session included."""
    return x.rolling_max(n, min_samples=n)


def rolling_min(x: pl.Expr, n: int) -> pl.Expr:
    return x.rolling_min(n, min_samples=n)


def rolling_sum(x: pl.Expr, n: int) -> pl.Expr:
    return x.rolling_sum(n, min_samples=n)


def count_true(cond: pl.Expr, n: int) -> pl.Expr:
    """Number of sessions among the last n where the condition is true."""
    return rolling_sum(cond.cast(pl.Int64), n)


def _seeded_ewm(x: pl.Expr, alpha: float, seed_at: int, seed: pl.Expr) -> pl.Expr:
    """Recursive average y(t) = alpha x(t) + (1 - alpha) y(t-1), starting from `seed` at the
    row `seed_at` (null before)."""
    idx = row_index()
    start = pl.when(idx == seed_at).then(seed).when(idx > seed_at).then(x)
    return start.ewm_mean(alpha=alpha, adjust=False, min_samples=1)


def ema(x: pl.Expr, n: int) -> pl.Expr:
    """EMA with coefficient 2 / (n + 1), initialised by the SMA of the first n values."""
    return _seeded_ewm(x, 2.0 / (n + 1), n - 1, sma(x, n))


def true_range() -> pl.Expr:
    """max(H - L, |H - C1|, |L - C1|); H - L on the first session (no C1)."""
    h, low, c1 = pl.col(HIGH), pl.col(LOW), pl.col(CLOSE).shift(1)
    return pl.max_horizontal(h - low, (h - c1).abs(), (low - c1).abs())


def atr(n: int) -> pl.Expr:
    """ATR = simple average of the last n true ranges (D26, TC2000 default)."""
    return sma(true_range(), n)


def adr(n: int) -> pl.Expr:
    """Average of 100 x (H / L - 1) over n sessions, in %; L <= 0 is invalid."""
    low = pl.col(LOW)
    daily = pl.when(low > 0).then(100.0 * (pl.col(HIGH) / low - 1.0))
    return sma(daily, n)


def rsi(n: int) -> pl.Expr:
    """Wilder RSI on close changes. Average gains and losses start with the simple mean of the
    first n changes, then are smoothed with alpha = 1 / n. Without gains nor losses: 50."""
    change = pl.col(CLOSE) - pl.col(CLOSE).shift(1)
    gain = pl.when(change > 0).then(change).otherwise(0.0)
    loss = pl.when(change < 0).then(-change).otherwise(0.0)
    gain = pl.when(change.is_not_null()).then(gain)
    loss = pl.when(change.is_not_null()).then(loss)
    avg_gain = _seeded_ewm(gain, 1.0 / n, n, sma(gain, n))
    avg_loss = _seeded_ewm(loss, 1.0 / n, n, sma(loss, n))
    return (
        pl.when(avg_loss == 0)
        .then(pl.when(avg_gain == 0).then(50.0).otherwise(100.0))
        .otherwise(100.0 - 100.0 / (1.0 + avg_gain / avg_loss))
    )


def narrow_range(n: int) -> pl.Expr:
    """NRn strict (DEC 02): H - L below each of the n - 1 previous ranges; a tie fails."""
    width = pl.col(HIGH) - pl.col(LOW)
    return pl.all_horizontal([width < width.shift(k) for k in range(1, n)])


# --- Bases (CON-001, TEC-007) ---------------------------------------------------------------


def _base_window(
    length: int, max_range_pct: float | pl.Expr, impulse_window: int, impulse_min_pct: float
):
    """Columns of the window of `length` sessions ending at the evaluated session."""
    top = rolling_max(pl.col(HIGH), length)
    bottom = rolling_min(pl.col(LOW), length)
    width = 100.0 * (top / bottom - 1.0)
    # Impulse (D61): close-to-close return over the impulse_window sessions that precede the
    # base: C(start - 1) / C(start - 1 - impulse_window) - 1, where start is the first session
    # of the base.
    before = pl.col(CLOSE).shift(length)
    impulse = 100.0 * (before / pl.col(CLOSE).shift(length + impulse_window) - 1.0)
    ok = (width <= max_range_pct) & (impulse >= impulse_min_pct)
    return ok, top, bottom, impulse


def base(
    what: str,
    min_len: int,
    max_len: int,
    max_range_pct: float | pl.Expr,
    impulse_window: int,
    impulse_min_pct: float,
    updown_window: int = 20,
) -> pl.Expr:
    """Longest admissible base of min_len..max_len sessions ending at the evaluated session.

    Admissible (CON-001): range 100 x (max H / min L - 1) <= max_range_pct (a number, or a
    dimensionless value of the evaluated session such as 4 x ADR20) and an impulse >=
    impulse_min_pct over the impulse_window sessions before the base. `what` selects the
    output: high (pivot), low, len, impulse, or updown (TEC-007: mean volume of the up
    sessions, C > O, over the updown_window sessions before the base, divided by the mean
    volume of the down sessions, C < O; an empty group gives null).

    No admissible base: len is 0, the others are null. A window whose admissibility is
    unknown (missing history) is skipped.
    """

    def value(length: int) -> pl.Expr:
        _, top, bottom, impulse = _base_window(
            length, max_range_pct, impulse_window, impulse_min_pct
        )
        match what:
            case "high":
                return top
            case "low":
                return bottom
            case "len":
                return pl.lit(length, dtype=pl.Float64)
            case "impulse":
                return impulse
            case "updown":
                return updown(updown_window, length)
            case _:
                raise ValueError(f"unknown base output: {what}")

    result = base_value(value, min_len, max_len, max_range_pct, impulse_window, impulse_min_pct)
    return result.fill_null(0.0) if what == "len" else result


def base_value(
    of: Callable[[int], pl.Expr],
    min_len: int,
    max_len: int,
    max_range_pct: float | pl.Expr,
    impulse_window: int,
    impulse_min_pct: float,
) -> pl.Expr:
    """`of(length)` for the longest admissible base (`base`); null without a base."""
    result: pl.Expr | None = None
    for length in range(min_len, max_len + 1):  # longest last: it overrides the shorter
        ok, _, _, _ = _base_window(length, max_range_pct, impulse_window, impulse_min_pct)
        value = of(length)
        result = (
            pl.when(ok).then(value).otherwise(result)
            if result is not None
            else pl.when(ok).then(value)
        )
    assert result is not None
    return result


def updown(window: int, before: int = 0) -> pl.Expr:
    """TEC-007: mean volume of the up sessions (C > O) divided by the mean volume of the down
    sessions (C < O), over the `window` sessions that end `before` sessions earlier; null when
    one of the groups is empty."""
    o, c, v = pl.col(OPEN), pl.col(CLOSE), pl.col(VOLUME)
    up = (c > o).cast(pl.Float64)
    down = (c < o).cast(pl.Float64)
    up_n = rolling_sum(up, window).shift(before)
    down_n = rolling_sum(down, window).shift(before)
    up_v = rolling_sum(up * v, window).shift(before)
    down_v = rolling_sum(down * v, window).shift(before)
    return pl.when((up_n > 0) & (down_n > 0)).then((up_v / up_n) / (down_v / down_n))


# --- Pivots (TEC-001) and divergence (TEC-005) ------------------------------------------------


def _pivot(x: pl.Expr, left: int, right: int) -> tuple[pl.Expr, pl.Expr]:
    """(confirmed at the evaluated session, value of the pivot): x strictly above its `left`
    previous and `right` following values; a tie breaks the pivot (D61)."""
    centre = x.shift(right)
    sides = [centre > x.shift(right + k) for k in range(1, left + 1)]
    sides += [centre > x.shift(right - k) for k in range(1, right + 1)]
    return pl.all_horizontal(sides).fill_null(False), centre


def rising_pivots(left: int, right: int, window: int) -> pl.Expr:
    """HH / HL structure (TEC-001): the last two confirmed pivot highs and the last two
    confirmed pivot lows are each strictly rising, the four pivots being sessions of the last
    `window` ones. A pivot is usable only once its `right` sessions have closed. Fewer than
    two pivots of a kind in the window: false; a window that is not full: null."""
    idx = row_index()

    def rising(x: pl.Expr, sign: float) -> pl.Expr:
        confirmed, centre = _pivot(sign * x, left, right)
        value = pl.when(confirmed).then(sign * centre)
        at = pl.when(confirmed).then(idx - right)

        def previous(y: pl.Expr) -> pl.Expr:
            return pl.when(confirmed).then(y.forward_fill().shift(1)).forward_fill()

        recent = idx - previous(at) < window
        return (recent & (value.forward_fill() > previous(value))).fill_null(False)

    ok = rising(pl.col(HIGH), 1.0) & rising(pl.col(LOW), -1.0)
    return pl.when(idx >= window - 1).then(ok)


def bearish_divergence(
    left: int, right: int, rsi_delta: float, max_age: int, rsi_period: int = 14
) -> pl.Expr:
    """Active bearish divergence at the evaluated session (TEC-005).

    Pivot high (TEC-001): High strictly above the `left` previous and the `right` following
    Highs. It becomes usable only once its `right` sessions have closed. Between the last two
    usable pivot highs, the divergence holds when the second High is higher and its RSI is
    lower by at least `rsi_delta` points; it is active while the second pivot is less than
    `max_age` sessions old. Fewer than two pivots: no divergence (false).
    """
    # A tie with a neighbouring High breaks the pivot: strict on both sides (D61).
    # TODO(RULE?): TEC-005 does not say whether the age of the divergence counts from the pivot
    # session or from its confirmation `right` sessions later (here: from the pivot session).
    confirmed, centre = _pivot(pl.col(HIGH), left, right)
    idx = row_index()
    pivot_high = pl.when(confirmed).then(centre)
    pivot_rsi = pl.when(confirmed).then(rsi(rsi_period).shift(right))
    pivot_idx = pl.when(confirmed).then(idx - right)

    def last(x: pl.Expr) -> pl.Expr:
        return x.forward_fill()

    def previous(x: pl.Expr) -> pl.Expr:
        return pl.when(confirmed).then(x.forward_fill().shift(1)).forward_fill()

    h2, h1 = last(pivot_high), previous(pivot_high)
    r2, r1 = last(pivot_rsi), previous(pivot_rsi)
    age = idx - last(pivot_idx)
    has_two = h1.is_not_null() & h2.is_not_null()
    diverging = (h2 > h1) & (r2 <= r1 - rsi_delta) & (age < max_age)
    return pl.when(has_two).then(diverging).otherwise(False)
