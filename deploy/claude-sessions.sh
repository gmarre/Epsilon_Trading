#!/usr/bin/env bash
# Start the Claude Code sessions of the VPS in tmux, after a reboot (DEPLOIEMENT_VPS.md, DEP-13).
#
#   deploy/claude-sessions.sh        # idempotent: a tmux session that exists is left alone
#
# Run at boot by the user service claude-sessions.service (deploy/claude-sessions.service).
# For each pair (tmux session, folder): when the session is missing, it is created detached and
# runs `claude --continue "<message>"` when the folder has a conversation to resume, `claude`
# otherwise, then a login shell, so the window stays open when Claude Code exits.
#
# Environment (for the tests): CLAUDE_SESSIONS="name:folder name:folder", CLAUDE_BIN,
# CLAUDE_CONFIG_DIR (Claude Code's own variable, ~/.claude by default), NETWORK_WAIT (seconds).
set -euo pipefail

SESSIONS=${CLAUDE_SESSIONS:-"moteur:$HOME/Epsilon_Trading app:$HOME/Epsilon_Trading_app"}
CLAUDE_BIN=${CLAUDE_BIN:-$HOME/.local/bin/claude}
PROJECTS=${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects
NETWORK_WAIT=${NETWORK_WAIT:-120}
MESSAGE="Le VPS a redémarré. Fais le point (git status, ce qui était en cours, montages, verrou \
des commandes lourdes) puis attends mes instructions, sans relancer de calcul lourd."

log() { echo "claude-sessions: $*"; }

# Remote control and the conversation need the network: wait for the name resolution, a while.
for ((i = 0; i < NETWORK_WAIT; i += 5)); do
	getent hosts api.anthropic.com >/dev/null 2>&1 && break
	sleep 5
done

# Claude Code keeps the conversations of a folder in projects/<path, every other character as ->.
has_conversation() {
	local dir="$PROJECTS/$(printf '%s' "$1" | sed 's/[^A-Za-z0-9]/-/g')"
	compgen -G "$dir/*.jsonl" >/dev/null
}

for pair in $SESSIONS; do
	name=${pair%%:*}
	folder=${pair#*:}
	if tmux has-session -t "=$name" 2>/dev/null; then
		log "$name: already running"
		continue
	fi
	if [[ ! -d $folder ]]; then
		log "$name: $folder missing, skipped"
		continue
	fi
	if has_conversation "$folder"; then
		command=$(printf '%q --continue %q' "$CLAUDE_BIN" "$MESSAGE")
		how="claude --continue"
	else
		command=$(printf '%q' "$CLAUDE_BIN")
		how="claude (no conversation to resume)"
	fi
	tmux new-session -d -s "$name" -c "$folder" "bash -lc $(printf '%q' "$command; exec bash -l")"
	log "$name: started in $folder with $how"
done
