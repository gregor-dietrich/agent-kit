#!/usr/bin/env bash
# PreToolUse guard for the edit tools (Status is the author's). The rules
# live in decisions_status_guard.py, pinned by
# tests/hooks/test_decisions_status_guard.py.
# It denies EVERY file edit, from bash (deny-without-verdict.sh), whenever
# its Python step exits non-zero: a test on the file name alone would miss
# a symlink to the log, which the guard resolves.
# Python starts with `-E -s`, so the session's Python environment cannot
# break the guard (AGENTS.md, "Rules").

set -euo pipefail

dir=$(dirname "${BASH_SOURCE[0]}")
input=$(cat)

# shellcheck source=hooks/deny-without-verdict.sh
verdict=$(printf '%s' "$input" |
	python3 -E -s "$dir/decisions_status_guard.py") ||
	. "$dir/deny-without-verdict.sh" "$input" $?
[ -z "$verdict" ] || printf '%s\n' "$verdict"
