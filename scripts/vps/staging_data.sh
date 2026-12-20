#!/usr/bin/env bash
# Staging DATA_ROOT of the API until the switch (DEP-08, DEP-11): the main registry, runs/ and
# review/ of /srv/noam_data are copied, never written; the large read-only inputs are linked.
#
#   scripts/vps/staging_data.sh [staging root]      (default ~/staging_data)
#
# Linked: base/, events/, dataset/ (read), features/ (a cache keyed by hash: a new store written
# there is valid for the main tree too), tmp/ (regenerable caches, and the lock of the heavy
# commands: the staging API and a command line on the main tree never run two at once).
# Copied: db/noam.sqlite (sqlite backup, source opened read-only), runs/, review/. Refuses to
# touch a staging root that already holds a database.
set -euo pipefail

DATA=${DATA_SOURCE:-/srv/noam_data}
ROOT=$(realpath -m "${1:-$HOME/staging_data}")
[[ ! -e $ROOT/db/noam.sqlite ]] || {
	echo "$ROOT already holds a database: remove the staging root first" >&2
	exit 1
}

mkdir -p "$ROOT"/{db,logs}
chmod 750 "$ROOT"
for folder in base events dataset features tmp; do
	ln -sfn "$DATA/$folder" "$ROOT/$folder"
done
python3 - "$DATA/db/noam.sqlite" "$ROOT/db/noam.sqlite" <<'EOF'
import sqlite3, sys
src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
src.backup(dst)
print("registry copied:", dst.execute("select count(*) from runs").fetchone()[0], "runs;",
      "integrity", dst.execute("pragma integrity_check").fetchone()[0])
EOF
cp -a "$DATA/runs" "$ROOT/runs"
cp -a "$DATA/review" "$ROOT/review"
chmod -R g-w,o-rwx "$ROOT"/db "$ROOT"/runs "$ROOT"/review
du -sh "$ROOT"/runs "$ROOT"/review "$ROOT"/db
echo "staging DATA_ROOT ready: $ROOT"
