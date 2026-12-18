#!/usr/bin/env bash
# PreToolUse prefilter for the Bash tea guard. The rules (a single-entity
# issue/PR read must carry --comments — every other tea view hides them;
# a comment or PR write must not carry a closing or reopen keyword before
# an issue reference, nor text the guard cannot read; a comment, PR or issue
# write must not carry what looks like a credential) live in tea_guard.py,
# pinned by tests/hooks/test_tea_guard.py and tests/hooks/test_text_forms.py.
# This wrapper keeps the hot path cheap: commands that never mention
# tea — the vast majority — exit here without paying an interpreter spawn.
# Conservative by construction: any mention at all falls through to the
# real tokenizing checks in Python.
# Python starts with `-E -s`, so the session's Python environment cannot
# break the guard (AGENTS.md, "Rules"). A non-zero exit of any cause denies
# (deny-without-verdict.sh): the client would let the call proceed on it.

set -euo pipefail

input=$(cat)
case "$input" in
*tea*) ;;
*) exit 0 ;;
esac

dir=$(dirname "${BASH_SOURCE[0]}")

# shellcheck source=hooks/deny-without-verdict.sh
printf '%s' "$input" |
	python3 -E -s "$dir/tea_guard.py" ||
	. "$dir/deny-without-verdict.sh" "$input" $?
