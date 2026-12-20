"""Rebuild the feature stores named by lab datasets, checking their keys first (DEP-06 step 3).

A store is built only when the dataset's saved strategy gives back the key of its manifest:
otherwise the code has changed what the store holds, and the dataset must be rebuilt instead.

    cd backend && uv run python -I ../scripts/vps/rebuild_lab_stores.py candidates_v1 candidates_v2
"""

from __future__ import annotations

import json
import sys
import time

from noam.core.calendar import xnys
from noam.engine.funnel import compile_plan
from noam.engine.pass_a import strategy_store
from noam.settings import get_settings
from noam.strategy.validate import load_strategy


def main(names: list[str]) -> int:
    root = get_settings().data_root
    bad = 0
    for name in names:
        manifest = json.loads((root / "dataset" / f"{name}_manifest.json").read_text("utf-8"))
        loaded = load_strategy(root / "dataset" / f"_{name}_strategie")
        if loaded.strategy is None or loaded.content_hash != manifest["strategy"]["content_hash"]:
            print(f"{name}: saved strategy missing or not the one of the manifest", flush=True)
            bad += 1
            continue
        store = strategy_store(root, compile_plan(loaded.strategy))
        expected = manifest["feature_store"]
        print(f"{name}: store {store.key} (manifest {expected})", flush=True)
        if store.key != expected:
            print(f"{name}: key mismatch, not built", flush=True)
            bad += 1
            continue
        began = time.perf_counter()
        store.build(xnys(), log=lambda m: print(f"  {m}", flush=True))
        print(f"{name}: ready in {time.perf_counter() - began:.1f} s", flush=True)
    return bad


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
