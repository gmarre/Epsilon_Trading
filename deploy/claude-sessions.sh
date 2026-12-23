#!/usr/bin/env bash
# Start the Claude Code session of the VPS in tmux, after a reboot (DEPLOIEMENT_VPS.md, DEP-13).
#
#   deploy/claude-sessions.sh        # idempotent: a session where Claude Code runs is left alone
#
# Run at boot by the user service claude-sessions.service (deploy/claude-sessions.service).
# One session since D92: (moteur, ~/Epsilon_Trading). Claude Code runs there as
# `claude --continue "<message>"` when the folder has a conversation to resume, `claude`
# otherwise:
# - session missing: created detached, the command followed by a login shell, so the window
#   stays open when Claude Code exits;
# - session there but Claude Code no longer running in it (it was quit): the command is typed in
#   its window, when that window waits at a shell prompt; a window busy with something else is
#   left alone.
#
# Environment (for the tests): CLAUDE_SESSIONS="name:folder name:folder", CLAUDE_BIN,
# CLAUDE_CONFIG_DIR (Claude Code's own variable, ~/.claude by default), NETWORK_WAIT (seconds).
set -euo pipefail

SESSIONS=${CLAUDE_SESSIONS:-"moteur:$HOME/Epsilon_Trading"}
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

# Whether a Claude Code process runs under one of the panes of the tmux session $1.
claude_running() {
	local claude_name tree pane
	claude_name=$(basename "$CLAUDE_BIN")
	tree=$(ps -eo pid=,ppid=,comm=)
	for pane in $(tmux list-panes -s -t "=$1" -F '#{pane_pid}'); do
		if awk -v root="$pane" -v want="$claude_name" '
			{ parent[$1] = $2; name[$1] = $3 }
			END {
				for (p in name) {
					if (name[p] != want) continue
					for (q = p; q != "" && q != 0 && q != 1; q = parent[q])
						if (q == root) found = 1
				}
				exit !found
			}' <<<"$tree"; then
			return 0
		fi
	done
	return 1
}

for pair in $SESSIONS; do
	name=${pair%%:*}
	folder=${pair#*:}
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
	if ! tmux has-session -t "=$name" 2>/dev/null; then
		tmux new-session -d -s "$name" -c "$folder" "bash -lc $(printf '%q' "$command; exec bash -l")"
		log "$name: started in $folder with $how"
	elif claude_running "$name"; then
		log "$name: already running"
	else
		current=$(tmux display-message -p -t "=$name:" '#{pane_current_command}')
		case $current in
		bash | sh | zsh | dash)
			tmux send-keys -t "=$name:" "cd $(printf '%q' "$folder") && $command" Enter
			log "$name: Claude Code had quit, restarted in $folder with $how"
			;;
		*)
			log "$name: Claude Code not running, but the window runs $current: left alone"
			;;
		esac
	fi
done
