"""Indicators of the expression language on hand-computed series (SPEC section 2, V23-V30)."""

from __future__ import annotations

from datetime import date
from typing import Any

import polars as pl
import pytest

from fixtures.features_factory import bars, frame
from noam.features.evaluate import evaluate
from noam.features.expr import ExpressionError, compile_expression


def values(df: pl.DataFrame, expr: str, *, space: str = "daily", refs=None) -> list:
    program = compile_expression(expr, space)  # type: ignore[arg-type]
    out = evaluate(df, {"x": program}, refs)
    return out.sort("instrument_id", "session").get_column("x").to_list()


def last(df: pl.DataFrame, expr: str, **kw: Any) -> Any:
    return values(df, expr, **kw)[-1]


# --- Moving averages, extremes, offsets ---------------------------------------------------


def test_sma_offset_and_window_warm_up() -> None:
    df = frame(bars("A", [1, 2, 3, 4, 5]))
    assert values(df, "AVGC3") == [None, None, 2.0, 3.0, 4.0]
    assert values(df, "C2") == [None, None, 1.0, 2.0, 3.0]
    assert values(df, "MAXC3") == [None, None, 3.0, 4.0, 5.0]
    assert values(df, "MINC3") == [None, None, 1.0, 2.0, 3.0]
    assert values(df, "ref(AVGC3, 1)") == [None, None, None, 2.0, 3.0]


def test_ema_starts_from_the_sma() -> None:
    # alpha = 2 / (3 + 1) = 0.5; seed = SMA(1, 2, 3) = 2.
    assert values(frame(bars("A", [1, 2, 3, 4, 5])), "XAVGC3") == [None, None, 2.0, 3.0, 4.0]


def test_windows_do_not_cross_instruments() -> None:
    df = frame(bars("A", [1, 2, 3]), bars("B", [10, 20, 30]))
    assert values(df, "AVGC2") == [None, 1.5, 2.5, None, 15.0, 25.0]


# --- ATR (D26, V23), ADR, EXT50 (DEC 01, V24) ---------------------------------------------


def test_v23_atr_is_a_simple_average() -> None:
    # Close 100; bars of 1 point (TR = 1) then one of 15 points, then 1 again.
    widths = [1.0] * 13 + [15.0, 1.0]
    df = frame(
        bars(
            "A",
            [100.0] * 15,
            high=[100 + w / 2 for w in widths],
            low=[100 - w / 2 for w in widths],
        )
    )
    atr = values(df, "ATR14")
    assert atr[12] is None
    assert atr[13] == pytest.approx(2.0)  # (13 x 1 + 15) / 14
    assert atr[14] == pytest.approx(2.0)  # (12 x 1 + 15 + 1) / 14, Wilder would give 1.93


def test_true_range_uses_the_previous_close() -> None:
    df = frame(bars("A", [10, 14], high=[10.5, 14.5], low=[9.5, 13.5]))
    assert values(df, "ATR1") == [1.0, 4.5]  # max(1, |14.5 - 10|, |13.5 - 10|)


def _ext_frame(atr: float) -> pl.DataFrame:
    # 36 flat sessions at a, then 14 rising by s: AVGC50 = 100 and C = 110 (V24); every bar
    # is atr wide and contains the previous close, so TR = atr.
    s = 500 / 595
    a = 110 - 14 * s
    close = [a] * 36 + [a + k * s for k in range(1, 15)]
    low = [a - atr / 2] * 36 + [close[i - 1] for i in range(36, 50)]
    high = [a + atr / 2] * 36 + [lo + atr for lo in low[36:]]
    return frame(bars("A", close, high=high, low=low))


def test_v24_extension_dec01() -> None:
    df = _ext_frame(2.2)
    assert last(df, "AVGC50") == pytest.approx(100.0)
    assert last(df, "ATR14") == pytest.approx(2.2)
    assert last(df, "EXT50") == pytest.approx(5.0)
    assert last(df, "EXT50 < 5") is False  # 5.0 rejected (strict)
    df = _ext_frame(2.3)
    assert last(df, "EXT50") == pytest.approx(10 / (2.3 / 110 * 100))  # 4.78
    assert last(df, "EXT50 < 5") is True


def test_adr_is_strict_at_four_percent() -> None:
    # 100 x (1.04 - 1) is 4.000000000000004 in floating point: SCN-001 must still fail.
    df = frame(bars("A", [100.0] * 20, high=[104.0] * 20, low=[100.0] * 20))
    assert last(df, "ADR20") == pytest.approx(4.0)
    assert last(df, "ADR20 > 4") is False
    assert last(df, "ADR20 >= 4") is True


