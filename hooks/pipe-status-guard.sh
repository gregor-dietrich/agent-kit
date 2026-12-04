#!/usr/bin/env bash
# PreToolUse prefilter for the Bash pipe-status guard. Its two rules (never
# read an exit status through a pipe — `make test | tail` reports tail's
# status, so a red gate reads as green — and never read `$?` after a command
# substitution in the same command) live in pipe_status_guard.py, pinned by
# tests/hooks/test_pipe_status_guard.py. This wrapper only keeps the hot
# path cheap: a command with no pipe, and no `$?` or `${?` beside a `$(` or
# a backtick, cannot trip either rule and exits here without paying an
# interpreter spawn. Conservative by construction: anything else falls
# through to the real checks in Python.
# Python starts with `-E -s`, so the session's Python environment cannot
# crash the guard open (AGENTS.md, "Rules").

set -euo pipefail

input=$(cat)
case "$input" in
*"|"*) ;;
*'$'\?* | *'$'\{\?*)
	case "$input" in
	*'$'\(* | *\`*) ;;
	*) exit 0 ;;
	esac
	;;
*) exit 0 ;;
esac

printf '%s' "$input" |
	python3 -E -s "$(dirname "${BASH_SOURCE[0]}")/pipe_status_guard.py"
