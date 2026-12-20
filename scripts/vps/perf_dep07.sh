#!/usr/bin/env bash
# DEP-07 measures with the current code, in a DATA_ROOT apart: the main registry, runs/ and
# review/ of /srv/noam_data are never written. Resumable: a step whose timing file ends with
# exit status 0 is skipped when the script is run again.
#
#   scripts/vps/perf_dep07.sh [perf root]        (default ~/perf_vps)
#
# Steps: pass A 2018-2024 (feature store built if missing) at 6, 3 and 1 Polars threads; pass B
# with ghosts 2018-2022 at 6 and 3 threads; full backtest of the training period; its verdict.
# Each step: /usr/bin/time -v (wall time, peak RSS); RAM and swap sampled every 5 s.
set -uo pipefail

REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
DATA=${DATA_SOURCE:-/srv/noam_data}
ROOT=$(realpath -m "${1:-$HOME/perf_vps}")
STRATEGY=noam_breakout_long

mkdir -p "$ROOT"/{db,runs,features,logs}
chmod 750 "$ROOT"
ln -sfn "$DATA/base" "$ROOT/base"
ln -sfn "$DATA/events" "$ROOT/events"
ln -sfn "$DATA/tmp" "$ROOT/tmp" # lock of the heavy commands, shared with the main tree
LOGS=$ROOT/logs/perf
mkdir -p "$LOGS"
touch "$LOGS/.started"

export DATA_ROOT=$ROOT TZ=UTC LOG_LEVEL=INFO
unset NOAM_WORKERS DB_URL POLARS_MAX_THREADS
cd "$REPO/backend" || exit 1
NOAM=$REPO/backend/.venv/bin/noam

(while true; do
	echo "$(date -u +%T) $(free -m | awk '/Mem:/{print "used="$3} /Swap:/{print "swap="$3}' | tr '\n' ' ')"
	sleep 5
done) >>"$LOGS/memory.log" &
MONITOR=$!
trap 'kill $MONITOR' EXIT

# step <name> <threads> <command...>
step() {
	local name=$1 threads=$2
	shift 2
	if [[ -f $LOGS/$name.time ]] && grep -q 'Exit status: 0' "$LOGS/$name.time"; then
		echo "== $name: done before, skipped"
		return 0
	fi
	echo "== $name ($threads threads) $(date -u +%T)"
	POLARS_MAX_THREADS=$threads /usr/bin/time -v "$@" >"$LOGS/$name.log" 2>"$LOGS/$name.time"
	local status=$?
	echo "   exit=$status wall=$(awk '/Elapsed/{print $NF}' "$LOGS/$name.time")" \
		"peak_rss_mb=$(awk '/Maximum resident/{printf "%d", $NF/1024}' "$LOGS/$name.time")"
	return $status
}

A=(funnel --strategy $STRATEGY --from 2018-01-02 --to 2024-12-31)
B=(signals --strategy $STRATEGY --from 2018-01-01 --to 2022-12-31 --ghosts)
step funnel_first 6 "$NOAM" "${A[@]}" || exit 1
for t in 6 3 1; do step "funnel_t$t" "$t" "$NOAM" "${A[@]}" || exit 1; done
for t in 6 3; do step "signals_ghosts_t$t" "$t" "$NOAM" "${B[@]}" || exit 1; done
step backtest 6 "$NOAM" backtest --strategy $STRATEGY --from 2018-01-01 --to 2022-12-31 \
	--capital 28000 --seed 20261215 || exit 1
RUN=$(python3 -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); print(c.execute(\"select max(id) from runs where status='succeeded'\").fetchone()[0])" "$ROOT/db/noam.sqlite")
step verdict 6 "$NOAM" verdict "$RUN" || exit 1
echo "written under $DATA since the start: $(find "$DATA" -newer "$LOGS/.started" | wc -l) (expected 0)"
echo done