def test_adr_with_a_non_positive_low_is_unknown() -> None:
    df = frame(bars("A", [1.0, 1.0], high=[1.1, 1.1], low=[0.0, 1.0]))
    assert values(df, "ADR2") == [None, None]


# --- PERF, MOM, RSL and RS25 (D27, V25) ---------------------------------------------------


def test_perf_and_mom() -> None:
    close = [100.0] * 126 + [150.0]
    close[126 - 21] = 120.0
    close[126 - 63] = 125.0
    df = frame(bars("A", close))
    assert last(df, "PERF21") == pytest.approx(25.0)
    assert last(df, "PERF63") == pytest.approx(20.0)
    assert last(df, "PERF126") == pytest.approx(50.0)
    assert last(df, "MOM") == pytest.approx(0.25 + 0.20 + 0.50)


@pytest.mark.parametrize(("end", "expected"), [(120.0, 9.0909), (105.0, -4.5454)])
def test_v25_rs25(end: float, expected: float) -> None:
    stock = [100.0] * 25 + [end]
    spy = [500.0] * 25 + [550.0]
    df = frame(bars("A", stock))
    refs = {"SPY": bars("SPY", spy)}
    assert last(df, "RS25", refs=refs) == pytest.approx(expected, abs=1e-4)
    assert last(df, "RS25 > 0", refs=refs) is (expected > 0)
    assert last(df, "RSL", refs=refs) == pytest.approx(end / 550)


def test_reference_series_is_aligned_by_session() -> None:
    # The stock skips the third session: SPY.C still reads SPY on the stock's sessions.
    spy = bars("SPY", [1.0, 2.0, 3.0, 4.0])
    stock = bars("A", [10.0, 20.0, 30.0, 40.0]).filter(pl.int_range(pl.len()) != 2)
    df = frame(stock)
    assert values(df, "SPY.C", refs={"SPY": spy}) == [1.0, 2.0, 4.0]
    assert values(df, "SPY.AVGC2", refs={"SPY": spy}) == [None, 1.5, 3.5]


# --- RSI (Wilder), NR7 (DEC 02, V26), volumes (D45) ---------------------------------------


def test_rsi_wilder_by_hand() -> None:
    # Changes +1 +1 -1 +2. Seed (n = 3): gains 2/3, losses 1/3 -> RSI 66.67; then
    # gains (2/3 x 2 + 2) / 3 = 10/9, losses (1/3 x 2) / 3 = 2/9 -> RS 5 -> RSI 83.33.
    rsi = values(frame(bars("A", [10, 11, 12, 11, 13])), "RSI3")
    assert rsi[:3] == [None, None, None]
    assert rsi[3] == pytest.approx(200 / 3)
    assert rsi[4] == pytest.approx(250 / 3)


def test_rsi_without_moves_is_50_and_only_gains_100() -> None:
    assert last(frame(bars("A", [10.0] * 20)), "RSI14") == 50.0
    assert last(frame(bars("A", [float(i) for i in range(1, 21)])), "RSI14") == 100.0
    df = frame(bars("A", [10.0] * 20))
    assert last(df, "RSI14 >= 50") is True  # TEC-004: RSI = 50 passes


def _ranges(widths: list[float]) -> pl.DataFrame:
    return frame(bars("A", [100.0] * len(widths), high=[100 + w for w in widths]))


def test_v26_nr7_tie_fails() -> None:
    assert last(_ranges([3, 4, 3.5, 2.8, 3.1, 2.9, 2.8]), "NR7") is False
    assert last(_ranges([3, 4, 3.5, 2.8, 3.1, 2.9, 2.7]), "NR7") is True
    assert last(_ranges([4, 3.5, 2.8, 3.1, 2.9, 2.7]), "NR7") is None  # 6 sessions only


def test_volumes_consolidated_and_regular_session_d45() -> None:
    df = frame(bars("A", [10.0] * 3, volume=[3e6, 3e6, 6e6], volume_rth=[1e6, 1e6, 4e6]))
    assert last(df, "AVGV3") == pytest.approx(4e6)
    assert last(df, "AVGV_RTH3") == pytest.approx(2e6)
    assert last(df, "DVOL3") == pytest.approx(40e6)  # mean of C x V


