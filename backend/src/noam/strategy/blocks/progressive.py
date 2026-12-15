"""Progressive exposure: defensive levels START, DD1 to DD4 (MM-004, MM-008, SPEC section 15)
and the exceptional permission (MM-009, coded and disabled by default, D12).

A trade is counted once it is entirely closed, with r = net PnL / R_monétaire (MM-008).
With the neutral band b (D76, `neutral_band_R`), r < -b is a loss, r > b a gain, anything
else a flat result. After each closed trade, in this order:

- loss debt L = max(0, L - r), r as is (D76); a loss adds one to the consecutive losses, a
  flat result or a gain resets them;
- in a DD level, the recovery C += r (as is), and a gain counts as a win at this level;
- at START, a gain extends the winning streak (its count, its total in R and its entry
  sessions, read by MM-009), anything else resets it;
- down one level when L >= `down_after_loss_debt_R` or after `down_after_consecutive_losses`
  losses (down wins over up); otherwise, in DD, up one level when C >= `up_after_recovery_R`
  with at least `up_min_wins` wins at this level;
- after a change, or a new low threshold in DD4, every counter is reset (no carry-over).

START does not go up and DD4 does not go down. The new level applies to the next entry.

A deep level is no longer absorbing (D76): the shadow trades of pass C (signals refused only
by the budget or the cost gate of the level) feed `Ladder.close_trade` like real trades.

Pure state machines: no I/O; the caller feeds them in the order of the closes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from noam.strategy import schema as s

LEVELS = ("START", "DD1", "DD2", "DD3", "DD4")
EPS = 1e-12


@dataclass
class Ladder:
    rates_pct: dict[str, float]
    down_debt_R: float
    down_losses: int
    up_recovery_R: float
    up_wins: int
    neutral_band_R: float = 0.0
    level: int = 0
    loss_debt: float = 0.0
    consecutive_losses: int = 0
    recovery: float = 0.0
    level_wins: int = 0

    @classmethod
    def from_strategy(cls, risk: s.Risk) -> Ladder | None:
        """The ladder of the strategy, None when disabled (base_pct is then used)."""
        dd = risk.drawdown_ladder
        if not dd.enabled:
            return None
        assert dd.rates_pct is not None
        assert dd.down_after_loss_debt_R is not None
        assert dd.down_after_consecutive_losses is not None
        assert dd.up_after_recovery_R is not None
        assert dd.up_min_wins is not None
        missing = [name for name in LEVELS if name not in dd.rates_pct]
        if missing:
            raise ValueError(f"drawdown_ladder.rates_pct : manque {', '.join(missing)}")
        return cls(
            rates_pct={k: float(v) for k, v in dd.rates_pct.items()},
            down_debt_R=dd.down_after_loss_debt_R,
            down_losses=dd.down_after_consecutive_losses,
            up_recovery_R=dd.up_after_recovery_R,
            up_wins=dd.up_min_wins,
            neutral_band_R=dd.neutral_band_R,
        )

    @property
    def name(self) -> str:
        return LEVELS[self.level]

    def rate_pct(self) -> float:
        return self.rates_pct[self.name]

    def close_trade(self, r: float) -> str | None:
        """Count a closed trade; returns the change (`START→DD1`) or None."""
        band = self.neutral_band_R
        self.loss_debt = max(0.0, self.loss_debt - r)
        self.consecutive_losses = self.consecutive_losses + 1 if r < -band - EPS else 0
        if self.level > 0:
            self.recovery += r
            if r > band + EPS:
                self.level_wins += 1
        down = (
            self.loss_debt >= self.down_debt_R - EPS or self.consecutive_losses >= self.down_losses
        )
        if down:
            before = self.level
            self.level = min(self.level + 1, len(LEVELS) - 1)
            self._reset()
            return None if before == self.level else f"{LEVELS[before]}→{self.name}"
        if (
            self.level > 0
            and self.recovery >= self.up_recovery_R - EPS
            and self.level_wins >= self.up_wins
        ):
            before = self.level
            self.level -= 1
            self._reset()
            return f"{LEVELS[before]}→{self.name}"
        return None

    def at_least(self, level: int) -> str | None:
        """MM-009: after the loss of an exceptional trade, the level is at least `level`."""
        if self.level >= level:
            return None
        before = self.level
        self.level = level
        self._reset()
        return f"{LEVELS[before]}→{self.name}"

    def _reset(self) -> None:
        self.loss_debt = 0.0
        self.consecutive_losses = 0
        self.recovery = 0.0
        self.level_wins = 0


@dataclass(frozen=True)
class ExceptionalRule:
    """MM-009 parameters (SPEC defaults; `risk.exceptional_permission.params` overrides)."""

    enabled: bool = False
    min_wins: int = 7
    min_cumulative_R: float = 19.8
    min_entry_sessions: int = 5
    required_SA: float = 1.5
    max_drawdown_pct: float = 2.0
    rate_pct: float = 2.0
    cap_pct: float = 3.0
    expiry_sessions: int = 2

    @classmethod
    def from_strategy(cls, risk: s.Risk) -> ExceptionalRule:
        p = risk.exceptional_permission
        known = set(cls.__dataclass_fields__) - {"enabled"}
        unknown = sorted(set(p.params) - known)
        if unknown:
            raise ValueError(f"exceptional_permission.params inconnus : {', '.join(unknown)}")
        values: dict[str, float | int | bool] = {"enabled": p.enabled, **p.params}
        return cls(
            enabled=bool(values["enabled"]),
            min_wins=int(values.get("min_wins", cls.min_wins)),
            min_cumulative_R=float(values.get("min_cumulative_R", cls.min_cumulative_R)),
            min_entry_sessions=int(values.get("min_entry_sessions", cls.min_entry_sessions)),
            required_SA=float(values.get("required_SA", cls.required_SA)),
            max_drawdown_pct=float(values.get("max_drawdown_pct", cls.max_drawdown_pct)),
            rate_pct=float(values.get("rate_pct", cls.rate_pct)),
            cap_pct=float(values.get("cap_pct", cls.cap_pct)),
            expiry_sessions=int(values.get("expiry_sessions", cls.expiry_sessions)),
        )


@dataclass
class Exceptional:
    """MM-009: one permission at START after a long enough winning streak."""

    rule: ExceptionalRule
    neutral_band_R: float = 0.0  # MM-008 (D76): a flat result breaks the streak
    streak: int = 0
    streak_R: float = 0.0
    sessions: set[date] = field(default_factory=set[date])
    expires: date | None = None  # last session the permission may be used (until its close)
    created: int = 0
    used: int = 0

    @property
    def pending(self) -> bool:
        return self.expires is not None

    def close_trade(self, r: float, entry_session: date, level: int, expiry: date) -> bool:
        """Count a closed trade (the ladder's level before it); True when a permission is
        created. `expiry`: the session `expiry_sessions` after the close session."""
        if r <= self.neutral_band_R + EPS:
            self.expires = None  # cancelled by a loss or a flat result
            self._reset()
            return False
        if level != 0:
            self._reset()
            return False
        self.streak += 1
        self.streak_R += r
        self.sessions.add(entry_session)
        if not self.rule.enabled or self.pending:
            return False
        if (
            self.streak >= self.rule.min_wins
            and self.streak_R >= self.rule.min_cumulative_R - EPS
            and len(self.sessions) >= self.rule.min_entry_sessions
        ):
            self.expires = expiry
            self.created += 1
            self._reset()
            return True
        return False

    def usable(
        self, session: date, sa: float, drawdown_pct: float, other_risky: int, pending: int
    ) -> bool:
        return (
            self.rule.enabled
            and self.expires is not None
            and session <= self.expires
            and abs(sa - self.rule.required_SA) < 1e-9
            and drawdown_pct <= self.rule.max_drawdown_pct + EPS
            and other_risky == 0
            and pending == 0
        )

    def expire(self, session: date) -> None:
        if self.expires is not None and session > self.expires:
            self.expires = None

    def consume(self) -> None:
        self.expires = None
        self.used += 1

    def _reset(self) -> None:
        self.streak = 0
        self.streak_R = 0.0
        self.sessions = set()
