"""Research periods of a run (D62, replaces D23).

A run covers [start, end]. It may lie in the train period (free), touch the test period
(each run there increments the trial counter of the strategy family, P1-13) or touch the
validation period, which is locked: refused without the explicit unlock flag
(`--unlock-validation`), and every unlock is logged by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from noam.strategy.schema import PeriodName, Periods


class LockedPeriodError(PermissionError):
    """A run touches the validation period without --unlock-validation."""


@dataclass(frozen=True)
class PeriodUse:
    touched: tuple[PeriodName, ...]
    counts_as_trial: bool  # touches the test period
    unlocks_validation: bool  # touches the validation period (allowed by the flag)


def check_run_period(
    periods: Periods, start: date, end: date, *, unlock_validation: bool = False
) -> PeriodUse:
    """Which periods a run over [start, end] touches; raises if validation is locked."""
    if end < start:
        raise ValueError("la fin du run précède son début")
    touched: tuple[PeriodName, ...] = tuple(
        name for name, p in periods.named() if start <= p.end and p.start <= end
    )
    if "validation" in touched and not unlock_validation:
        v = periods.validation
        raise LockedPeriodError(
            f"la période de validation ({v.start} → {v.end}) est verrouillée : "
            "relancer avec --unlock-validation (déverrouillage journalisé)"
        )
    return PeriodUse(
        touched=touched,
        counts_as_trial="test" in touched,
        unlocks_validation="validation" in touched,
    )