def test_v28_rvol_reference_uses_v_rth() -> None:
    # AVGV50 over V_RTH = 1 M: 300 000 at 09:40 -> 30 % (rejected), 450 000 -> 45 % (kept).
    df = frame(bars("A", [10.0] * 50, volume=[5e6] * 50, volume_rth=[1e6] * 50))
    avg = last(df, "AVGV_RTH50")
    assert avg == pytest.approx(1e6)
    assert 100 * 300_000 / avg <= 40 < 100 * 450_000 / avg
    assert compile_expression("RVOL_DAY > 40", "intraday").kind == "bool"


# --- Gap (V27), 52-week high (SC-W06) -----------------------------------------------------


@pytest.mark.parametrize(("open_next", "detected"), [(51.0, True), (50.99, False)])
def test_v27_gap_at_the_official_open(open_next: float, detected: bool) -> None:
    df = frame(bars("A", [50.0, 52.0], open_=[50.0, open_next]))
    assert values(df, "gap_pct >= 2", space="open")[0] is detected


def test_gap_needs_the_next_session_of_the_calendar() -> None:
    stock = bars("A", [50.0, 50.0, 60.0], open_=[50.0, 50.0, 60.0]).filter(
        pl.int_range(pl.len()) != 1
    )
    assert values(frame(stock), "gap_pct", space="open")[0] is None


def test_new_52_week_high_includes_ties() -> None:
    high = [10.0] * 251 + [12.0, 12.0]
    df = frame(bars("A", [9.0] * 253, high=high))
    assert values(df, "H >= MAXH252")[-2:] == [True, True]
    assert values(df, "H >= MAXH252")[250] is None


# --- Percentile (D29, V30) ----------------------------------------------------------------


def test_v30_percentile_threshold() -> None:
    # 1001 stocks: percentile = 100 x (rank - 1) / 1000.
    parts = [bars(f"S{i:04d}", [float(i)]) for i in range(1, 1002)]
    out = evaluate(frame(*parts), {"p": compile_expression("rank_pct(C)")})
    pct = dict(zip(out["instrument_id"], out["p"], strict=True))
    assert pct["S0900"] == pytest.approx(89.9)
    assert pct["S0901"] == pytest.approx(90.0)
    ok = evaluate(frame(*parts), {"ok": compile_expression("rank_pct(C) >= 90")})
    flags = dict(zip(ok["instrument_id"], ok["ok"], strict=True))
    assert flags["S0900"] is False
    assert flags["S0901"] is True


def test_percentile_population_is_the_valid_universe() -> None:
    df = frame(
        bars("A", [1.0, 1.0]),
        bars("B", [1.0, 2.0]),
        bars("C", [1.0, 3.0]),
        bars("ETF", [1.0, 9.0], in_universe=False),
        bars("NEW", [5.0], start=date(2024, 1, 3)),  # no PERF1 yet: out of N, unknown
    )
    out = evaluate(df, {"p": compile_expression("rank_pct(PERF1)")}).filter(
        pl.col("session") == pl.col("session").max()
    )
    pct = dict(zip(out["instrument_id"], out["p"], strict=True))
    assert pct == {"A": 0.0, "B": 50.0, "C": 100.0, "ETF": None, "NEW": None}
    first = evaluate(df, {"p": compile_expression("rank_pct(C)")}).filter(
        pl.col("session") == pl.col("session").min()
    )
    assert first.get_column("p").to_list() == [50.0, 50.0, 50.0, None]  # ties: mean rank


def test_percentile_with_fewer_than_two_values_is_unknown() -> None:
    df = frame(bars("A", [1.0]), bars("ETF", [2.0], in_universe=False))
    assert values(df, "rank_pct(C)") == [None, None]


def test_mom_rating_is_the_percentile_of_mom() -> None:
    parts = [bars(f"S{i}", [100.0] * 126 + [100.0 + i]) for i in range(5)]
    out = evaluate(frame(*parts), {"r": compile_expression("MOM_RATING")})
    assert out.filter(pl.col("session") == pl.col("session").max())["r"].to_list() == [
        0.0,
        25.0,
        50.0,
        75.0,
        100.0,
    ]


# --- Scale of the day t (ADR 0009) --------------------------------------------------------


def _split_frame() -> pl.DataFrame:
    # Raw close 100 for 25 sessions, then 10 after a 10:1 split. daily_adj stores
    # adjusted = raw x F(s) with F = 0.1 before the split and 1 after.
    raw = [100.0] * 25 + [10.0] * 25
    factor = [0.1] * 25 + [1.0] * 25
    adjusted = [r * f for r, f in zip(raw, factor, strict=True)]
    volume = [1e6 / f for f in factor]  # adjusted volume = raw / F
    return frame(bars("A", adjusted, volume=volume, factor=factor))


