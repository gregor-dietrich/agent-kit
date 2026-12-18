#!/usr/bin/env bash
# PreToolUse guard for the edit tools (Status is the author's). The rules
# live in decisions_status_guard.py, pinned by
# tests/hooks/test_decisions_status_guard.py.
# Without python3 on PATH it denies EVERY file edit, from bash
# (deny-without-python3.sh): a test on the file name alone would miss a
# symlink to the log, which the guard resolves.
# This wrapper exists for the flags: Python starts with `-E -s`, so the
# session's Python environment cannot crash the guard open (AGENTS.md,
# "Rules").

set -euo pipefail

dir=$(dirname "${BASH_SOURCE[0]}")
# shellcheck source=hooks/deny-without-python3.sh
command -v python3 >/dev/null || . "$dir/deny-without-python3.sh" "$(cat)"

exec python3 -E -s "$dir/decisions_status_guard.py"
