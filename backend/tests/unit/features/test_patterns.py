"""Bases (CON-001, TEC-007) and bearish divergence (TEC-001, TEC-005) against plain loops."""

from __future__ import annotations

import random

import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from noam.features.evaluate import evaluate
from noam.features.expr import ExpressionError, compile_expression


def _walk(seed: int, n: int = 160) -> pl.DataFrame:
    rng = random.Random(seed)
    close, high, low, open_, volume = [], [], [], [], []
    price = 50.0
    for _ in range(n):
        step = rng.gauss(0.004, 0.03)
        o = price * (1 + rng.gauss(0, 0.01))
        price = max(1.0, price * (1 + step))
        close.append(price)
        open_.append(o)
        high.append(max(o, price) * (1 + abs(rng.gauss(0, 0.01))))
        low.append(min(o, price) * (1 - abs(rng.gauss(0, 0.01))))
        volume.append(float(rng.randint(1, 9) * 100_000))
    return frame(bars("A", close, high=high, low=low, open_=open_, volume=volume))


def _column(df: pl.DataFrame, name: str) -> list:
    return df.get_column(name).to_list()


def _naive_base(df: pl.DataFrame, t: int, lo: int, hi: int, rng: float, iw: int, imp: float):
    h, low, c, o, v = (_column(df, k) for k in ("high", "low", "close", "open", "volume"))
    for length in range(hi, lo - 1, -1):
        if t - length - iw < 0:
            continue
        window = range(t - length + 1, t + 1)
        top, bottom = max(h[i] for i in window), min(low[i] for i in window)
        width = 100 * (top / bottom - 1)
        impulse = 100 * (c[t - length] / c[t - length - iw] - 1)
        if width <= rng and impulse >= imp:
            before = range(t - length - 19, t - length + 1)
            up = [v[i] for i in before if c[i] > o[i]] if t - length - 19 >= 0 else []
            down = [v[i] for i in before if c[i] < o[i]] if t - length - 19 >= 0 else []
            ratio = (sum(up) / len(up)) / (sum(down) / len(down)) if up and down else None
            return length, top, bottom, impulse, ratio
    return 0, None, None, None, None


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_base_matches_a_plain_loop(seed: int) -> None:
    df = _walk(seed)
    args = "5, 20, 15, 20, 10"
    out = evaluate(
        df,
        {
            "len": compile_expression(f"base_len({args})"),
            "high": compile_expression(f"base_high({args})"),
            "low": compile_expression(f"base_low({args})"),
            "impulse": compile_expression(f"base_impulse({args})"),
            "updown": compile_expression(f"base_updown({args})"),
        },
    )
    found = 0
    for t in range(out.height):
        length, top, bottom, impulse, ratio = _naive_base(df, t, 5, 20, 15.0, 20, 10.0)
        row = out.row(t, named=True)
        assert row["len"] == length
        found += length > 0
        if length:
            assert row["high"] == pytest.approx(top)
            assert row["low"] == pytest.approx(bottom)
            assert row["impulse"] == pytest.approx(impulse)
            assert row["updown"] == (pytest.approx(ratio) if ratio is not None else None)
        else:
            assert row["high"] is None
    assert found > 5  # the walks do produce bases


def test_base_of_a_flag_after_an_impulse() -> None:
    # 22 sessions rising 1 % a day up to 100 (impulse 22 %), then a flag of 8 sessions
    # inside 100-104. With a 5 % range the base holds the flag and the last rising session
    # (low 99.9); one more session (low 98.9) would make the range 5.15 %.
    rise = [100 / 1.01 ** (21 - i) for i in range(22)]
    close = rise + [102.0] * 8
    high = [c * 1.001 for c in rise] + [104.0] * 8
    low = [c * 0.999 for c in rise] + [100.0] * 8
    df = frame(bars("A", close, high=high, low=low))
    out = evaluate(
        df,
        {
            "len": compile_expression("base_len(5, 20, 5)"),
            "pivot": compile_expression("base_high(5, 20, 5)"),
            "impulse": compile_expression("base_impulse(5, 20, 5)"),
        },
    )
    assert out["len"][-1] == 9
    assert out["pivot"][-1] == pytest.approx(104.0)
    assert out["impulse"][-1] == pytest.approx(100 * (1.01**20 - 1))


def _naive_divergence(df: pl.DataFrame, rsi: list, t: int) -> bool | None:
    h = _column(df, "high")
    pivots = [
        p
        for p in range(2, t - 1)
        if p + 2 <= t
        and all(h[p] > h[p - k] for k in (1, 2))
        and all(h[p] > h[p + k] for k in (1, 2))
    ]
    if len(pivots) < 2:
        return False
    p1, p2 = pivots[-2], pivots[-1]
    if not (h[p2] > h[p1] and (t - p2) < 10):
        return False
    if rsi[p1] is None or rsi[p2] is None:
        return None  # unknown RSI (warm-up): FALSE AND UNKNOWN would still be false
    return rsi[p2] <= rsi[p1] - 3


