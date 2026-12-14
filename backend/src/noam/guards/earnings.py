"""HR-05: a position held into an earnings announcement (EXP-005, D53, D71).

The position is kept through the announcement if and only if its latent gain since the
entry, in %, is >= `adr_multiple` x ADR20 of D-1; otherwise it is sold at the last window of
trading before the announcement. The review runs `review_minutes_before_close` minutes
before the close of that session (15:45, or 12:45 on a half day): the gain is read on the
close of the bar before (15:44) and the exit is a market order at the Open of the review
minute (D71).

The session reviewed is the one before the reaction session of the announcement
(`noam.data.events.earnings`): the eve of an announcement before the open (unknown time and
filings during the session included, D53), the day itself of an announcement after the
close. Approximate dates (10-Q / 10-K without an 8-K 2.02, `proxy`): the announcement is
assumed before the open of `filing_date - proxy_window_days` calendar days (D56, D71). 6-K
dates go through `guard_dates` (moved `sixk_shift_sessions` sessions earlier, D59).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.events.earnings import guard_dates
from noam.strategy.hard_rules import HardRules

RULE = "HR-05"


@dataclass(frozen=True)
class EarningsHold:
    enabled: bool
    adr_multiple: float
    review_minutes_before_close: int
    proxy_window_days: int
    sixk_shift_sessions: int


def hold_rule(hard: HardRules, overrides: dict[str, Any] | None = None) -> EarningsHold:
    """HR-05 parameters, tightened by the strategy's `account_rules` (already checked)."""
    rule = hard.find(RULE)
    if rule is None:
        raise ValueError(f"{RULE} absente de config/hard_rules.yaml")
    params = dict(rule.params)
    enabled = rule.enabled
    for key, raw in (overrides or {}).items():
        if hard.find(key) is not rule:
            continue
        if isinstance(raw, dict):
            items: dict[str, Any] = dict(raw)  # pyright: ignore[reportUnknownArgumentType]
            enabled = bool(items.pop("enabled", enabled))
            params.update(items)
    return EarningsHold(
        enabled=enabled,
        adr_multiple=float(params["adr_multiple"]),
        review_minutes_before_close=int(params["review_minutes_before_close"]),
        proxy_window_days=int(params["proxy_window_days"]),
        sixk_shift_sessions=int(params["sixk_shift_sessions"]),
    )


def review_sessions(
    earnings: pl.DataFrame, rule: EarningsHold, calendar: TradingCalendar
) -> pl.DataFrame:
    """instrument_id, review_session (the last session before the announcement), source,
    proxy, announced (date assumed for the announcement): one row per instrument and
    review session."""
    schema = {
        "instrument_id": pl.String,
        "review_session": pl.Date,
        "source": pl.String,
        "proxy": pl.Boolean,
        "announced": pl.Date,
    }
    if earnings.height == 0:
        return pl.DataFrame(schema=schema)
    rows = guard_dates(earnings, sixk_shift_sessions=rule.sixk_shift_sessions, calendar=calendar)
    out: list[dict[str, Any]] = []
    window = timedelta(days=rule.proxy_window_days)
    for iid, reaction, filed, source, proxy in rows.select(
        "instrument_id", "reaction_session", "filing_date", "source", "proxy"
    ).iter_rows():
        if proxy:
            day: date = filed - window
            reaction = day if calendar.is_session(day) else calendar.next_session(day)
            announced = day
        else:
            announced = reaction
        out.append(
            {
                "instrument_id": iid,
                "review_session": calendar.previous_session(reaction),
                "source": source,
                "proxy": bool(proxy),
                "announced": announced,
            }
        )
    return (
        pl.DataFrame(out, schema=schema)
        .sort("instrument_id", "review_session", "proxy")
        .unique(subset=["instrument_id", "review_session"], keep="first", maintain_order=True)
    )


def holds(gain_pct: float, adr_pct: float | None, rule: EarningsHold) -> bool | None:
    """True: keep through the announcement; False: sell before; None: ADR20 unknown (the
    position is sold, a missing input never keeps a risk, EXE-009)."""
    if adr_pct is None:
        return None
    return gain_pct >= rule.adr_multiple * adr_pct - 1e-9
