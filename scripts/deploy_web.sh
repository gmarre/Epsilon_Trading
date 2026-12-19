#!/usr/bin/env bash
# Build the Flutter web app and publish it where Caddy serves it (DEP-08).
#
#   scripts/deploy_web.sh            # as noam, from anywhere in the repository
#
# The API is reached at /api on the same origin (deploy/Caddyfile). Once, before the first run:
#   sudo mkdir -p /srv/noam_web && sudo chown noam:noam /srv/noam_web
set -euo pipefail

REPO=$(git -C "$(dirname "$0")" rev-parse --show-toplevel)
WEB_ROOT=${NOAM_WEB_ROOT:-/srv/noam_web}
API_BASE_URL=${API_BASE_URL:-/api}

if [[ ! -d $WEB_ROOT || ! -w $WEB_ROOT ]]; then
	me=$(id -un)
	echo "$WEB_ROOT is missing or not writable; once: sudo mkdir -p $WEB_ROOT && sudo chown $me:$me $WEB_ROOT" >&2
	exit 1
fi

cd "$REPO/app"
# The version is pinned in pubspec.yaml (docs/SETUP_FLUTTER.md): pub get refuses another one.
wanted=$(sed -n 's/^  flutter: *//p' pubspec.yaml | head -n 1)
current=$(flutter --version --machine | sed -n 's/.*"frameworkVersion": *"\([^"]*\)".*/\1/p')
if [[ -n $wanted && $current != "$wanted" ]]; then
	echo "Flutter $current installed, $wanted expected (docs/SETUP_FLUTTER.md)" >&2
	exit 1
fi

flutter pub get
flutter build web --release --dart-define=API_BASE_URL="$API_BASE_URL"
rsync -a --delete build/web/ "$WEB_ROOT"/

commit=$(git -C "$REPO" rev-parse --short HEAD)
echo "web app $commit published to $WEB_ROOT (API at $API_BASE_URL)"