def test_bearish_divergence_matches_a_plain_loop() -> None:
    hits = 0
    for seed in (5, 6, 7, 8, 9):
        df = _walk(seed, 200)
        out = evaluate(
            df,
            {
                "div": compile_expression("bear_div(2, 2, 3, 10)"),
                "rsi": compile_expression("RSI14"),
            },
        )
        rsi = out["rsi"].to_list()
        for t in range(out.height):
            expected = _naive_divergence(df, rsi, t)
            assert out["div"][t] == expected, (seed, t)
            hits += expected is True
    assert hits > 0


@pytest.mark.parametrize(
    "expr", ["bear_div(2, 2, 3, 10)", "base_high(5, 20, 15)", "rising_pivots(2, 2, 30)"]
)
def test_patterns_are_causal(expr: str) -> None:
    # Truncating the data never changes an earlier value: a pivot is used only once its
    # right side has closed, a base ends at the evaluated session.
    df = _walk(11, 160)
    full = evaluate(df, {"x": compile_expression(expr)})["x"].to_list()
    for cut in (60, 90, 130):
        head = evaluate(df.head(cut), {"x": compile_expression(expr)})["x"].to_list()
        assert head == full[:cut]


@pytest.mark.parametrize("seed", [1, 2])
def test_base_with_an_amplitude_of_the_session(seed: int) -> None:
    # Variant V1 (D66): maximal range min(4 x ADR20, 15 %) read at the evaluated session.
    df = _walk(seed)
    out = evaluate(
        df,
        {
            "len": compile_expression("base_len(5, 20, least(4 * ADR20, 15), 20, 10)"),
            "adr": compile_expression("ADR20"),
        },
    )
    found = 0
    for t in range(out.height):
        adr = out["adr"][t]
        if adr is None:
            continue
        expected = _naive_base(df, t, 5, 20, min(4 * adr, 15.0), 20, 10.0)[0]
        assert out["len"][t] == expected
        found += expected > 0
    assert found > 5


def test_least_and_greatest_are_per_row_and_null_when_a_value_is_missing() -> None:
    df = frame(bars("A", [10.0, 20.0, 30.0]))
    out = evaluate(
        df,
        {
            "lo": compile_expression("least(C, 15)"),
            "hi": compile_expression("greatest(C, 15, ref(C, 1))"),
        },
    )
    assert out["lo"].to_list() == [10.0, 15.0, 15.0]
    assert out["hi"].to_list() == [None, 20.0, 30.0]


def test_a_price_is_refused_as_the_maximal_range_of_a_base() -> None:
    with pytest.raises(ExpressionError, match="amplitude maximale"):
        compile_expression("base_len(5, 20, least(C, 15))")
    with pytest.raises(ExpressionError, match="amplitude maximale"):
        compile_expression("base_len(5, 20, ADR20 > 4)")


# --- TEC-001: HH / HL structure, TEC-006 and abs (D79) ------------------------------------


def _naive_rising(df: pl.DataFrame, t: int, window: int) -> bool | None:
    if t < window - 1:
        return None

    def rising(x: list[float], above: bool) -> bool:
        sign = 1 if above else -1
        pivots = [
            p for p in range(2, t - 1) if all(sign * x[p] > sign * x[p + k] for k in (-2, -1, 1, 2))
        ][-2:]
        return len(pivots) == 2 and t - pivots[0] < window and x[pivots[1]] > x[pivots[0]]

    return rising(_column(df, "high"), True) and rising(_column(df, "low"), False)


def test_rising_pivots_match_a_plain_loop() -> None:
    hits = misses = 0
    for seed in (3, 4, 5):
        df = _walk(seed, 200)
        for window in (12, 60):
            out = evaluate(df, {"up": compile_expression(f"rising_pivots(2, 2, {window})")})
            for t in range(out.height):
                expected = _naive_rising(df, t, window)
                assert out["up"][t] == expected, (seed, window, t)
                hits += expected is True
                misses += expected is False
    assert hits > 20 and misses > 20


def test_equal_lows_are_not_a_rising_structure() -> None:
    # highs 12 then 13, lows 8 then 8 (TEC-001: an equality is not rising), then 8 and 8.5
    def structure(second_low: float) -> bool | None:
        low = [10, 9, 8, 9, 10, 10, 9, second_low, 9, 10, 10]
        high = [11, 11, 11, 11.5, 12, 11.5, 11, 11.5, 13, 12, 11]
        close = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
        df = frame(bars("A", close, high=high, low=low))
        return evaluate(df, {"x": compile_expression("rising_pivots(2, 2, 11)")})["x"][-1]

    assert structure(8.5) is True
    assert structure(8.0) is False


