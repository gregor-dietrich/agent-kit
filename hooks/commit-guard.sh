#!/usr/bin/env bash
# PreToolUse prefilter for the Bash commit guard. The rule (a git commit or
# git merge message must not carry a closing or reopen keyword before an
# issue reference, nor be one the guard cannot read) lives in
# commit_guard.py, pinned by tests/hooks/test_commit_guard.py and
# tests/hooks/test_text_forms.py. This wrapper only keeps the hot path
# cheap: commands that do not mention git together with commit or merge —
# the vast majority — exit here without paying an interpreter spawn.
# Conservative by construction: any mention at all falls through to the
# real tokenizing checks in Python.
# Without python3 on PATH it denies instead, from bash
# (deny-without-python3.sh), whatever the prefilter passed on.
# Python starts with `-E -s`, so the session's Python environment cannot
# crash the guard open (AGENTS.md, "Rules").

set -euo pipefail

input=$(cat)
case "$input" in
*git*)
	case "$input" in
	*commit* | *merge*) ;;
	*) exit 0 ;;
	esac
	;;
*) exit 0 ;;
esac

dir=$(dirname "${BASH_SOURCE[0]}")
# shellcheck source=hooks/deny-without-python3.sh
command -v python3 >/dev/null || . "$dir/deny-without-python3.sh" "$input"

printf '%s' "$input" |
	python3 -E -s "$dir/commit_guard.py"
