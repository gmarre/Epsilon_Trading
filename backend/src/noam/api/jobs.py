"""Jobs in SQLite: the queue between the API and the worker process (ADR 0019).

A job computes one run. The API inserts it (`queued`); the worker claims it, writes its
progress (the message sent on `WS /ws/jobs/{id}`) and closes it. Cancelling sets a flag
the worker reads between two steps of the engine.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from noam.core.clock import Clock

JobStatus = Literal["queued", "running", "succeeded", "partial", "failed", "cancelled"]
JOB_FINISHED: frozenset[str] = frozenset({"succeeded", "partial", "failed", "cancelled"})

jobs_metadata = sa.MetaData()

jobs_table = sa.Table(
    "jobs",
    jobs_metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("run_id", sa.Integer, nullable=False, index=True),
    sa.Column("status", sa.String(16), nullable=False, index=True),
    sa.Column("created_at", sa.String(32), nullable=False),
    sa.Column("started_at", sa.String(32)),
    sa.Column("finished_at", sa.String(32)),
    sa.Column("cancel_requested", sa.Boolean, nullable=False, default=False),
    sa.Column("worker_pid", sa.Integer),
    sa.Column("state", sa.Text, nullable=False),  # JSON: the progress message
    sa.Column("error", sa.Text),
)


PHASES: tuple[tuple[str, str], ...] = (
    ("a", "Passe A · entonnoir daily"),
    ("b", "Passe B · chemins intraday"),
    ("c", "Passe C · portefeuille"),
)


def initial_state(run_id: int, first_line: str) -> dict[str, Any]:
    """Progress message of a job that has not started."""
    return {
        "progress": 0.0,
        "remaining_s": None,
        "phases": [
            {"key": k, "label": label, "state": "waiting", "progress": 0.0, "detail": ""}
            for k, label in PHASES
        ],
        "counters": {},
        "equity": [],
        "log": [first_line],
    }


@dataclass(frozen=True)
class Job:
    id: int
    run_id: int
    status: JobStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    cancel_requested: bool
    state: dict[str, Any]
    error: str | None

    @property
    def finished(self) -> bool:
        return self.status in JOB_FINISHED

    def message(self) -> dict[str, Any]:
        """The message of `WS /ws/jobs/{id}` (JobProgress in the OpenAPI schema)."""
        return {
            "job_id": str(self.id),
            "run_id": str(self.run_id),
            "status": self.status,
            "progress": float(self.state.get("progress", 0.0)),
            "remaining_s": self.state.get("remaining_s"),
            "phases": self.state.get("phases", []),
            "counters": self.state.get("counters", {}),
            "equity": self.state.get("equity", []),
            "log": self.state.get("log", []),
            "error": self.error,
        }


def _job(row: sa.Row[Any]) -> Job:
    m = row._mapping  # pyright: ignore[reportPrivateUsage]

    def instant(v: str | None) -> datetime | None:
        return datetime.fromisoformat(v) if v else None

    return Job(
        id=m["id"],
        run_id=m["run_id"],
        status=m["status"],
        created_at=datetime.fromisoformat(m["created_at"]),
        started_at=instant(m["started_at"]),
        finished_at=instant(m["finished_at"]),
        cancel_requested=bool(m["cancel_requested"]),
        state=json.loads(m["state"]),
        error=m["error"],
    )


class JobStore:
    def __init__(self, engine: Engine, clock: Clock) -> None:
        self.engine = engine
        self.clock = clock
        jobs_metadata.create_all(engine)

    def create(self, run_id: int, state: dict[str, Any]) -> Job:
        with self.engine.begin() as conn:
            result = conn.execute(
                jobs_table.insert().values(
                    run_id=run_id,
                    status="queued",
                    created_at=self.clock.now().isoformat(),
                    cancel_requested=False,
                    state=json.dumps(state, ensure_ascii=False),
                )
            )
            job_id = int(result.inserted_primary_key[0])  # pyright: ignore[reportOptionalSubscript]
        job = self.get(job_id)
        assert job is not None
        return job

    def get(self, job_id: int) -> Job | None:
        with self.engine.begin() as conn:
            row = conn.execute(sa.select(jobs_table).where(jobs_table.c.id == job_id)).first()
        return _job(row) if row is not None else None

    def for_run(self, run_id: int) -> Job | None:
        """The last job of a run."""
        with self.engine.begin() as conn:
            row = conn.execute(
                sa.select(jobs_table)
                .where(jobs_table.c.run_id == run_id)
                .order_by(jobs_table.c.id.desc())
            ).first()
        return _job(row) if row is not None else None

    def claim_next(self, pid: int) -> Job | None:
        """The oldest queued job, now running for this worker; None if there is none."""
        with self.engine.begin() as conn:
            row = conn.execute(
                sa.select(jobs_table.c.id)
                .where(jobs_table.c.status == "queued")
                .order_by(jobs_table.c.id)
            ).first()
            if row is None:
                return None
            job_id = int(row[0])
            claimed = conn.execute(
                jobs_table.update()
                .where(jobs_table.c.id == job_id, jobs_table.c.status == "queued")
                .values(
                    status="running",
                    started_at=self.clock.now().isoformat(),
                    worker_pid=pid,
                )
            ).rowcount
        return self.get(job_id) if claimed else None

    def save_state(self, job_id: int, state: dict[str, Any]) -> None:
        with self.engine.begin() as conn:
            conn.execute(
                jobs_table.update()
                .where(jobs_table.c.id == job_id)
                .values(state=json.dumps(state, ensure_ascii=False))
            )

    def cancel_requested(self, job_id: int) -> bool:
        with self.engine.begin() as conn:
            value = conn.execute(
                sa.select(jobs_table.c.cancel_requested).where(jobs_table.c.id == job_id)
            ).scalar_one_or_none()
        return bool(value)

    def request_cancel(self, job_id: int) -> Job | None:
        """Flag a running job; a queued job is cancelled at once. None if unknown."""
        with self.engine.begin() as conn:
            conn.execute(
                jobs_table.update()
                .where(jobs_table.c.id == job_id, jobs_table.c.status == "running")
                .values(cancel_requested=True)
            )
            conn.execute(
                jobs_table.update()
                .where(jobs_table.c.id == job_id, jobs_table.c.status == "queued")
                .values(
                    status="cancelled",
                    cancel_requested=True,
                    finished_at=self.clock.now().isoformat(),
                )
            )
        return self.get(job_id)

    def finish(
        self,
        job_id: int,
        status: JobStatus,
        *,
        state: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        values: dict[str, Any] = {
            "status": status,
            "finished_at": self.clock.now().isoformat(),
            "error": error,
        }
        if state is not None:
            values["state"] = json.dumps(state, ensure_ascii=False)
        with self.engine.begin() as conn:
            conn.execute(jobs_table.update().where(jobs_table.c.id == job_id).values(**values))

    def running(self) -> list[Job]:
        with self.engine.begin() as conn:
            rows = conn.execute(sa.select(jobs_table).where(jobs_table.c.status == "running")).all()
        return [_job(r) for r in rows]
