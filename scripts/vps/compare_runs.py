"""Compare a replayed run with its original, file by file (DEPLOIEMENT_VPS, DEP-07).

Parquet files are compared by content (all columns, rows sorted, exact values), not by bytes:
their metadata may differ. JSON files are compared by value, without the fields that name the
moment or the machine. The pass folders named by the original manifest (funnel, signals,
portfolio, random entry) are compared too.

    cd backend && uv run python -I ../scripts/vps/compare_runs.py \
        <DATA_ROOT original> <DATA_ROOT replay> <run id original> <run id replay>
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl
from polars.testing import assert_frame_equal

VOLATILE = {"created_at", "finished_at", "generated_at", "elapsed", "seconds", "path", "folder"}
NESTED = (pl.List, pl.Struct, pl.Array, pl.Object)


def frame(path: Path) -> pl.DataFrame:
    df = pl.read_parquet(path)
    keys = [c for c, t in df.schema.items() if not isinstance(t, NESTED)]
    return df.sort(keys, nulls_last=True) if keys and df.height else df


def clean(x: object) -> object:
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items() if k not in VOLATILE}
    if isinstance(x, list):
        return [clean(v) for v in x]
    return x


def diff_json(a: object, b: object, where: str, out: list[str]) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f"{where}.{k}: present on one side only")
            else:
                diff_json(a[k], b[k], f"{where}.{k}", out)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (u, v) in enumerate(zip(a, b, strict=True)):
            diff_json(u, v, f"{where}[{i}]", out)
    elif a != b:
        out.append(f"{where}: {str(a)[:80]} != {str(b)[:80]}")


def compare_file(a: Path, b: Path) -> str:
    """A short note when equal; raises AssertionError otherwise."""
    if a.suffix == ".parquet":
        fa = frame(a)
        assert_frame_equal(fa, frame(b), check_exact=True)
        return f"{fa.height} rows"
    if a.suffix == ".json":
        errors: list[str] = []
        left, right = json.loads(a.read_text("utf-8")), json.loads(b.read_text("utf-8"))
        diff_json(clean(left), clean(right), "", errors)
        if errors:
            more = f" (+{len(errors) - 8})" if len(errors) > 8 else ""
            raise AssertionError("; ".join(errors[:8]) + more)
        return "json"
    if a.read_bytes() != b.read_bytes():
        raise AssertionError("bytes differ")
    return "bytes"


def compare_tree(ref: Path, new: Path, label: str, report: list[str]) -> tuple[int, int]:
    same = bad = 0
    files = {p.relative_to(ref) for p in ref.rglob("*") if p.is_file()}
    replayed = {p.relative_to(new) for p in new.rglob("*") if p.is_file()}
    for rel in sorted(replayed - files):
        report.append(f"  + {label}/{rel}: only in the replay")
    for rel in sorted(files):
        if not (new / rel).is_file():
            report.append(f"  - {label}/{rel}: missing in the replay")
            bad += 1
            continue
        try:
            note = compare_file(ref / rel, new / rel)
        except AssertionError as exc:
            bad += 1
            report.append(f"  ≠ {label}/{rel}: {str(exc).strip()[:400]}")
        else:
            same += 1
            report.append(f"  = {label}/{rel} ({note})")
    return same, bad


def main() -> int:
    ref_root, new_root, ref_id, new_id = Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:5]
    manifest = json.loads((ref_root / "runs" / ref_id / "manifest.json").read_text("utf-8"))
    pairs = [(ref_root / "runs" / ref_id, new_root / "runs" / new_id, f"runs/{ref_id}")]
    for key in ("funnel", "signals", "portfolio", "random_entry"):
        rel = manifest["outputs"].get(key)
        if rel:
            pairs.append((ref_root / rel, new_root / rel, rel))
    report: list[str] = []
    same = bad = 0
    for a, b, label in pairs:
        s, d = compare_tree(a, b, label, report)
        same, bad = same + s, bad + d
    print("\n".join(report))
    print(f"\nSAME {same}  DIFFERENT/MISSING {bad}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
