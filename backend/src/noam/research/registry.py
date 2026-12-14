"""Run registry (base of P1-13, used by the API in P1-14; ADR 0019).

A run is a row of the `runs` table (SQLite, `DATA_ROOT/db/noam.sqlite` by default) and a
folder `DATA_ROOT/runs/<id>/` holding its manifest and a copy of the strategy file.

Rules enforced here, for the CLI and the API alike:

- The D62 periods go through `noam.research.periods.check_run_period`; an unlock of the
  validation period is written to the journal of P1-08 (`logs/validation_unlocks.jsonl`)
  by the same function as `noam funnel` and `noam signals`.
- The hard rules are checked by `load_strategy` (`config/hard_rules.yaml`).
- The trial counter of a family (D62) counts only the runs that produced numeric results
  (pass C) and touched the test period. A run that stops after passes A and B is
  `partial`: it never counts, shows no gain metric, and is not refused by `max_trials`.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

import sqlalchemy as sa
from sqlalchemy import event
from sqlalchemy.engine import Connection, Engine

from noam.core.clock import Clock
from noam.data.base.quality import data_quality_version
from noam.engine.cli import Prepared, _record_unlock  # pyright: ignore[reportPrivateUsage]
from noam.engine.funnel import FunnelError, FunnelPlan, compile_plan
from noam.engine.pass_a import git_commit
from noam.research.periods import LockedPeriodError, PeriodUse, check_run_period
from noam.strategy.schema import Strategy
from noam.strategy.validate import Loaded, load_strategy

RunStatus = Literal["queued", "running", "succeeded", "partial", "failed", "cancelled"]
EngineMode = Literal["fast", "reference"]
FINISHED: frozenset[str] = frozenset({"succeeded", "partial", "failed", "cancelled"})

MANIFEST = "manifest.json"
# the strategy as run; a folder starting with `_` is exempt from the "meta.id = folder" check
STRATEGY_COPY = Path("_strategy") / "strategy.yaml"

metadata = sa.MetaData()

runs_table = sa.Table(
    "runs",
    metadata,
    sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("strategy_id", sa.String(128), nullable=False),
    sa.Column("strategy_name", sa.String(256), nullable=False),
    sa.Column("strategy_version", sa.String(32), nullable=False),
    sa.Column("content_hash", sa.String(80), nullable=False),
    sa.Column("family_hash", sa.String(80), nullable=False, index=True),
    sa.Column("strategy_path", sa.Text, nullable=False),
    sa.Column("git_commit", sa.String(64)),
    sa.Column("data_version", sa.String(64)),
    sa.Column("created_at", sa.String(32), nullable=False),
    sa.Column("finished_at", sa.String(32)),
    sa.Column("period_start", sa.String(10), nullable=False),
    sa.Column("period_end", sa.String(10), nullable=False),
    sa.Column("touched", sa.String(64), nullable=False),  # comma separated D62 names
    sa.Column("validation_unlocked", sa.Boolean, nullable=False),
    # set when the run finishes: true only with numeric results on the test period
    sa.Column("counts_as_trial", sa.Boolean, nullable=False, default=False),
    sa.Column("family_trial_count", sa.Integer, nullable=False),
    sa.Column("capital", sa.Float, nullable=False),
    sa.Column("cost_multiplier", sa.Float, nullable=False),
    sa.Column("seed", sa.Integer, nullable=False),
    sa.Column("engine_mode", sa.String(16), nullable=False),
    sa.Column("progress", sa.Float),
    sa.Column("error", sa.Text),
    sa.Column("headline", sa.Text),  # JSON, only for runs with numeric results
    sa.Column("folder", sa.Text, nullable=False),
)


RefusalKind = Literal["invalid", "locked", "trials", "changed"]


class RunRefused(ValueError):
    """The run cannot be created: invalid strategy, locked period, trial budget spent."""

    def __init__(self, message: str, kind: RefusalKind = "invalid") -> None:
        super().__init__(message)
        self.kind: RefusalKind = kind


# --- family (D62) -----------------------------------------------------------------------

_NUMBER = re.compile(r"(?<![A-Za-z_\d.])\d+(?:\.\d+)?(?![A-Za-z_\d])")


def family_hash(document: dict[str, Any]) -> str:
    """Hash of the strategy without the values of its parameters (ARCHITECTURE §6).

    `meta` is left out (id, name, version, status), every number, boolean and date becomes
    a token, and so does every number written inside an expression (`ADR20 > 4`): two
    variants that differ only by their thresholds or their periods share a family and its
    trial budget.
    """
    # TODO(RULE?): the family is defined only as "the hash of the strategy without the
    # values of its parameters". Are strings that are not numbers (a scan list, an
    # exchange, a trigger type) structure or parameters? Here they are structure.

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            items: dict[Any, Any] = node  # pyright: ignore[reportUnknownVariableType]
            return {str(k): strip(v) for k, v in sorted(items.items(), key=lambda kv: str(kv[0]))}
        if isinstance(node, list):
            values: list[Any] = node  # pyright: ignore[reportUnknownVariableType]
            return [strip(v) for v in values]
        if isinstance(node, bool):
            return "<bool>"
        if isinstance(node, int | float):
            return "<num>"
        if isinstance(node, date):  # periods: changing them must not open a new budget
            return "<date>"
        if isinstance(node, str):
            return _NUMBER.sub("<num>", node)
        return node

    body = {k: v for k, v in document.items() if k != "meta"}
    text = json.dumps(strip(body), sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- records ------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunRecord:
    id: int
    status: RunStatus
    strategy_id: str
    strategy_name: str
    strategy_version: str
    content_hash: str
    family_hash: str
    strategy_path: str
    git_commit: str | None
    data_version: str | None
    created_at: datetime
    finished_at: datetime | None
    start: date
    end: date
    touched: tuple[str, ...]
    validation_unlocked: bool
    counts_as_trial: bool
    family_trial_count: int
    capital: float
    cost_multiplier: float
    seed: int
    engine_mode: EngineMode
    progress: float | None
    error: str | None
    headline: dict[str, Any] | None
    folder: Path

    @property
    def finished(self) -> bool:
        return self.status in FINISHED


def _record(row: sa.Row[Any]) -> RunRecord:
    m = row._mapping  # pyright: ignore[reportPrivateUsage]
    return RunRecord(
        id=m["id"],
        status=m["status"],
        strategy_id=m["strategy_id"],
        strategy_name=m["strategy_name"],
        strategy_version=m["strategy_version"],
        content_hash=m["content_hash"],
        family_hash=m["family_hash"],
        strategy_path=m["strategy_path"],
        git_commit=m["git_commit"],
        data_version=m["data_version"],
        created_at=datetime.fromisoformat(m["created_at"]),
        finished_at=datetime.fromisoformat(m["finished_at"]) if m["finished_at"] else None,
        start=date.fromisoformat(m["period_start"]),
        end=date.fromisoformat(m["period_end"]),
        touched=tuple(t for t in m["touched"].split(",") if t),
        validation_unlocked=bool(m["validation_unlocked"]),
        counts_as_trial=bool(m["counts_as_trial"]),
        family_trial_count=m["family_trial_count"],
        capital=m["capital"],
        cost_multiplier=m["cost_multiplier"],
        seed=m["seed"],
        engine_mode=m["engine_mode"],
        progress=m["progress"],
        error=m["error"],
        headline=json.loads(m["headline"]) if m["headline"] else None,
        folder=Path(m["folder"]),
    )


@dataclass(frozen=True)
class RunRequest:
    """What a caller asks for; the registry decides what it is allowed to run."""

    strategy_folder: Path
    start: date
    end: date
    capital: float = 10_000.0
    cost_multiplier: float = 1.0
    engine_mode: EngineMode = "fast"
    unlock_validation: bool = False
    seed: int | None = None


@dataclass(frozen=True)
class PreparedRun:
    """A run accepted by the rules, not yet registered."""

    request: RunRequest
    loaded: Loaded
    strategy: Strategy
    plan: FunnelPlan
    use: PeriodUse
    family: str
    would_count_as_trial: bool
    trials_used: int
    warnings: list[str] = field(default_factory=lambda: [])


def default_db_url(data_root: Path) -> str:
    return f"sqlite:///{(data_root / 'db' / 'noam.sqlite').as_posix()}"


def open_engine(url: str) -> Engine:
    """SQLite engine with foreign keys and a busy timeout (API and worker share the file)."""
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    engine = sa.create_engine(url, connect_args={"timeout": 30})

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection: Any, _record: Any) -> None:  # pyright: ignore[reportUnusedFunction]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


class Registry:
    """The `runs` table and the run folders under `runs_root`."""

    def __init__(self, engine: Engine, data_root: Path, clock: Clock) -> None:
        self.engine = engine
        self.data_root = data_root
        self.runs_root = data_root / "runs"
        self.clock = clock
        metadata.create_all(engine)

    @contextmanager
    def _begin(self) -> Iterator[Connection]:
        with self.engine.begin() as conn:
            yield conn

    # --- reading ------------------------------------------------------------------------

    def get(self, run_id: int) -> RunRecord | None:
        with self._begin() as conn:
            row = conn.execute(sa.select(runs_table).where(runs_table.c.id == run_id)).first()
        return _record(row) if row is not None else None

    def list(self) -> list[RunRecord]:
        with self._begin() as conn:
            rows = conn.execute(sa.select(runs_table).order_by(runs_table.c.id.desc())).all()
        return [_record(r) for r in rows]

    def trials_used(self, family: str) -> int:
        """Runs of the family counted as trials (D62)."""
        with self._begin() as conn:
            n = conn.execute(
                sa.select(sa.func.count())
                .select_from(runs_table)
                .where(runs_table.c.family_hash == family, runs_table.c.counts_as_trial)
            ).scalar_one()
        return int(n)

    # --- rules ----------------------------------------------------------------------------

    def prepare(self, request: RunRequest, *, produces_results: bool) -> PreparedRun:
        """Check a request against the strategy, the hard rules, D62 and the trial budget.

        `produces_results` says whether the engine that will run it computes trades and
        metrics (pass C): only then can the run count as a trial and be refused by
        `max_trials`.
        """
        loaded = load_strategy(request.strategy_folder)  # hard rules included
        errors = [i for i in loaded.issues if i.level == "error"]
        if not loaded.ok or loaded.strategy is None:
            detail = "; ".join(str(i) for i in errors[:5]) or "stratégie invalide"
            raise RunRefused(f"stratégie invalide : {detail}")
        strategy = loaded.strategy
        if request.capital <= 0:
            raise RunRefused("le capital initial doit être positif")
        if request.cost_multiplier <= 0:
            raise RunRefused("le multiplicateur de coûts doit être positif")
        try:
            use = check_run_period(
                strategy.research.periods,
                request.start,
                request.end,
                unlock_validation=request.unlock_validation,
            )
        except LockedPeriodError as exc:
            raise RunRefused(str(exc), "locked") from exc
        except ValueError as exc:
            raise RunRefused(str(exc)) from exc
        try:
            plan = compile_plan(strategy)
        except FunnelError as exc:
            raise RunRefused(str(exc)) from exc
        document = _document(loaded)
        family = family_hash(document)
        used = self.trials_used(family)
        would_count = use.counts_as_trial and produces_results
        warnings: list[str] = []
        if would_count and used >= strategy.research.max_trials:
            raise RunRefused(
                f"plafond d'essais atteint pour cette famille : {used} sur "
                f"{strategy.research.max_trials} (D62)",
                "trials",
            )
        if use.counts_as_trial and not produces_results:
            warnings.append(
                "la période de test est touchée, mais ce run s'arrête après les passes A et B "
                "(passe C absente) : il ne compte pas comme essai"
            )
        return PreparedRun(
            request, loaded, strategy, plan, use, family, would_count, used, warnings
        )

    # --- writing --------------------------------------------------------------------------

    def register(self, p: PreparedRun, *, command: str, warn: Callable[[str], None]) -> RunRecord:
        """Insert the run, write its folder and log a validation unlock."""
        now = self.clock.now()
        strategy = p.strategy
        seed = p.request.seed if p.request.seed is not None else int(now.timestamp()) % 2**31
        with self._begin() as conn:
            result = conn.execute(
                runs_table.insert().values(
                    status="queued",
                    strategy_id=strategy.meta.id,
                    strategy_name=strategy.meta.name,
                    strategy_version=strategy.meta.version,
                    content_hash=p.loaded.content_hash,
                    family_hash=p.family,
                    strategy_path=str(p.loaded.path),
                    git_commit=git_commit(),
                    data_version=data_quality_version(),
                    created_at=now.isoformat(),
                    period_start=p.request.start.isoformat(),
                    period_end=p.request.end.isoformat(),
                    touched=",".join(p.use.touched),
                    validation_unlocked=p.use.unlocks_validation,
                    counts_as_trial=False,
                    family_trial_count=p.trials_used,
                    capital=p.request.capital,
                    cost_multiplier=p.request.cost_multiplier,
                    seed=seed,
                    engine_mode=p.request.engine_mode,
                    folder="",
                )
            )
            run_id = int(result.inserted_primary_key[0])  # pyright: ignore[reportOptionalSubscript]
            folder = self.runs_root / str(run_id)
            conn.execute(
                runs_table.update().where(runs_table.c.id == run_id).values(folder=str(folder))
            )
        (folder / STRATEGY_COPY).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p.loaded.path, folder / STRATEGY_COPY)
        manifest = {
            "id": run_id,
            "strategy": {
                "id": strategy.meta.id,
                "version": strategy.meta.version,
                "content_hash": p.loaded.content_hash,
                "family_hash": p.family,
                "path": str(p.loaded.path),
                "copy": STRATEGY_COPY.as_posix(),
            },
            "period": {"from": p.request.start.isoformat(), "to": p.request.end.isoformat()},
            "periods_touched": list(p.use.touched),
            "validation_unlocked": p.use.unlocks_validation,
            "parameters": {
                "capital": p.request.capital,
                "cost_multiplier": p.request.cost_multiplier,
                "engine_mode": p.request.engine_mode,
                "seed": seed,
            },
            "data_quality_version": data_quality_version(),
            "git_commit": git_commit(),
            "created_at": now.isoformat(),
        }
        _write_json(folder / MANIFEST, manifest)
        # the same journal entry as `noam funnel` and `noam signals`
        _record_unlock(
            Prepared(
                p.loaded, p.strategy, p.use, p.plan, p.request.start, p.request.end, self.data_root
            ),
            command,
            self.clock,
            warn,
        )
        record = self.get(run_id)
        assert record is not None
        return record

    def reload(self, record: RunRecord) -> PreparedRun:
        """The run as registered, for the worker: the strategy copy of the run folder,
        checked again (hard rules of today, same content, same D62 periods). The unlock
        was journaled when the run was created and is not journaled again."""
        loaded = load_strategy((record.folder / STRATEGY_COPY).parent)
        if not loaded.ok or loaded.strategy is None:
            errors = "; ".join(str(i) for i in loaded.issues if i.level == "error")
            raise RunRefused(f"stratégie invalide : {errors or 'illisible'}")
        if loaded.content_hash != record.content_hash:
            raise RunRefused("la copie de la stratégie du run a changé", "changed")
        strategy = loaded.strategy
        try:
            use = check_run_period(
                strategy.research.periods,
                record.start,
                record.end,
                unlock_validation=record.validation_unlocked,
            )
        except LockedPeriodError as exc:
            raise RunRefused(str(exc), "locked") from exc
        try:
            plan = compile_plan(strategy)
        except FunnelError as exc:
            raise RunRefused(str(exc)) from exc
        request = RunRequest(
            strategy_folder=loaded.path.parent,
            start=record.start,
            end=record.end,
            capital=record.capital,
            cost_multiplier=record.cost_multiplier,
            engine_mode=record.engine_mode,
            unlock_validation=record.validation_unlocked,
            seed=record.seed,
        )
        trials = self.trials_used(record.family_hash)
        return PreparedRun(request, loaded, strategy, plan, use, record.family_hash, False, trials)

    def update(self, run_id: int, **values: Any) -> None:
        """Status, progress or error of a run (used by the worker)."""
        allowed = {"status", "progress", "error", "finished_at"}
        unknown = set(values) - allowed
        if unknown:
            raise ValueError(f"colonnes non modifiables : {sorted(unknown)}")
        with self._begin() as conn:
            conn.execute(runs_table.update().where(runs_table.c.id == run_id).values(**values))

    def finish(
        self,
        run_id: int,
        status: RunStatus,
        *,
        headline: dict[str, Any] | None = None,
        error: str | None = None,
        outputs: dict[str, str] | None = None,
    ) -> RunRecord:
        """Close a run. Only a `succeeded` run with a headline (numeric results) that
        touched the test period counts as a trial (D62)."""
        record = self.get(run_id)
        if record is None:
            raise KeyError(run_id)
        if status not in FINISHED:
            raise ValueError(f"statut final attendu, pas {status}")
        counts = status == "succeeded" and headline is not None and "test" in record.touched
        with self._begin() as conn:
            trials = conn.execute(
                sa.select(sa.func.count())
                .select_from(runs_table)
                .where(
                    runs_table.c.family_hash == record.family_hash,
                    runs_table.c.counts_as_trial,
                )
            ).scalar_one() + (1 if counts else 0)
            conn.execute(
                runs_table.update()
                .where(runs_table.c.id == run_id)
                .values(
                    status=status,
                    finished_at=self.clock.now().isoformat(),
                    progress=None,
                    error=error,
                    # a run without numeric results shows no gain metric
                    headline=json.dumps(headline)
                    if headline is not None and status == "succeeded"
                    else None,
                    counts_as_trial=counts,
                    family_trial_count=int(trials),
                )
            )
        if outputs:
            manifest_path = record.folder / MANIFEST
            if manifest_path.is_file():
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest["outputs"] = outputs
                manifest["status"] = status
                _write_json(manifest_path, manifest)
        done = self.get(run_id)
        assert done is not None
        return done


def _document(loaded: Loaded) -> dict[str, Any]:
    import yaml

    data: Any = yaml.safe_load(loaded.path.read_text(encoding="utf-8"))
    return {str(k): v for k, v in data.items()} if isinstance(data, dict) else {}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]


def _write_json(path: Path, data: Any) -> None:
    path.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
