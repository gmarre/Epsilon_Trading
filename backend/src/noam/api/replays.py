"""Replay review in two levels: what the server keeps, reveals and refuses (D88, ADR 0107).

The server alone knows what was shown and when: each revealed bar has its row and its instant
(clock of the server), each mark and each decision is kept, never erased (`ended` says why a
mark no longer counts). A session revealed without any active mark posed while it was the
last one is a "not yet" (D88). No route returns a trade result.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal

import polars as pl
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from noam.core.calendar import TradingCalendar
from noam.core.clock import Clock
from noam.lab import replay as rp

MarkKind = Literal[
    "consolidation_start",
    "setup_ready",
    "resistance",
    "missed",
    "anticipation",
    "support",
    "note",
]
LAST_SESSION_KINDS = ("setup_ready", "resistance", "missed", "anticipation", "support", "note")
ALERT_ROLE = "consolidation_low"  # the support whose break is signalled (setup invalidated)
SUPPORT_ROLES = ("consolidation_low", "wider")
REASONS = ("false_breakout", "low_rvol", "gap_too_large", "weak_market", "other")
CENT = 0.005

metadata = sa.MetaData()

replays_table = sa.Table(
    "replays",
    metadata,
    sa.Column("id", sa.String(40), primary_key=True),
    sa.Column("dataset", sa.String(64), nullable=False),
    sa.Column("seed", sa.Integer, nullable=False),
    sa.Column("instrument_id", sa.String(64), nullable=False),
    sa.Column("ticker", sa.String(16), nullable=False),
    sa.Column("anchor", sa.String(10), nullable=False),
    sa.Column("sa", sa.Float, nullable=True),
    sa.Column("context_start", sa.String(10), nullable=False),
    sa.Column("window_start", sa.String(10), nullable=False),
    sa.Column("window_end", sa.String(10), nullable=False),
    sa.Column("created_at", sa.String(32), nullable=False),
    # a replay set aside (`trial`: opened before the protocol of the alerts, 24/12), kept as is
    sa.Column("retired", sa.String(16), nullable=True),
    sa.Column("retired_at", sa.String(32), nullable=True),
    sa.Column("replaces", sa.String(40), nullable=True),  # the trial replay it replaces
)
REPLAY_ADDED_COLUMNS = ("retired", "retired_at", "replaces")
reveals_table = sa.Table(
    "replay_reveals",
    metadata,
    sa.Column("replay_id", sa.String(40), primary_key=True),
    sa.Column("kind", sa.String(8), primary_key=True),  # daily | intraday
    sa.Column("session", sa.String(10), primary_key=True),
    sa.Column("rank", sa.Integer, primary_key=True),  # position in the window, or 5-min bar
    sa.Column("revealed_at", sa.String(32), nullable=False),
)
intraday_table = sa.Table(
    "replay_intraday",
    metadata,
    sa.Column("replay_id", sa.String(40), primary_key=True),
    sa.Column("session", sa.String(10), primary_key=True),
    sa.Column("setup_mark_id", sa.Integer, nullable=False),  # the line of the alert
    sa.Column("opened_at", sa.String(32), nullable=False),
    sa.Column("closed_at", sa.String(32), nullable=True),
    sa.Column("alert_id", sa.Integer, nullable=True),  # null: opened by a ready setup (trial)
)
INTRADAY_ADDED_COLUMNS = ("alert_id",)
alerts_table = sa.Table(
    "replay_alerts",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("replay_id", sa.String(40), nullable=False, index=True),
    sa.Column("mark_id", sa.Integer, nullable=False),  # the line: resistance or support
    sa.Column("direction", sa.String(4), nullable=False),  # up | down
    sa.Column("armed_at", sa.String(32), nullable=False),
    sa.Column("position", sa.Integer, nullable=False),  # window sessions revealed when armed
    sa.Column("ended_at", sa.String(32), nullable=True),
    sa.Column("ended", sa.String(16), nullable=True),  # triggered | disarmed | replaced | deleted
    sa.Column("session", sa.String(10), nullable=True),  # of the crossing
    sa.Column("time", sa.String(24), nullable=True),  # 5-minute candle of the crossing (UTC)
    sa.Column("level", sa.Float, nullable=True),  # the line at the session of the crossing
    sa.Column("threshold", sa.Float, nullable=True),  # the line passed by one tick
)
marks_table = sa.Table(
    "replay_marks",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("replay_id", sa.String(40), nullable=False, index=True),
    sa.Column("kind", sa.String(24), nullable=False),
    sa.Column("session", sa.String(10), nullable=False),
    sa.Column("position", sa.Integer, nullable=False),
    sa.Column("payload", sa.Text, nullable=False),  # line, stop, entry, comment (JSON)
    sa.Column("created_at", sa.String(32), nullable=False),
    sa.Column("ended_at", sa.String(32), nullable=True),
    sa.Column("ended", sa.String(16), nullable=True),  # deleted | replaced
)
decisions_table = sa.Table(
    "replay_decisions",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("replay_id", sa.String(40), nullable=False, index=True),
    sa.Column("session", sa.String(10), nullable=False),
    sa.Column("kind", sa.String(10), nullable=False),  # entry | no_entry
    sa.Column("time", sa.String(24), nullable=True),
    sa.Column("price", sa.Float, nullable=True),
    sa.Column("stop", sa.Float, nullable=True),
    sa.Column("reason", sa.String(20), nullable=True),
    sa.Column("revealed", sa.Integer, nullable=False),
    sa.Column("created_at", sa.String(32), nullable=False),
)


class ReplayNotFound(LookupError):
    pass


class ReplayRefused(ValueError):
    """422: a mark or a decision the rules refuse."""


class ReplayConflict(ValueError):
    """409: the step asked is not possible in the current state."""


@dataclass
class _Replay:
    row: dict[str, Any]
    sessions: list[date]  # the window
    revealed: int
    reveals: dict[tuple[str, date, int], str]  # (kind, session, rank) -> revealed_at
    marks: list[dict[str, Any]]  # active ones, in order
    intraday: dict[str, Any] | None  # the open 5-min session
    decision: dict[str, Any] | None  # its current decision
    alerts: list[dict[str, Any]]  # all of them, in order

    @property
    def armed(self) -> list[dict[str, Any]]:
        return [a for a in self.alerts if a["ended"] is None]

    def crossed(self, day: date) -> list[dict[str, Any]]:
        """Alerts triggered at the session `day`."""
        return [
            a for a in self.alerts if a["ended"] == "triggered" and a["session"] == day.isoformat()
        ]

    @property
    def awaiting_decision(self) -> bool:
        """The resistance was crossed in the open session: E or N before anything else."""
        if self.intraday is None or self.decision is not None:
            return False
        day = date.fromisoformat(self.intraday["session"])
        return any(a["direction"] == "up" for a in self.crossed(day))

    @property
    def id(self) -> str:
        return str(self.row["id"])

    @property
    def last_shown(self) -> date:
        """Last session shown: the last revealed one, else the last one of the context."""
        if self.revealed:
            return self.sessions[self.revealed - 1]
        return date.fromisoformat(self.row["context_end"])

    @property
    def next_session(self) -> date | None:
        return self.sessions[self.revealed] if self.revealed < len(self.sessions) else None


class ReplayStore:
    def __init__(
        self,
        engine: Engine,
        clock: Clock,
        calendar: TradingCalendar,
        data_root: Path,
        store: Callable[[str], Path],
    ) -> None:
        """`store(dataset)`: folder of the feature store of a dataset (its daily bars)."""
        self.engine = engine
        self.clock = clock
        self.calendar = calendar
        self.data_root = data_root
        self.store = store
        self._daily: dict[str, pl.DataFrame] = {}
        self._five: dict[tuple[str, date], list[dict[str, Any]]] = {}
        metadata.create_all(engine)
        _add_missing_columns(engine, replays_table, REPLAY_ADDED_COLUMNS)
        _add_missing_columns(engine, intraday_table, INTRADAY_ADDED_COLUMNS)

    # --- the draw --------------------------------------------------------------------------

    def add_windows(self, windows: list[rp.Window], dataset: str, seed: int) -> int:
        """Writes the windows not drawn yet; returns how many were added."""
        now = self._now()
        with self.engine.begin() as conn:
            known = {r[0] for r in conn.execute(sa.select(replays_table.c.id))}
            rows = [
                {
                    "id": w.id,
                    "dataset": dataset,
                    "seed": seed,
                    "instrument_id": w.instrument_id,
                    "ticker": w.ticker,
                    "anchor": w.anchor.isoformat(),
                    "sa": w.sa,
                    "context_start": w.context_start.isoformat(),
                    "window_start": w.window_start.isoformat(),
                    "window_end": w.window_end.isoformat(),
                    "created_at": now,
                }
                for w in windows
                if w.id not in known
            ]
            if rows:
                conn.execute(replays_table.insert(), rows)
        return len(rows)

    def replace_trials(
        self, trials: dict[str, rp.Window], dataset: str, seed: int
    ) -> list[tuple[str, str]]:
        """Sets each trial replay aside (`retired` = `trial`, nothing of it erased) and writes
        the window that replaces it, in one transaction. Returns (trial, new) pairs; a trial
        already set aside is left as is."""
        now = self._now()
        done: list[tuple[str, str]] = []
        with self.engine.begin() as conn:
            known = {r.id: r.retired for r in conn.execute(sa.select(replays_table))}
            for old, w in trials.items():
                if old not in known:
                    raise ReplayNotFound(f"rejeu inconnu : {old}")
                if known[old] is not None or w.id in known:
                    continue
                conn.execute(
                    replays_table.update()
                    .where(replays_table.c.id == old)
                    .values(retired="trial", retired_at=now)
                )
                conn.execute(
                    replays_table.insert().values(
                        id=w.id,
                        dataset=dataset,
                        seed=seed,
                        instrument_id=w.instrument_id,
                        ticker=w.ticker,
                        anchor=w.anchor.isoformat(),
                        sa=w.sa,
                        context_start=w.context_start.isoformat(),
                        window_start=w.window_start.isoformat(),
                        window_end=w.window_end.isoformat(),
                        created_at=now,
                        replaces=old,
                    )
                )
                done.append((old, w.id))
        return done

    # --- reading -----------------------------------------------------------------------------

    def list(self) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            rows = [
                r._asdict()
                for r in conn.execute(
                    sa.select(replays_table).where(replays_table.c.retired.is_(None))
                )
            ]
            counts = dict(
                conn.execute(
                    sa.select(reveals_table.c.replay_id, sa.func.count())
                    .where(reveals_table.c.kind == "daily")
                    .group_by(reveals_table.c.replay_id)
                ).all()
            )
            open_ = {
                r[0]
                for r in conn.execute(
                    sa.select(intraday_table.c.replay_id).where(
                        intraday_table.c.closed_at.is_(None)
                    )
                )
            }
        out: list[dict[str, Any]] = []
        # by year, then by the opaque id: nothing finer of the anchor shows (ADR 0107)
        for r in sorted(rows, key=lambda x: (x["anchor"][:4], x["id"])):
            n = int(counts.get(r["id"], 0))
            total = len(self._window(r))
            status = "new" if n == 0 and r["id"] not in open_ else "started"
            if n >= total and r["id"] not in open_:
                status = "done"
            out.append(
                {
                    "id": r["id"],
                    "instrument_id": r["instrument_id"],
                    "ticker": r["ticker"],
                    "year": int(r["anchor"][:4]),
                    "sessions": total,
                    "revealed": n,
                    "status": status,
                }
            )
        return out

    def state(self, replay_id: str) -> dict[str, Any]:
        return self._render(self._load(replay_id))

    # --- a step ------------------------------------------------------------------------------

    def next(
        self, replay_id: str, revealed: int | None = None, intraday_revealed: int | None = None
    ) -> dict[str, Any]:
        """One step (ADR 0107, § 5): one candle, daily or of 5 minutes."""
        return self._move(replay_id, revealed, intraday_revealed, to_alert=False)

    def advance(
        self, replay_id: str, revealed: int | None = None, intraday_revealed: int | None = None
    ) -> dict[str, Any]:
        """« Avancer jusqu'à l'alerte » (§ 5): the 5-minute candles revealed one by one until
        the first that crosses an armed alert, else to the end of the session, which closes and
        shows its daily candle. The same whether the day crosses or not."""
        return self._move(replay_id, revealed, intraday_revealed, to_alert=True)

    def _move(
        self, replay_id: str, revealed: int | None, intraday_revealed: int | None, to_alert: bool
    ) -> dict[str, Any]:
        r = self._load(replay_id)
        open_bars = self._intraday_revealed(r)
        if (revealed is not None and revealed != r.revealed) or (
            intraday_revealed is not None and intraday_revealed != open_bars
        ):
            raise ReplayConflict("l'état a changé : rechargez le rejeu")
        if r.row["retired"] is not None:
            raise ReplayConflict("rejeu mis de côté (essai)")
        if r.awaiting_decision:
            raise ReplayConflict("la résistance est franchie : décidez d'abord (E ou N)")
        now = self._now()
        with self.engine.begin() as conn:
            if r.intraday is None:
                if to_alert:
                    raise ReplayConflict("aucune séance en 5 minutes ouverte")
                self._step_daily(conn, r, now)
            elif r.decision is not None:  # decided: nothing more in 5 minutes (D90, a)
                self._close_session(conn, r, now)
            else:
                self._reveal_five(conn, r, open_bars, now, to_alert)
        return self.state(replay_id)

    def _step_daily(self, conn: sa.Connection, r: _Replay, now: str) -> None:
        """No session in 5 minutes open: an armed resistance opens the next one, empty, at
        09:30; else its daily candle is revealed, and an armed low of the consolidation whose
        line the low of the day reached is signalled broken (choice of the owner, 24/12)."""
        nxt = r.next_session
        if nxt is None:
            raise ReplayConflict("fin de la fenêtre")
        up = [a for a in r.armed if a["direction"] == "up"]
        if up and not self._intraday_done(conn, r, nxt):
            conn.execute(
                intraday_table.insert().values(
                    replay_id=r.id,
                    session=nxt.isoformat(),
                    setup_mark_id=up[0]["mark_id"],
                    alert_id=up[0]["id"],
                    opened_at=now,
                    closed_at=None,
                )
            )
            return
        self._reveal_daily(conn, r, now)
        bar = next(
            (b for b in rp.chart_bars(self._rows(r), nxt) if b["time"] == nxt.isoformat()), None
        )
        for a in r.armed:
            level = self._alert_level(r, a, nxt)
            if bar is None or level is None or a["direction"] != "down":
                continue
            threshold = rp.alert_threshold(level, "down")
            if rp.crosses(bar, "down", threshold, 0):
                conn.execute(
                    alerts_table.update()
                    .where(alerts_table.c.id == a["id"])
                    .values(
                        ended_at=now,
                        ended="triggered",
                        session=nxt.isoformat(),
                        time=None,  # seen on the daily candle: no 5-minute candle
                        level=round(level, 6),
                        threshold=threshold,
                    )
                )

    def _reveal_five(
        self, conn: sa.Connection, r: _Replay, open_bars: int, now: str, to_alert: bool
    ) -> None:
        """Reveals the next 5-minute candle (all of them up to a crossing with `to_alert`), each
        checked against the armed alerts; past the last candle, the session closes."""
        assert r.intraday is not None
        day = date.fromisoformat(r.intraday["session"])
        bars = self._five_bars(r, day)
        available = min(len(bars), rp.slots(self.calendar, day))
        armed = [(a, self._alert_level(r, a, day)) for a in r.armed]
        rank = open_bars
        while rank < available:
            bar = bars[rank]
            conn.execute(
                reveals_table.insert().values(
                    replay_id=r.id,
                    kind="intraday",
                    session=day.isoformat(),
                    rank=rank,
                    revealed_at=now,
                )
            )
            rank += 1
            minutes = self.calendar.minutes_since_open(_parse_utc(bar["time"]))
            hit = False
            for alert, level in armed:
                if level is None or alert["ended"] is not None:
                    continue
                threshold = rp.alert_threshold(level, alert["direction"])
                if rp.crosses(bar, alert["direction"], threshold, minutes):
                    alert["ended"] = "triggered"
                    conn.execute(
                        alerts_table.update()
                        .where(alerts_table.c.id == alert["id"])
                        .values(
                            ended_at=now,
                            ended="triggered",
                            session=day.isoformat(),
                            time=bar["time"],
                            level=round(level, 6),
                            threshold=threshold,
                        )
                    )
                    hit = True
            if hit or not to_alert:
                return
        # the session is over without crossing: its alerts stay armed
        self._close_session(conn, r, now)

    def _close_session(self, conn: sa.Connection, r: _Replay, now: str) -> None:
        """Closes the open session in 5 minutes and reveals its daily candle."""
        assert r.intraday is not None
        conn.execute(
            intraday_table.update()
            .where(
                (intraday_table.c.replay_id == r.id)
                & (intraday_table.c.session == r.intraday["session"])
            )
            .values(closed_at=now)
        )
        self._reveal_daily(conn, r, now)

    def _alert_level(self, r: _Replay, alert: dict[str, Any], day: date) -> float | None:
        """Value of the line of `alert` at `day` (an oblique line moves from day to day)."""
        mark = next((m for m in r.marks if m["id"] == alert["mark_id"]), None)
        if mark is None or "line" not in mark["payload"]:
            return None
        line = mark["payload"]["line"]
        return rp.line_level(
            self.calendar,
            (date.fromisoformat(line["start"]["date"]), line["start"]["price"]),
            (date.fromisoformat(line["end"]["date"]), line["end"]["price"]),
            day,
        )

    def disarm(self, replay_id: str, alert_id: int) -> dict[str, Any]:
        """The owner disarms an armed alert; its line stays in sight."""
        r = self._load(replay_id)
        if not any(a["id"] == alert_id for a in r.armed):
            raise ReplayNotFound(f"pas d'alerte armée {alert_id} dans {replay_id}")
        with self.engine.begin() as conn:
            conn.execute(
                alerts_table.update()
                .where(alerts_table.c.id == alert_id)
                .values(ended_at=self._now(), ended="disarmed")
            )
        return self.state(replay_id)

    def _reveal_daily(self, conn: sa.Connection, r: _Replay, now: str) -> None:
        nxt = r.next_session
        assert nxt is not None
        conn.execute(
            reveals_table.insert().values(
                replay_id=r.id,
                kind="daily",
                session=nxt.isoformat(),
                rank=r.revealed + 1,
                revealed_at=now,
            )
        )

    def _intraday_done(self, conn: sa.Connection, r: _Replay, day: date) -> bool:
        return (
            conn.execute(
                sa.select(intraday_table.c.session).where(
                    (intraday_table.c.replay_id == r.id)
                    & (intraday_table.c.session == day.isoformat())
                )
            ).first()
            is not None
        )

    # --- marks -------------------------------------------------------------------------------

    def add_mark(self, replay_id: str, body: dict[str, Any]) -> dict[str, Any]:
        r = self._load(replay_id)
        kind: str = body["kind"]
        if r.row["retired"] is not None:
            raise ReplayRefused("rejeu mis de côté (essai)")
        if r.next_session is None and r.intraday is None:
            raise ReplayRefused("rejeu fini")
        if r.intraday is not None and kind != "note":
            raise ReplayRefused("une séance en 5 minutes est ouverte : décidez d'abord")
        last = r.last_shown
        first = date.fromisoformat(r.row["context_start"])
        asked = body.get("session")
        if kind == "consolidation_start":
            session = asked or last
            if not first <= session <= last:
                raise ReplayRefused(f"séance non montrée : {session}")
        else:
            if asked is not None and asked != last:
                raise ReplayRefused(f"cette marque se pose sur la dernière séance ({last})")
            session = last
        payload: dict[str, Any] = {"comment": body.get("comment") or ""}
        line = body.get("line")
        if kind in ("resistance", "support"):
            if line is None:
                raise ReplayRefused(f"{kind} : le trait manque")
            line_kind = line.get("kind") or "resistance"
            if (kind == "resistance") != (line_kind == "resistance"):
                raise ReplayRefused(f"{kind} : trait de type {line_kind} refusé")
            role = line.get("role")
            if kind == "support" and role not in SUPPORT_ROLES:
                raise ReplayRefused(f"support : rôle {role!r} inconnu ({', '.join(SUPPORT_ROLES)})")
            if kind == "resistance" and role is not None:
                raise ReplayRefused("une résistance n'a pas de rôle")
            payload["line"] = self._line(line, line_kind, role, first, last)
        elif line is not None:
            raise ReplayRefused(f"{kind} : pas de trait")
        if kind == "anticipation":
            stop = body.get("stop")
            close = self._close(r, last)
            if stop is None:
                raise ReplayRefused("anticipation : le stop manque")
            if close is None or not stop < close - 1e-9:
                raise ReplayRefused(
                    f"anticipation : stop {stop} à la clôture ({close}) ou au-dessus"
                )
            entry = body.get("entry") or "next_open"
            if entry != "next_open":
                raise ReplayRefused(f"anticipation : entrée {entry!r} inconnue")
            payload |= {"stop": round(float(stop), 6), "entry": entry}
        elif body.get("stop") is not None or body.get("entry") is not None:
            raise ReplayRefused(f"{kind} : ni stop ni entrée")
        now = self._now()
        # the alert the line arms: a resistance (up), the low of the consolidation (down)
        direction = (
            "up"
            if kind == "resistance"
            else "down"
            if kind == "support" and payload["line"]["role"] == ALERT_ROLE
            else None
        )
        with self.engine.begin() as conn:
            replaced = [
                m["id"]
                for m in r.marks
                if m["kind"] == kind
                and (
                    kind == "resistance"  # one resistance in sight: a new one replaces it
                    or (
                        m["session"] == session.isoformat()
                        and kind in ("setup_ready", "anticipation", "support")
                        and (
                            kind != "support"
                            or m["payload"]["line"]["role"] == payload["line"]["role"]
                        )
                    )
                )
            ]
            if replaced:
                conn.execute(
                    marks_table.update()
                    .where(marks_table.c.id.in_(replaced))
                    .values(ended_at=now, ended="replaced")
                )
            inserted = conn.execute(
                marks_table.insert().values(
                    replay_id=r.id,
                    kind=kind,
                    session=session.isoformat(),
                    position=r.revealed,
                    payload=json.dumps(payload, ensure_ascii=False),
                    created_at=now,
                )
            ).inserted_primary_key
            assert inserted is not None
            mark_id = int(inserted[0])
            ended = [
                a["id"]
                for a in r.armed
                if a["mark_id"] in replaced or (direction and a["direction"] == direction)
            ]
            if ended:
                conn.execute(
                    alerts_table.update()
                    .where(alerts_table.c.id.in_(ended))
                    .values(ended_at=now, ended="replaced")
                )
            if direction is not None:
                conn.execute(
                    alerts_table.insert().values(
                        replay_id=r.id,
                        mark_id=mark_id,
                        direction=direction,
                        armed_at=now,
                        position=r.revealed,
                    )
                )
        return self.state(replay_id)

    def delete_mark(self, replay_id: str, mark_id: int) -> dict[str, Any]:
        r = self._load(replay_id)
        if not any(m["id"] == mark_id for m in r.marks):
            raise ReplayNotFound(f"pas de marque {mark_id} dans {replay_id}")
        if r.intraday is not None and r.intraday["setup_mark_id"] == mark_id:
            raise ReplayConflict(
                f"la séance en 5 minutes du {r.intraday['session']} dépend de cette marque"
            )
        now = self._now()
        with self.engine.begin() as conn:
            conn.execute(
                marks_table.update()
                .where(marks_table.c.id == mark_id)
                .values(ended_at=now, ended="deleted")
            )
            conn.execute(
                alerts_table.update()
                .where(
                    (alerts_table.c.replay_id == r.id)
                    & (alerts_table.c.mark_id == mark_id)
                    & alerts_table.c.ended.is_(None)
                )
                .values(ended_at=now, ended="deleted")
            )
        return self.state(replay_id)

    def _line(
        self, line: dict[str, Any], kind: str, role: str | None, first: date, last: date
    ) -> dict[str, Any]:
        points = []
        for key in ("start", "end"):
            p = line[key]
            day = p["date"]
            if not first <= day <= last:
                raise ReplayRefused(f"point du trait sur une séance non montrée : {day}")
            points.append(
                {"date": day.isoformat(), "price": p["price"], "snapped": p.get("snapped")}
            )
        start, end = sorted(points, key=lambda p: p["date"])
        if start["date"] == end["date"]:
            raise ReplayRefused("les deux points doivent être à des dates différentes")
        return {"kind": kind, "role": role, "start": start, "end": end}

    # --- decision ----------------------------------------------------------------------------

    def decide(self, replay_id: str, body: dict[str, Any]) -> dict[str, Any]:
        r = self._load(replay_id)
        if r.row["retired"] is not None:
            raise ReplayRefused("rejeu mis de côté (essai)")
        if r.intraday is None:
            raise ReplayRefused("aucune séance en 5 minutes ouverte")
        day = date.fromisoformat(r.intraday["session"])
        n = self._intraday_revealed(r)
        bars = self._five_bars(r, day)[:n]
        values: dict[str, Any] = {"time": None, "price": None, "stop": None, "reason": None}
        if body["kind"] == "entry":
            at = body.get("time")
            if isinstance(at, datetime):  # the instant, whatever its writing
                at = at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            crossing = next((a for a in r.crossed(day) if a["direction"] == "up"), None)
            if at is None and body.get("price") is None and crossing is not None:
                # « j'entre ici »: on the candle of the crossing, a buy stop at the threshold
                at = crossing["time"]
                bar = next(b for b in bars if b["time"] == at)
                body = body | {"price": rp.entry_at(bar, crossing["threshold"])}
            if at is None or body.get("price") is None:
                raise ReplayRefused("entrée : l'heure et le prix sont obligatoires")
            index = next((i for i, b in enumerate(bars) if b["time"] == at), None)
            if index is None:
                raise ReplayRefused(f"bougie non révélée : {at}")
            bar = bars[index]
            price = round(float(body["price"]), 2)
            if not bar["low"] - CENT <= price <= bar["high"] + CENT:
                raise ReplayRefused(
                    f"prix {price} hors de la bougie ({bar['low']} - {bar['high']})"
                )
            stop = body.get("stop")
            if stop is None:  # low of the day known up to the bar of the entry
                stop = min(b["low"] for b in bars[: index + 1])
            stop = round(float(stop), 2)
            if not stop < price:
                raise ReplayRefused(f"stop {stop} au niveau du prix ou au-dessus")
            values |= {"time": at, "price": price, "stop": stop}
        else:
            reason = body.get("reason")
            if reason is not None and reason not in REASONS:
                raise ReplayRefused(f"raison inconnue : {reason}")
            values["reason"] = reason
        with self.engine.begin() as conn:
            conn.execute(
                decisions_table.insert().values(
                    replay_id=r.id,
                    session=day.isoformat(),
                    kind=body["kind"],
                    revealed=n,
                    created_at=self._now(),
                    **values,
                )
            )
        return self.state(replay_id)

    # --- loading and rendering ----------------------------------------------------------------

    def _window(self, row: dict[str, Any]) -> list[date]:
        return self.calendar.sessions_in_range(
            date.fromisoformat(row["window_start"]), date.fromisoformat(row["window_end"])
        )

    def _load(self, replay_id: str) -> _Replay:
        with self.engine.begin() as conn:
            found = conn.execute(
                sa.select(replays_table).where(replays_table.c.id == replay_id)
            ).first()
            if found is None:
                raise ReplayNotFound(f"rejeu inconnu : {replay_id}")
            row = found._asdict()
            reveals = {
                (k, date.fromisoformat(s), int(n)): at
                for k, s, n, at in conn.execute(
                    sa.select(
                        reveals_table.c.kind,
                        reveals_table.c.session,
                        reveals_table.c.rank,
                        reveals_table.c.revealed_at,
                    ).where(reveals_table.c.replay_id == replay_id)
                )
            }
            marks = [
                m._asdict()
                for m in conn.execute(
                    sa.select(marks_table)
                    .where((marks_table.c.replay_id == replay_id) & marks_table.c.ended.is_(None))
                    .order_by(marks_table.c.id)
                )
            ]
            alerts = [
                a._asdict()
                for a in conn.execute(
                    sa.select(alerts_table)
                    .where(alerts_table.c.replay_id == replay_id)
                    .order_by(alerts_table.c.id)
                )
            ]
            opened = conn.execute(
                sa.select(intraday_table).where(
                    (intraday_table.c.replay_id == replay_id) & intraday_table.c.closed_at.is_(None)
                )
            ).first()
            decision = None
            if opened is not None:
                found_d = conn.execute(
                    sa.select(decisions_table)
                    .where(
                        (decisions_table.c.replay_id == replay_id)
                        & (decisions_table.c.session == opened.session)
                    )
                    .order_by(decisions_table.c.id.desc())
                ).first()
                decision = None if found_d is None else found_d._asdict()
        for m in marks:
            m["payload"] = json.loads(m["payload"])
        sessions = self._window(row)
        row["context_end"] = self.calendar.previous_session(sessions[0]).isoformat()
        revealed = sum(1 for k in reveals if k[0] == "daily")
        return _Replay(
            row,
            sessions,
            revealed,
            reveals,
            marks,
            None if opened is None else opened._asdict(),
            decision,
            alerts,
        )

    def _intraday_revealed(self, r: _Replay) -> int:
        if r.intraday is None:
            return 0
        day = date.fromisoformat(r.intraday["session"])
        return sum(1 for k in r.reveals if k[0] == "intraday" and k[1] == day)

    def _active(self, r: _Replay, kind: str, session: date) -> dict[str, Any] | None:
        found = [m for m in r.marks if m["kind"] == kind and m["session"] == session.isoformat()]
        return found[-1] if found else None

    def _rows(self, r: _Replay) -> pl.DataFrame:
        if r.id not in self._daily:
            self._daily[r.id] = rp.daily_rows(
                self.store(r.row["dataset"]),
                r.row["instrument_id"],
                date.fromisoformat(r.row["context_start"]),
                date.fromisoformat(r.row["window_end"]),
            )
        return self._daily[r.id]

    def _five_bars(self, r: _Replay, day: date) -> list[dict[str, Any]]:
        key = (r.id, day)
        if key not in self._five:
            self._five[key] = rp.five_minute_bars(self.data_root, day, r.row["ticker"])
        return self._five[key]

    def _close(self, r: _Replay, day: date) -> float | None:
        for bar in rp.chart_bars(self._rows(r), r.last_shown):
            if bar["time"] == day.isoformat():
                return float(bar["close"])
        return None

    def _render(self, r: _Replay) -> dict[str, Any]:
        last = r.last_shown
        daily = rp.chart_bars(self._rows(r), last)
        for bar in daily:
            day = date.fromisoformat(bar["time"])
            rank = r.sessions.index(day) + 1 if day in r.sessions else 0
            bar["revealed_at"] = r.reveals.get(("daily", day, rank)) if rank else None
        marks = [
            {
                "id": m["id"],
                "kind": m["kind"],
                "session": m["session"],
                "position": m["position"],
                "created_at": m["created_at"],
                **{k: v for k, v in m["payload"].items() if v is not None},
            }
            for m in r.marks
        ]
        intraday = None
        if r.intraday is not None:
            day = date.fromisoformat(r.intraday["session"])
            n = self._intraday_revealed(r)
            bars: list[dict[str, Any]] = [
                b | {"revealed_at": r.reveals.get(("intraday", day, i))}
                for i, b in enumerate(self._five_bars(r, day)[:n])
            ]
            setup = next((m for m in r.marks if m["id"] == r.intraday["setup_mark_id"]), None)
            level = None
            if setup is not None and "line" in setup["payload"]:
                level = self._alert_level(r, {"mark_id": setup["id"]}, day)
            crossings = [
                {
                    "alert_id": a["id"],
                    "direction": a["direction"],
                    "time": a["time"],
                    "level": a["level"],
                    "threshold": a["threshold"],
                }
                for a in r.crossed(day)
            ]
            prev = daily[-1] if daily else None
            decision = None
            if r.decision is not None:
                d = r.decision
                decision = {
                    k: d[k]
                    for k in ("kind", "time", "price", "stop", "reason", "revealed", "created_at")
                }
            intraday = {
                "session": day.isoformat(),
                "setup_mark_id": r.intraday["setup_mark_id"],
                "slots": rp.slots(self.calendar, day),
                "bars": bars,
                "decision": decision,
                "line_level": None if level is None else round(level, 6),
                "prev_close": None if prev is None else prev["close"],
                "prev_high": None if prev is None else prev["high"],
                "low_of_day": min((float(b["low"]) for b in bars), default=None),
                "alert_id": r.intraday.get("alert_id"),
                "crossings": crossings,
                "awaiting_decision": r.awaiting_decision,
            }
        watched = (
            date.fromisoformat(r.intraday["session"]) if r.intraday is not None else r.next_session
        )
        alerts: list[dict[str, Any]] = []
        for a in r.armed:
            level = None if watched is None else self._alert_level(r, a, watched)
            alerts.append(
                {
                    "id": a["id"],
                    "mark_id": a["mark_id"],
                    "direction": a["direction"],
                    "armed_at": a["armed_at"],
                    "position": a["position"],
                    "level": None if level is None else round(level, 6),
                    "threshold": None
                    if level is None
                    else rp.alert_threshold(level, a["direction"]),
                }
            )
        nxt = r.next_session
        return {
            "id": r.id,
            "instrument_id": r.row["instrument_id"],
            "ticker": r.row["ticker"],
            "sessions": len(r.sessions),
            "revealed": r.revealed,
            "next_session": None if nxt is None else nxt.isoformat(),
            "done": nxt is None and r.intraday is None,
            "daily": daily,
            "marks": marks,
            "intraday": intraday,
            "alerts": alerts,
            "crossings": [
                {
                    "alert_id": a["id"],
                    "direction": a["direction"],
                    "time": a["time"],
                    "level": a["level"],
                    "threshold": a["threshold"],
                }
                for a in r.crossed(last)
                if r.intraday is None
            ],
            "trial": r.row["retired"] == "trial",
        }

    def _now(self) -> str:
        return _iso(self.clock.now())


def _iso(at: datetime) -> str:
    return at.isoformat()


def _parse_utc(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def _add_missing_columns(engine: Engine, table: sa.Table, names: tuple[str, ...]) -> None:
    """Additive migration: SQLite adds a nullable column in place, the rows already there get
    null; nothing is erased."""
    with engine.begin() as conn:
        present = {c["name"] for c in sa.inspect(conn).get_columns(table.name)}
        for name in names:
            if name not in present:
                kind = table.c[name].type.compile(dialect=engine.dialect)
                conn.execute(sa.text(f"ALTER TABLE {table.name} ADD COLUMN {name} {kind}"))