def test_abs_keeps_the_scale_and_the_unknown() -> None:
    df = frame(bars("A", [10.0, 8.0, 9.0], open_=[9.0, 10.0, 9.0]))
    out = evaluate(
        df,
        {
            "body": compile_expression("abs(C - O)"),
            "mean": compile_expression("sma(abs(C - O), 2)"),
            "gap": compile_expression("abs(C / C1 - 1) <= 0.2"),
        },
    )
    assert out["body"].to_list() == [1.0, 2.0, 0.0]
    assert out["mean"].to_list() == [None, 1.5, 1.0]
    assert out["gap"].to_list() == [None, True, True]


CANDLE = (
    "count(C > O AND (C - O >= 0.8 * (H - L) OR C - O >= ATR14 "
    "OR (C1 < O1 AND O <= C1 AND C >= O1)), 5) >= 1"
)


@pytest.mark.parametrize(
    ("bar", "expected"),
    [
        ((10.0, 11.0, 9.9, 10.9), True),  # marubozu: body 0.9 of a range of 1.1
        ((10.0, 11.0, 9.5, 10.4), False),  # body 0.4 of a range of 1.5
        ((9.7, 10.6, 9.0, 10.15), True),  # engulfs the red body 10.1 -> 9.8
        ((9.85, 10.6, 9.0, 10.15), False),  # opens above the close of the red candle
        ((9.7, 11.6, 9.0, 11.3), True),  # impulse: body 1.6 above the ATR
    ],
)
def test_a_bullish_candle_of_the_last_five_sessions(
    bar: tuple[float, float, float, float], expected: bool
) -> None:
    flat = (10.1, 10.6, 9.4, 9.8)  # red candle, body 0.3 of a range of 1.2
    rows = [flat] * 20 + [bar] + [flat] * 5
    o, h, low, c = (list(x) for x in zip(*rows, strict=True))
    out = evaluate(frame(bars("A", c, high=h, low=low, open_=o)), {"x": compile_expression(CANDLE)})
    assert out["x"][20] is expected
    assert out["x"][24] is expected  # still in the window of five sessions
    assert out["x"][25] is False


# --- D81: values of the base and of the sessions before it --------------------------------

BASE = "5, 20, 15, 20, 10"
BULL = "C > O AND C - O >= 0.8 * (H - L)"


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_phases_around_the_base_match_a_plain_loop(seed: int) -> None:
    df = _walk(seed)
    out = evaluate(
        df,
        {
            "len": compile_expression(f"base_len({BASE})"),
            "range": compile_expression(
                f"base_mean(H - L, {BASE}) / base_before(sma(H - L, 20), {BASE})"
            ),
            "volume": compile_expression(f"base_mean(V, {BASE}) / base_before(sma(V, 20), {BASE})"),
            "bull": compile_expression(f"base_before(count({BULL}, 20), {BASE})"),
            "pivots": compile_expression(f"base_before(rising_pivots(2, 2, 60), {BASE})"),
            "plain": compile_expression("rising_pivots(2, 2, 60)"),
        },
    )
    h, low, c, o, v = (_column(df, k) for k in ("high", "low", "close", "open", "volume"))
    plain = out["plain"].to_list()
    found = 0
    for t in range(out.height):
        row = out.row(t, named=True)
        length = int(row["len"])
        if length == 0:
            assert all(row[k] is None for k in ("range", "volume", "bull", "pivots"))
            continue
        found += 1
        base, before = range(t - length + 1, t + 1), range(t - length - 19, t - length + 1)
        width = [x - y for x, y in zip(h, low, strict=True)]

        def ratio(
            x: list[float], base: range = base, before: range = before, n: int = length
        ) -> float:
            return (sum(x[i] for i in base) / n) / (sum(x[i] for i in before) / 20)

        assert row["range"] == pytest.approx(ratio(width))
        assert row["volume"] == pytest.approx(ratio(v))
        bulls = sum(c[i] > o[i] and c[i] - o[i] >= 0.8 * width[i] for i in before)
        assert row["bull"] == bulls
        assert row["pivots"] == plain[t - length]  # nothing of the base is read
    assert found > 5


def test_a_phase_refuses_a_price_compared_with_a_constant() -> None:
    with pytest.raises(ExpressionError, match="split"):
        compile_expression(f"base_before(C > 5, {BASE})")
    with pytest.raises(ExpressionError, match="argument"):
        compile_expression("base_mean(V, 5, 20)")
