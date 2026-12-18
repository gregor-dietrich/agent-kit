#!/usr/bin/env bash
# PreToolUse prefilter for the Bash pipe-status guard. Its two rules (never
# read an exit status through a pipe — `make test | tail` reports tail's
# status, so a red gate reads as green — and never read `$?` after a command
# substitution in the same command) live in pipe_status_guard.py, pinned by
# tests/hooks/test_pipe_status_guard.py. This wrapper keeps the hot
# path cheap: a command with no pipe, and no `$?` or `${?` beside a `$(` or
# a backtick, cannot trip either rule and exits here without paying an
# interpreter spawn. Conservative by construction: anything else falls
# through to the real checks in Python.
# Python starts with `-E -s`, so the session's Python environment cannot
# break the guard (AGENTS.md, "Rules"). A non-zero exit of any cause denies
# (deny-without-verdict.sh): the client would let the call proceed on it.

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

dir=$(dirname "${BASH_SOURCE[0]}")

# shellcheck source=hooks/deny-without-verdict.sh
printf '%s' "$input" |
	python3 -E -s "$dir/pipe_status_guard.py" ||
	. "$dir/deny-without-verdict.sh" "$input" $?
