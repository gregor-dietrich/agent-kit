#!/usr/bin/env bash
# Sums the token usage of Claude Code dispatches from the session's logs, for
# the delegation skill's cost report. The rules live in claude_usage.py,
# pinned by tests/scripts/test_claude_usage.py. This wrapper exists for the
# flags: Python starts with `-I`, which ignores every `PYTHON*` variable and
# leaves out the user site and the script's own directory, so none of those
# can hand it a module. The script imports nothing beside it, so (unlike the
# hooks, which need their directory for `hook_lib`) it needs none of them.

set -euo pipefail

exec python3 -I "$(dirname "${BASH_SOURCE[0]}")/claude_usage.py" "$@"
