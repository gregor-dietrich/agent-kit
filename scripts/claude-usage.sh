#!/usr/bin/env bash
# Sums the token usage of Claude Code dispatches from the session's logs, for
# the delegation skill's cost report. The rules live in claude_usage.py,
# pinned by tests/scripts/test_claude_usage.py. This wrapper exists for the
# flags: Python starts with `-I`, which ignores every `PYTHON*` variable,
# leaves out the user site and keeps the working directory off the path, so
# the session's Python environment cannot change what it reads or hand it a
# module; the script imports nothing beside it, so (unlike the hooks, which
# need their own directory for `hook_lib`) nothing needs that directory.

set -euo pipefail

exec python3 -I "$(dirname "${BASH_SOURCE[0]}")/claude_usage.py" "$@"
