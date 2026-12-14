"""Hard rules checked before a new entry in pass C: HR-01 to HR-04 (EXP-001 to EXP-004, D25).

Parameters come from config/hard_rules.yaml, tightened by the strategy's `account_rules`
(already checked by the validator: never loosened). A disabled rule is None.

- HR-01: at most `max_risky` risky trades at once, the entry being reserved included. A
  trade is risky while a tranche held has a stop strictly under its entry (EXP-001).
- HR-02: at most `max_new` new positions per session, counted at the first fill (EXP-002).
- HR-03: no entry during the session before a scheduled macro event (FOMC, CPI, PCE, Jackson
  Hole): the `eve_session` of `events/macro_calendar.csv` (D54, D55); no calendar, no entry.
- HR-04: no entry when an announcement falls in [t, t + `days` days] (EXP-004): the instant
  of an 8-K is its acceptance time; a 6-K date is moved `sixk_shift_sessions` sessions earlier
  and taken before the open (D59); an approximate date (10-Q / 10-K, `proxy`) blocks the
  `proxy_blackout_days` calendar days before its filing date (D56). An instrument without any
  announcement within `unknown_window_days` days of the session is `earnings_unknown`: not
  blocked unless `unknown_date_blocks` (D52).
"""

from __future__ import annotations

import bisect
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import polars as pl

from noam.core.calendar import TradingCalendar
from noam.data.events.earnings import SOURCE_6K, guard_dates
from noam.strategy.hard_rules import HardRules


@dataclass(frozen=True)
class EarningsBlackout:
    days: int
    unknown_date_blocks: bool
    unknown_window_days: int
    proxy_blackout_days: int
    sixk_shift_sessions: int


@dataclass(frozen=True)
class EntryRules:
    max_risky: int | None  # HR-01
    max_new: int | None  # HR-02
    macro_events: tuple[str, ...] | None  # HR-03
    block_event_day: bool
    earnings: EarningsBlackout | None  # HR-04


def _params(
    hard: HardRules, rule_id: str, overrides: dict[str, Any]
) -> tuple[bool, dict[str, Any]]:
    rule = hard.find(rule_id)
    if rule is None:
        raise ValueError(f"{rule_id} absente de config/hard_rules.yaml")
    params = dict(rule.params)
    enabled = rule.enabled
    for key, raw in overrides.items():
        if hard.find(key) is not rule:
            continue
        if isinstance(raw, dict):
            items: dict[str, Any] = dict(raw)  # pyright: ignore[reportUnknownArgumentType]
            enabled = bool(items.pop("enabled", enabled))
            params.update(items)
        elif len(rule.params) == 1:
            params[next(iter(rule.params))] = raw
    return enabled, params


def entry_rules(hard: HardRules, overrides: dict[str, Any] | None = None) -> EntryRules:
    """HR-01 to HR-04 of config/hard_rules.yaml, tightened by `account_rules`."""
    o = overrides or {}
    on1, p1 = _params(hard, "HR-01", o)
    on2, p2 = _params(hard, "HR-02", o)
    on3, p3 = _params(hard, "HR-03", o)
    on4, p4 = _params(hard, "HR-04", o)
    return EntryRules(
        max_risky=int(p1["max_risky"]) if on1 else None,
        max_new=int(p2["max_new"]) if on2 else None,
        macro_events=tuple(str(e) for e in p3["events"]) if on3 else None,
        block_event_day=bool(p3.get("block_event_day", False)),
        earnings=EarningsBlackout(
            days=int(p4["days"]),
            unknown_date_blocks=bool(p4["unknown_date_blocks"]),
            unknown_window_days=int(p4["unknown_window_days"]),
            proxy_blackout_days=int(p4["proxy_blackout_days"]),
            sixk_shift_sessions=int(p4["sixk_shift_sessions"]),
        )
        if on4
        else None,
    )


def macro_blocked_sessions(
    frame: pl.DataFrame, events: tuple[str, ...], block_event_day: bool, calendar: TradingCalendar
) -> dict[date, str]:
    """Sessions HR-03 blocks (from `read_macro_calendar`), with the events that block them."""
    out: dict[date, list[str]] = {}
    rows = frame.filter(pl.col("type").is_in(list(events)))
    for day, kind, eve in rows.select("date", "type", "eve_session").iter_rows():
        out.setdefault(eve, []).append(f"{kind} {day}")
        if block_event_day and calendar.is_session(day):
            out.setdefault(day, []).append(f"{kind} {day} (jour même)")
    return {d: ", ".join(sorted(v)) for d, v in out.items()}


@dataclass(frozen=True)
class EarningsCheck:
    blocked: bool
    unknown: bool  # no announcement known within the window (earnings_unknown, D52)
    detail: str | None


class EarningsIndex:
    """HR-04 lookups per instrument (instants of exact dates, filing dates of proxies)."""

    def __init__(
        self, earnings: pl.DataFrame, rule: EarningsBlackout, calendar: TradingCalendar
    ) -> None:
        self.rule = rule
        rows = guard_dates(
            earnings, sixk_shift_sessions=rule.sixk_shift_sessions, calendar=calendar
        )
        exact: dict[str, list[tuple[datetime, str]]] = {}
        proxy: dict[str, list[date]] = {}
        known: dict[str, list[date]] = {}
        for iid, session, timing, accepted, filed, source, is_proxy in rows.select(
            "instrument_id", "session", "timing", "accepted_at", "filing_date", "source", "proxy"
        ).iter_rows():
            if is_proxy:
                proxy.setdefault(iid, []).append(filed)
                known.setdefault(iid, []).append(filed)
                continue
            if source == SOURCE_6K or accepted is None:
                instant = (
                    calendar.session_close(session)
                    if timing == "after_close"
                    else calendar.session_open(session)
                )
            else:
                instant = accepted
            exact.setdefault(iid, []).append((instant, f"{source} {session}"))
            known.setdefault(iid, []).append(session)
        self.exact = {k: sorted(v) for k, v in exact.items()}
        self.exact_ts = {k: [x for x, _ in v] for k, v in self.exact.items()}
        self.proxy = {k: sorted(v) for k, v in proxy.items()}
        self.known = {k: sorted(v) for k, v in known.items()}

    def check(self, instrument_id: str, ts: datetime, session: date) -> EarningsCheck:
        r = self.rule
        known = self.known.get(instrument_id, [])
        window = timedelta(days=r.unknown_window_days)
        i = bisect.bisect_left(known, session - window)
        unknown = not (i < len(known) and known[i] <= session + window)
        stamps = self.exact_ts.get(instrument_id, [])
        j = bisect.bisect_left(stamps, ts)
        if j < len(stamps) and stamps[j] <= ts + timedelta(days=r.days):
            return EarningsCheck(True, unknown, self.exact[instrument_id][j][1])
        filings = self.proxy.get(instrument_id, [])
        k = bisect.bisect_left(filings, session)
        if k < len(filings) and filings[k] <= session + timedelta(days=r.proxy_blackout_days):
            return EarningsCheck(True, unknown, f"10q_proxy {filings[k]}")
        if unknown and r.unknown_date_blocks:
            return EarningsCheck(True, unknown, "date inconnue")
        return EarningsCheck(False, unknown, None)