def test_levels_are_at_the_scale_of_the_day() -> None:
    df = _split_frame()
    close = values(df, "C")
    assert close[24] == pytest.approx(100.0)  # the day before the split: quoted 100
    assert close[25] == pytest.approx(10.0)
    assert values(df, "AVGC20")[24] == pytest.approx(100.0)
    assert values(df, "C > 50")[24] is True
    assert values(df, "C > 50")[25] is False
    assert values(df, "C25")[49] == pytest.approx(10.0)  # 100 before the split, seen today
    assert values(df, "V")[24] == pytest.approx(1e6)
    assert values(df, "V")[25] == pytest.approx(1e6)


def test_ratios_and_dollar_volume_ignore_the_split() -> None:
    df = _split_frame()
    assert values(df, "PERF5")[27] == pytest.approx(0.0)
    assert values(df, "C > AVGC20")[30] is False
    # Rows 11-24 before the split (C x V = 1e8), rows 25-30 after (1e7).
    assert values(df, "DVOL20")[30] == pytest.approx((14 * 1e8 + 6 * 1e7) / 20)


def _reverse_split_frame() -> pl.DataFrame:
    # D50: a stock quoted 1 $ (high 1.10, low 0.90, 30 M shares a day) for 25 sessions,
    # then a 1:100 reverse split: quoted 100 $ (high 110, low 90, 300 k shares).
    # daily_adj is at the scale of the last session: F = 100 before the split, 1 after.
    raw_close = [1.0] * 25 + [100.0] * 25
    raw_volume = [30e6] * 25 + [300e3] * 25
    factor = [100.0] * 25 + [1.0] * 25
    adj = [c * f for c, f in zip(raw_close, factor, strict=True)]
    return frame(
        bars(
            "A",
            adj,
            high=[1.1 * a for a in adj],
            low=[0.9 * a for a in adj],
            volume=[v / f for v, f in zip(raw_volume, factor, strict=True)],
            volume_rth=[v / f for v, f in zip(raw_volume, factor, strict=True)],
            factor=factor,
        )
    )


def test_a_1_dollar_stock_stays_at_1_dollar_before_a_reverse_split() -> None:
    df = _reverse_split_frame()
    day = 24  # last session before the 1:100 reverse split
    assert values(df, "C")[day] == pytest.approx(1.0)
    assert values(df, "H")[day] == pytest.approx(1.1)
    assert values(df, "AVGC20")[day] == pytest.approx(1.0)
    assert values(df, "MAXH20")[day] == pytest.approx(1.1)
    assert values(df, "ATR14")[day] == pytest.approx(0.2)  # dollars at the day
    assert values(df, "V")[day] == pytest.approx(30e6)  # shares as traded that day
    assert values(df, "DVOL20")[day] == pytest.approx(30e6)  # 1 $ x 30 M shares
    # price filter and dollar volume (MAR-002): the price fails, the dollar volume passes
    assert values(df, "C >= 5")[day] is False
    assert values(df, "DVOL20 >= 20000000")[day] is True
    assert values(df, "C >= 5 AND DVOL20 >= 20000000")[day] is False
    # after the split the same filters read the new quote
    assert values(df, "C")[day + 1] == pytest.approx(100.0)
    assert values(df, "C >= 5")[day + 1] is True
    # a window across the split mixes no scales: the dollar volume of each day is kept
    assert values(df, "DVOL20")[day + 5] == pytest.approx((15 * 30e6 + 5 * 30e6) / 20)
    assert values(df, "AVGC20")[day + 5] == pytest.approx(100.0)  # history seen at day + 5


def test_time_series_of_a_value_at_t_is_refused() -> None:
    with pytest.raises(ExpressionError, match="échelle du jour"):
        compile_expression("count(C > 5, 10) >= 3")
    compile_expression("count(C > AVGC20, 10) >= 3")  # same scale on both sides: fine


def test_unknown_values_follow_kleene_logic() -> None:
    df = frame(bars("A", [1.0, 2.0]))
    assert values(df, "AVGC2 > 0 AND C > 5") == [False, False]
    assert values(df, "AVGC2 > 0 OR C > 0") == [True, True]
    assert values(df, "AVGC2 > 0") == [None, True]
    assert values(df, "MKT_CAP > 0") == [None, None]
