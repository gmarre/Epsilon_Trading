"""Daily indicators and the TC2000-like expression language (P1-06).

Indicators are Polars expressions evaluated over a frame sorted by instrument then session.
Prices are computed on the split-adjusted series of `base/daily_adj` and brought back to
the scale of the evaluated session t (ADR 0009): a split after t never changes a level in
dollars seen at t.
"""
