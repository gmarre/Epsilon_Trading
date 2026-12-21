"""DEP-08 acceptance from the VPS: a backtest launched through Caddy, followed by WebSocket.

Launches a training run (never a trial, D62) through `<base>/runs`, then prints the job's
messages from `<base>/ws/jobs/<id>` until it ends. Run it only against the staging API until
the switch (DEP-11): the run is written to the registry the API serves.

    cd backend && uv run python -I ../scripts/vps/check_api_job.py http://noam-vps:8080/api
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
import urllib.request

import websockets

BODY = {
    "strategy_id": "noam_breakout_long",
    "capital": 28000.0,
    "cost_multiplier": 1.0,
    "engine": "fast",
    "periods": {
        "warmup_sessions": 252,
        "train": {"from": "2018-01-01", "to": "2022-12-31"},
        "test": {"from": "2023-01-01", "to": "2024-12-31"},
        "validation": {"from": "2025-01-01", "to": "2026-12-31"},
    },
    "touched": ["train"],
    "unlock_validation": False,
}


async def follow(ws_url: str) -> str:
    count, last, began = 0, "", time.monotonic()
    async with websockets.connect(ws_url) as ws:
        async for raw in ws:
            message = json.loads(raw)
            count += 1
            status = str(message.get("status"))
            line = (message.get("log") or [""])[-1]
            if line != last:
                print(f"{time.monotonic() - began:6.0f} s  {status:9} {line[:110]}", flush=True)
                last = line
            if status not in ("queued", "running"):
                print(f"{count} WebSocket messages, final status {status}", flush=True)
                return status
    return "closed"


def main(base: str) -> int:
    request = urllib.request.Request(
        f"{base}/runs",
        data=json.dumps(BODY).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        launched = json.load(response)
    run, job, trial = launched["run_id"], launched["job_id"], launched["counts_as_trial"]
    print(f"run {run}, job {job}, trial: {trial}")
    ws_base = base.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
    status = asyncio.run(follow(f"{ws_base}/ws/jobs/{launched['job_id']}"))
    return 0 if status == "succeeded" else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1].rstrip("/")))
