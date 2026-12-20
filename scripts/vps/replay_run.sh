#!/usr/bin/env bash
# Technical replay of a registered run on this machine (DEPLOIEMENT_VPS, DEP-07), out of the
# trial counter and away from the validation lock: the run is recomputed at its own commit, in a
# DATA_ROOT apart, and the main registry and run folders are never written.
#
#   scripts/vps/replay_run.sh <run id> <replay root> <worktree>
#   e.g. scripts/vps/replay_run.sh 2 ~/replay_d78 ~/replay_1caafe3
#
# 1. Reads the run's manifest (commit, strategy, period, capital, seed) under DATA_ROOT.
# 2. Checks out the commit in a git worktree and installs its locked dependencies there.
# 3. Builds the replay root: base/ and events/ linked from DATA_ROOT (every input of the run:
#    minute, daily, reference, market, quality corrections, fundamentals, earnings, macro);
#    features/, runs/, logs/ empty; db/ a copy of the registry cut to the runs created before
#    the replayed one, so the replay gets the same id and the same trial count.
# 4. Runs `noam backtest` with the manifest's parameters, then `noam verdict` if the original
#    has one, both timed (/usr/bin/time -v), with RAM and swap sampled every 5 s.
# Then compare with scripts/vps/compare_runs.py.
set -euo pipefail

die() {
	echo "error: $*" >&2
	exit 1
}

[[ $# -eq 3 ]] || die "usage: $0 <run id> <replay root> <worktree>"
RUN=$1
REPLAY=$(realpath -m "$2")
TREE=$(realpath -m "$3")
REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
DATA=${DATA_ROOT:-/srv/noam_data}
MANIFEST=$DATA/runs/$RUN/manifest.json
[[ -f $MANIFEST ]] || die "no manifest at $MANIFEST"
[[ ! -e $REPLAY || -z $(ls -A "$REPLAY") ]] || die "$REPLAY exists and is not empty"

field() { python3 -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2]))" "$MANIFEST" "$1"; }
COMMIT=$(field 'd["git_commit"]')
STRATEGY=$(field 'd["strategy"]["id"]')
FROM=$(field 'd["period"]["from"]')
TO=$(field 'd["period"]["to"]')
CAPITAL=$(field 'd["parameters"]["capital"]')
COSTS=$(field 'd["parameters"]["cost_multiplier"]')
ENGINE=$(field 'd["parameters"]["engine_mode"]')
SEED=$(field 'd["parameters"]["seed"]')
[[ $COMMIT != *-dirty ]] || die "run $RUN was made on a dirty tree ($COMMIT): no exact commit to replay"
echo "run $RUN: $STRATEGY $FROM → $TO, $CAPITAL USD, costs ×$COSTS, $ENGINE, seed $SEED, commit $COMMIT"

if [[ ! -d $TREE ]]; then
	git -C "$REPO" worktree add --detach "$TREE" "$COMMIT"
fi
[[ $(git -C "$TREE" rev-parse HEAD) == "$COMMIT" ]] || die "$TREE is not at $COMMIT"
[[ -z $(git -C "$TREE" status --porcelain) ]] || die "$TREE has local changes"
(cd "$TREE/backend" && uv sync --frozen)

mkdir -p "$REPLAY"/{db,runs,features,logs}
chmod 750 "$REPLAY"
ln -sfn "$DATA/base" "$REPLAY/base"
ln -sfn "$DATA/events" "$REPLAY/events"
ln -sfn "$DATA/tmp" "$REPLAY/tmp" # lock of the heavy commands, shared with the main tree
python3 - "$DATA/db/noam.sqlite" "$REPLAY/db/noam.sqlite" "$RUN" <<'EOF'
import sqlite3, sys
source, target, run = sys.argv[1:4]
src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
dst = sqlite3.connect(target)
src.backup(dst)
src.close()
cut = dst.execute("select created_at from runs where id = ?", (int(run),)).fetchone()[0]
dst.execute("delete from runs where created_at >= ?", (cut,))
dst.execute("delete from jobs")
dst.commit()
print("registry of the replay:", dst.execute("select id, status, counts_as_trial from runs").fetchall())
EOF
touch "$REPLAY/.started_marker"

LOGS=$REPLAY/logs/replay
mkdir -p "$LOGS"
export DATA_ROOT=$REPLAY TZ=UTC LOG_LEVEL=INFO
unset POLARS_MAX_THREADS NOAM_WORKERS DB_URL
(while true; do
	echo "$(date -u +%T) $(free -m | awk '/Mem:/{print "used="$3} /Swap:/{print "swap="$3}' | tr '\n' ' ')"
	sleep 5
done) >"$LOGS/memory.log" &
MONITOR=$!
trap 'kill $MONITOR' EXIT
NOAM=$TREE/backend/.venv/bin/noam
/usr/bin/time -v "$NOAM" backtest --strategy "$STRATEGY" --from "$FROM" --to "$TO" \
	--capital "$CAPITAL" --costs "$COSTS" --engine "$ENGINE" --seed "$SEED" \
	>"$LOGS/backtest.log" 2>"$LOGS/backtest.time"
if [[ -f $DATA/runs/$RUN/verdict.json ]]; then
	/usr/bin/time -v "$NOAM" verdict "$RUN" >"$LOGS/verdict.log" 2>"$LOGS/verdict.time"
fi
echo "written under $DATA since the start: $(find "$DATA" -newer "$REPLAY/.started_marker" | wc -l) (expected 0)"
echo "done: logs in $LOGS"
