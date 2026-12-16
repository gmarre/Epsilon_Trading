"""Hand-made daily series for the measures and the lines of the laboratory."""

from __future__ import annotations

import math
import random

import polars as pl

from fixtures.features_factory import bars, frame


def leg_rows() -> pl.DataFrame:
    """20 flat sessions drifting down to a low of 88 (session 24), a rise of ten sessions to a
    high of 122 (session 34), then six calmer sessions."""
    close = [100 - 0.1 * i for i in range(20)] + [97, 95, 93, 92, 90]
    close += [93, 96, 99, 102, 105, 108, 111, 114, 117, 120]
    close += [118, 117, 117.5, 117, 116.5, 117]
    volume = [1e6] * 25 + [3e6] * 10 + [1.5e6] * 6
    half = [2.0] * 35 + [1.0] * 6
    return frame(
        bars(
            "A",
            close,
            high=[c + h for c, h in zip(close, half, strict=True)],
            low=[c - h for c, h in zip(close, half, strict=True)],
            open_=[c - h for c, h in zip(close, half, strict=True)],
            volume=volume,
        )
    )


def noisy(n: int, *, split_at: int | None = None) -> pl.DataFrame:
    """Random walk; with `split_at`, the adjustment factor doubles from this session on, as a
    reverse split after it would rescale the history."""
    rng = random.Random(3)
    close = [50.0]
    for _ in range(n - 1):
        close.append(close[-1] * math.exp(rng.gauss(0.002, 0.03)))
    open_ = [c * math.exp(rng.gauss(0, 0.01)) for c in close]
    high = [max(o, c) * (1 + abs(rng.gauss(0, 0.02))) for o, c in zip(open_, close, strict=True)]
    low = [min(o, c) * (1 - abs(rng.gauss(0, 0.02))) for o, c in zip(open_, close, strict=True)]
    volume = [rng.uniform(5e5, 5e6) for _ in range(n)]
    factor = [1.0] * n if split_at is None else [1.0 if i >= split_at else 0.25 for i in range(n)]
    return frame(
        bars(
            "A",
            [c * f for c, f in zip(close, factor, strict=True)],
            open_=[c * f for c, f in zip(open_, factor, strict=True)],
            high=[c * f for c, f in zip(high, factor, strict=True)],
            low=[c * f for c, f in zip(low, factor, strict=True)],
            volume=[v / f for v, f in zip(volume, factor, strict=True)],
            factor=factor,
        )
    )
