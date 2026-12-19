#!/usr/bin/env bash
# Daily backup of what cannot be regenerated, to the object storage (DEP-09).
#
# db/noam.sqlite (runs, jobs, trial counter, labels and lines of the review), review/, runs/ and
# logs/. Copies only: nothing is ever deleted in the bucket, except the database copies older
# than KEEP_DAYS. Run by noam-backup.service (as noam, with /etc/noam/noam.env); by hand:
#   scripts/backup_vps.sh
# Needs sqlite3 and rclone with the remote of DEP-04 (~/.config/rclone/rclone.conf, never in git).
set -euo pipefail

ENV_FILE=${NOAM_ENV_FILE:-/etc/noam/noam.env}
if [[ -z ${DATA_ROOT:-} && -r $ENV_FILE ]]; then
	# Only DATA_ROOT is read: the file is not sourced (a value may hold spaces).
	DATA_ROOT=$(sed -n 's/^DATA_ROOT=//p' "$ENV_FILE" | tail -n 1 | tr -d '"'"'"'\r')
fi
: "${DATA_ROOT:?DATA_ROOT is not set (see /etc/noam/noam.env)}"
REMOTE=${NOAM_BACKUP_REMOTE:-ovh:noam-backup}
KEEP_DAYS=${NOAM_BACKUP_KEEP_DAYS:-45}

for tool in sqlite3 rclone; do
	command -v "$tool" >/dev/null || {
		echo "missing: $tool" >&2
		exit 1
	}
done
[[ -f $DATA_ROOT/db/noam.sqlite ]] || {
	echo "no database at $DATA_ROOT/db/noam.sqlite" >&2
	exit 1
}

STAMP=$(date -u +%Y-%m-%dT%H%M%SZ)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

# A consistent copy, even while a run or the API writes to the database.
sqlite3 "$DATA_ROOT/db/noam.sqlite" ".backup '$TMP/noam.sqlite'"
check=$(sqlite3 "$TMP/noam.sqlite" "PRAGMA integrity_check;")
if [[ $check != ok ]]; then
	echo "the copy of the database is damaged: $check" >&2
	exit 1
fi
runs=$(sqlite3 "$TMP/noam.sqlite" "SELECT count(*) FROM runs;" 2>/dev/null || echo "?")

rclone copyto "$TMP/noam.sqlite" "$REMOTE/db/noam-$STAMP.sqlite"
for folder in runs review logs; do
	if [[ -d $DATA_ROOT/$folder ]]; then
		rclone copy "$DATA_ROOT/$folder" "$REMOTE/$folder" --transfers 8 --checkers 16
	fi
done
rclone delete "$REMOTE/db" --min-age "${KEEP_DAYS}d"

echo "backup $STAMP done: database ($runs runs), runs/, review/, logs/ -> $REMOTE"
