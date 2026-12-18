"""`noam serve`, `noam worker` and `noam openapi` (P1-14)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import typer
from pydantic import ValidationError

from noam.api.app import ApiConfig, create_app
from noam.api.jobs import JobStore
from noam.api.worker import Worker, backtest_runner
from noam.cli_support import fail
from noam.core.clock import SystemClock
from noam.research.registry import Registry, default_db_url, open_engine
from noam.settings import REPO_ROOT, get_settings

HOST = "127.0.0.1"  # never exposed beyond the machine (ARCHITECTURE §7): on the VPS, Caddy
# forwards /api/... to it over Tailscale only (DEPLOIEMENT_VPS, DEP-08)
OPENAPI_FILE = REPO_ROOT / "app" / "openapi.json"


def api_config() -> ApiConfig:
    try:
        settings = get_settings()
    except ValidationError as exc:
        fail(f"réglages invalides : {exc}")
    root = settings.data_root
    if not root.is_dir():
        fail(f"DATA_ROOT introuvable : {root}. Le disque de données est-il branché ?")
    return ApiConfig(
        data_root=root,
        db_url=settings.db_url or default_db_url(root),
        cors_origins=settings.cors_origins,
    )


def serve(port: int, with_worker: bool, host: str = HOST) -> None:
    import uvicorn

    config = api_config()
    worker: subprocess.Popen[bytes] | None = None
    if with_worker:
        worker = subprocess.Popen(
            [sys.executable, "-c", "from noam.cli import main; main()", "worker"],
            env=os.environ.copy(),
        )
        typer.echo(f"worker démarré (pid {worker.pid})")
    typer.echo(f"API sur http://{host}:{port} (documentation : /docs)")
    try:
        uvicorn.run(create_app(config), host=host, port=port, log_level="info")
    finally:
        if worker is not None:
            worker.terminate()
            worker.wait(timeout=10)


def run_worker(poll: float) -> None:
    config = api_config()
    clock = SystemClock()
    engine = open_engine(config.db_url)
    worker = Worker(
        Registry(engine, config.data_root, clock),
        JobStore(engine, clock),
        backtest_runner(config.data_root),
        clock,
    )
    recovered = worker.recover()
    if recovered:
        typer.echo(f"{recovered} job(s) interrompu(s) marqué(s) en échec")
    typer.echo(f"worker prêt (pid {worker.pid}), base {config.db_url}")
    try:
        worker.run_forever(poll)
    except KeyboardInterrupt:
        typer.echo("worker arrêté")


def export_openapi(output: Path) -> None:
    """The OpenAPI document, without touching DATA_ROOT (in-memory database)."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="noam_openapi_") as tmp:
        app = create_app(ApiConfig(data_root=Path(tmp), db_url="sqlite://"))
        document = app.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    typer.echo(f"OpenAPI écrit : {output}")
