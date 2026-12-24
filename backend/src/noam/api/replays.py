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
    "consolidation_start", "setup_ready", "missed", "anticipation", "support", "note"
]
LAST_SESSION_KINDS = ("setup_ready", "missed", "anticipation", "support", "note")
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
)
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
    sa.Column("setup_mark_id", sa.Integer, nullable=False),
    sa.Column("opened_at", sa.String(32), nullable=False),
    sa.Column("closed_at", sa.String(32), nullable=True),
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

    # --- reading -----------------------------------------------------------------------------

    def list(self) -> list[dict[str, Any]]:
        with self.engine.begin() as conn:
            rows = [r._asdict() for r in conn.execute(sa.select(replays_table))]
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
        r = self._load(replay_id)
        open_bars = self._intraday_revealed(r)
        if (revealed is not None and revealed != r.revealed) or (
            intraday_revealed is not None and intraday_revealed != open_bars
        ):
            raise ReplayConflict("l'état a changé : rechargez le rejeu")
        with self.engine.begin() as conn:
            self._step(conn, r, open_bars, self._now())
        return self.state(replay_id)

    def _step(self, conn: sa.Connection, r: _Replay, open_bars: int, now: str) -> None:
        """Writes one step (ADR 0107, § 5)."""
        if r.intraday is not None:
            day = date.fromisoformat(r.intraday["session"])
            if r.decision is None:
                bars = self._five_bars(r, day)
                if open_bars >= min(len(bars), rp.slots(self.calendar, day)):
                    raise ReplayConflict("fin de la séance en 5 minutes : décidez d'abord")
                conn.execute(
                    reveals_table.insert().values(
                        replay_id=r.id,
                        kind="intraday",
                        session=day.isoformat(),
                        rank=open_bars,
                        revealed_at=now,
                    )
                )
            else:  # decided: closed, nothing more in 5 minutes, its daily bar revealed
                conn.execute(
                    intraday_table.update()
                    .where(
                        (intraday_table.c.replay_id == r.id)
                        & (intraday_table.c.session == day.isoformat())
                    )
                    .values(closed_at=now)
                )
                self._reveal_daily(conn, r, now)
            return
        nxt = r.next_session
        if nxt is None:
            raise ReplayConflict("fin de la fenêtre")
        setup = self._active(r, "setup_ready", r.last_shown)
        if setup is not None and not self._intraday_done(conn, r, nxt):
            conn.execute(
                intraday_table.insert().values(
                    replay_id=r.id,
                    session=nxt.isoformat(),
                    setup_mark_id=setup["id"],
                    opened_at=now,
                    closed_at=None,
                )
            )
        else:
            self._reveal_daily(conn, r, now)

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
        if kind in ("setup_ready", "support"):
            if line is None:
                raise ReplayRefused(f"{kind} : le trait manque")
            line_kind = line.get("kind") or "resistance"
            if (kind == "setup_ready") != (line_kind == "resistance"):
                raise ReplayRefused(f"{kind} : trait de type {line_kind} refusé")
            role = line.get("role")
            if kind == "support" and role not in SUPPORT_ROLES:
                raise ReplayRefused(f"support : rôle {role!r} inconnu ({', '.join(SUPPORT_ROLES)})")
            if kind == "setup_ready" and role is not None:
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
        with self.engine.begin() as conn:
            replaced = [
                m["id"]
                for m in r.marks
                if m["session"] == session.isoformat()
                and m["kind"] == kind
                and kind in ("setup_ready", "anticipation", "support")
                and (kind != "support" or m["payload"]["line"]["role"] == payload["line"]["role"])
            ]
            if replaced:
                conn.execute(
                    marks_table.update()
                    .where(marks_table.c.id.in_(replaced))
                    .values(ended_at=now, ended="replaced")
                )
            conn.execute(
                marks_table.insert().values(
                    replay_id=r.id,
                    kind=kind,
                    session=session.isoformat(),
                    position=r.revealed,
                    payload=json.dumps(payload, ensure_ascii=False),
                    created_at=now,
                )
            )
        return self.state(replay_id)

    def delete_mark(self, replay_id: str, mark_id: int) -> dict[str, Any]:
        r = self._load(replay_id)
        if not any(m["id"] == mark_id for m in r.marks):
            raise ReplayNotFound(f"pas de marque {mark_id} dans {replay_id}")
        with self.engine.begin() as conn:
            used = conn.execute(
                sa.select(intraday_table.c.session).where(
                    (intraday_table.c.replay_id == r.id)
                    & (intraday_table.c.setup_mark_id == mark_id)
                )
            ).first()
            if used is not None:
                raise ReplayConflict(f"la séance en 5 minutes du {used[0]} dépend de cette marque")
            conn.execute(
                marks_table.update()
                .where(marks_table.c.id == mark_id)
                .values(ended_at=self._now(), ended="deleted")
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
            if setup is not None:
                line = setup["payload"]["line"]
                level = rp.line_level(
                    self.calendar,
                    (date.fromisoformat(line["start"]["date"]), line["start"]["price"]),
                    (date.fromisoformat(line["end"]["date"]), line["end"]["price"]),
                    day,
                )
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
            }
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
        }

    def _now(self) -> str:
        return _iso(self.clock.now())


def _iso(at: datetime) -> str:
    return at.isoformat()
