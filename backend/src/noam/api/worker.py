"""Job worker (`noam worker`, started by `noam serve`; ADR 0019).

The worker claims the queued jobs one at a time and runs the engine through a `Runner`,
under the lock of the heavy commands (`noam.core.heavy_lock`): a job waits while another heavy
command of the machine runs, a second worker included.
`backtest_runner` (P1-13, the default) runs the whole backtest (`noam.research.backtest`):
its runs end `succeeded` with their metrics and count as a trial on the test period (D62).
`passes_ab_runner` (P1-14) stops after passes A and B: its runs end `partial`, without any
gain metric, never a trial.
"""

from __future__ import annotations

import os
import re
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import polars as pl

from noam.api.jobs import Job, JobStore
from noam.core.calendar import xnys
from noam.core.clock import Clock
from noam.core.heavy_lock import heavy_lock
from noam.engine.pass_a import run_dir, strategy_store
from noam.engine.pass_b import ACTIONABLE, run_pass_b
from noam.engine.signals import FILLED, EntryError, compile_entry
from noam.research.registry import PreparedRun, Registry, RunRecord, RunRefused
from noam.strategy.blocks.orders import BandError


class Cancelled(Exception):
    """The job was cancelled from the API."""


@dataclass
class Outcome:
    """What a runner produced. `headline` only with numeric results (pass C)."""

    status: Literal["succeeded", "partial"]
    outputs: dict[str, str] = field(default_factory=lambda: {})
    headline: dict[str, Any] | None = None
    note: str | None = None


class Progress:
    """The progress message of a job, written to the jobs table at most every
    `interval` seconds (and at every phase change). Each call checks cancellation."""

    def __init__(
        self,
        store: JobStore,
        job: Job,
        clock: Clock,
        *,
        interval: float = 0.5,
        monotonic: Callable[[], float] = time.monotonic,
        on_save: Callable[[float], None] | None = None,
    ) -> None:
        self.store = store
        self.job = job
        self.clock = clock
        self.state: dict[str, Any] = dict(job.state)
        self.interval = interval
        self.monotonic = monotonic
        self.on_save = on_save
        self._last = 0.0
        self._started = monotonic()

    def _stamp(self) -> str:
        s = int(self.monotonic() - self._started)
        return f"{s // 60:02d}:{s % 60:02d}"

    def check(self) -> None:
        if self.store.cancel_requested(self.job.id):
            raise Cancelled

    def log(self, line: str, *, flush: bool = False) -> None:
        lines: list[str] = self.state.setdefault("log", [])
        lines.append(f"{self._stamp()} {line.strip()}")
        del lines[:-200]  # the message stays small
        self._save(flush)

    def phase(
        self,
        key: str,
        state: Literal["waiting", "running", "done"],
        *,
        progress: float | None = None,
        detail: str | None = None,
    ) -> None:
        for p in self.state["phases"]:
            if p["key"] == key:
                changed = p["state"] != state
                p["state"] = state
                if progress is not None:
                    p["progress"] = progress
                elif state == "done":
                    p["progress"] = 1.0
                if detail is not None:
                    p["detail"] = detail
                self._overall()
                self._save(changed)
                return

    def counters(self, **values: int) -> None:
        self.state.setdefault("counters", {}).update(values)
        self._save(True)

    def _overall(self) -> None:
        # pass A weighs 0.2, pass B 0.65, pass C 0.15 (P1-09 timings, launch screen)
        weights = {"a": 0.2, "b": 0.65, "c": 0.15}
        self.state["progress"] = round(
            sum(weights[p["key"]] * float(p["progress"]) for p in self.state["phases"]), 4
        )

    def _save(self, force: bool) -> None:
        self.check()
        now = self.monotonic()
        if force or now - self._last >= self.interval:
            self.store.save_state(self.job.id, self.state)
            if self.on_save is not None:
                self.on_save(float(self.state.get("progress", 0.0)))
            self._last = now


class Runner(Protocol):
    def __call__(self, prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome: ...


_SESSIONS = re.compile(r"séances : (\d+) / (\d+)")
# steps of the feature store build (features/store.py) and their share of pass A
_STORE_STEPS = (
    (re.compile(r"répartition (\d{4})"), 0.0, 0.35, "répartition"),
    (re.compile(r"percentiles (\d{4})"), 0.35, 0.25, "percentiles"),
)
_RULES = re.compile(r"règles : (\d+) / (\d+) paquets")


def store_progress(text: str, years: list[int]) -> tuple[float, str] | None:
    """Share of pass A done by a line of the feature store build, with its label."""
    for pattern, start, weight, label in _STORE_STEPS:
        m = pattern.search(text)
        if m and years:
            year = int(m.group(1))
            i = years.index(year) + 1 if year in years else len(years)
            return start + weight * i / len(years), f"magasin de features : {label} {year}"
    m = _RULES.search(text)
    if m:
        i, n = int(m.group(1)), int(m.group(2))
        return 0.6 + 0.35 * i / max(n, 1), f"magasin de features : règles {i} / {n}"
    return None


def passes_ab_runner(data_root: Path) -> Runner:
    """Passes A and B of the engine on the run's period, without ghosts."""

    def run(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        try:
            entry = compile_entry(prepared.strategy, prepared.plan)
        except (EntryError, BandError) as exc:
            raise RunRefused(str(exc)) from exc
        calendar = xnys()
        progress.phase("a", "running", progress=0.0, detail="magasin de features")
        store = strategy_store(data_root, prepared.plan)
        years = sorted(store.inputs.daily)

        def log(line: str) -> None:
            text = line.strip()
            step = store_progress(text, years)
            if step is not None:
                progress.phase("a", "running", progress=step[0], detail=step[1])
            if text.startswith("Passe A :"):
                progress.phase("a", "done", detail="entonnoir calculé")
                progress.phase("b", "running", progress=0.0, detail="barres minute des candidats")
            m = _SESSIONS.search(text)
            if m:
                i, n = int(m.group(1)), int(m.group(2))
                progress.phase("b", "running", progress=i / max(n, 1), detail=f"séance {i} / {n}")
            progress.log(text)

        store.build(calendar, log=log)
        done = run_pass_b(
            data_root,
            prepared.loaded,
            prepared.plan,
            entry,
            calendar,
            record.start,
            record.end,
            prepared.use,
            ghosts=False,
            log=log,
        )
        progress.phase("b", "done", detail="signaux d'entrée calculés")
        sig = done.signals
        if sig.height and "kind" in sig.columns:
            act = sig.filter(pl.col("kind") == ACTIONABLE)
            progress.counters(
                signals=act.height,
                accepted=act.filter(pl.col("accepted")).height,
                filled=act.filter(pl.col("outcome") == FILLED).height,
            )
        else:
            progress.counters(signals=0, accepted=0, filled=0)
        progress.phase("c", "waiting", detail="passe C absente (P1-11) : aucune métrique de gain")
        funnel = run_dir(data_root, prepared.loaded, record.start, record.end)
        return Outcome(
            status="partial",
            outputs={
                "funnel": _relative(funnel, data_root),
                "signals": _relative(done.out, data_root),
            },
            note="passe C absente",
        )

    return run


def backtest_runner(data_root: Path) -> Runner:
    """The complete backtest of the run (passes A, B and C, or the reference mode), its
    metrics and report written to the run folder (P1-13)."""

    def run(prepared: PreparedRun, record: RunRecord, progress: Progress) -> Outcome:
        from noam.research.backtest import run_backtest

        progress.phase("a", "running", progress=0.0, detail="magasin de features")
        store = strategy_store(data_root, prepared.plan)
        years = sorted(store.inputs.daily)
        stage = {"name": "a"}

        def log(line: str) -> None:
            text = line.strip()
            step = store_progress(text, years)
            if step is not None:
                progress.phase("a", "running", progress=step[0], detail=step[1])
            if text.startswith("Passe A :"):
                progress.phase("a", "done", detail="entonnoir calculé")
                progress.phase("b", "running", progress=0.0, detail="barres minute des candidats")
                stage["name"] = "b"
            if text.startswith("Passe B réutilisée"):
                progress.phase("a", "done", detail="entonnoir calculé")
                progress.phase("b", "done", detail="chemins réutilisés")
                stage["name"] = "c"
            m = _SESSIONS.search(text)
            if m and stage["name"] == "b":
                i, n = int(m.group(1)), int(m.group(2))
                progress.phase("b", "running", progress=i / max(n, 1), detail=f"séance {i} / {n}")
            if text.startswith("Passe C ("):
                progress.phase("b", "done", detail="chemins calculés")
                progress.phase("c", "done", detail="portefeuille calculé")
            progress.log(text)

        done = run_backtest(data_root, prepared, record, log=log)
        progress.phase("a", "done")
        progress.phase("b", "done")
        progress.phase("c", "done", detail="métriques écrites")
        progress.counters(trades=done.trades, decisions=done.decisions, refused=done.refused)
        return Outcome(status="succeeded", outputs=done.outputs, headline=done.headline)

    return run


def _relative(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


class Worker:
    def __init__(
        self,
        registry: Registry,
        jobs: JobStore,
        runner: Runner,
        clock: Clock,
        *,
        pid: int | None = None,
        progress_interval: float = 0.5,
        lock_poll: float = 1.0,
    ) -> None:
        self.registry = registry
        self.jobs = jobs
        self.runner = runner
        self.clock = clock
        self.pid = pid if pid is not None else os.getpid()
        self.progress_interval = progress_interval
        self.lock_poll = lock_poll

    def recover(self) -> int:
        """Jobs left `running` by a worker that stopped: failed, with their run."""
        n = 0
        for job in self.jobs.running():
            message = "worker interrompu pendant le calcul"
            self.jobs.finish(job.id, "failed", error=message)
            record = self.registry.get(job.run_id)
            if record is not None and not record.finished:
                self.registry.finish(job.run_id, "failed", error=message)
            n += 1
        return n

    def run_once(self) -> Job | None:
        """Run the oldest queued job; None when the queue is empty."""
        job = self.jobs.claim_next(self.pid)
        if job is None:
            return None
        progress = Progress(
            self.jobs,
            job,
            self.clock,
            interval=self.progress_interval,
            on_save=lambda f: self.registry.update(job.run_id, progress=f),
        )
        record = self.registry.get(job.run_id)
        if record is None:
            self.jobs.finish(job.id, "failed", error=f"run {job.run_id} introuvable")
            return self.jobs.get(job.id)
        self.registry.update(record.id, status="running", progress=0.0)
        try:
            progress.log(f"run #{record.id} : calcul démarré", flush=True)
            prepared = self.registry.reload(record)
            # one heavy command at a time on the machine, CLI included (DEP-07)
            with heavy_lock(
                self.registry.data_root,
                f"worker de l'API, run #{record.id}",
                on_wait=lambda message: progress.log(message, flush=True),
                check=progress.check,
                poll=self.lock_poll,
                clock=self.clock,
            ):
                outcome = self.runner(prepared, record, progress)
        except Cancelled:
            progress.state["log"].append("run annulé")
            self.jobs.finish(job.id, "cancelled", state=progress.state)
            self.registry.finish(record.id, "cancelled")
        except RunRefused as exc:
            self._fail(job, record, progress, str(exc))
        except Exception as exc:  # the job fails, the worker goes on
            detail = "".join(traceback.format_exception_only(exc)).strip()
            self._fail(job, record, progress, detail)
        else:
            line = f"run #{record.id} terminé" + (f" ({outcome.note})" if outcome.note else "")
            progress.state["log"].append(line)
            progress.state["progress"] = (
                1.0 if outcome.status == "succeeded" else progress.state["progress"]
            )
            self.jobs.finish(job.id, outcome.status, state=progress.state)
            self.registry.finish(
                record.id, outcome.status, headline=outcome.headline, outputs=outcome.outputs
            )
        return self.jobs.get(job.id)

    def _fail(self, job: Job, record: RunRecord, progress: Progress, message: str) -> None:
        progress.state["log"].append(f"échec : {message}")
        self.jobs.finish(job.id, "failed", state=progress.state, error=message)
        self.registry.finish(record.id, "failed", error=message)

    def run_forever(
        self, poll: float = 1.0, should_stop: Callable[[], bool] = lambda: False
    ) -> None:
        self.recover()
        while not should_stop():
            if self.run_once() is None:
                time.sleep(poll)
