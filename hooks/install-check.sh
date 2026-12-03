#!/usr/bin/env bash
# SessionStart hook that reports an agent-kit install other than the
# documented one. The rules live in install_check.py, pinned by
# tests/hooks/test_install_check.py. This wrapper exists for the flags:
# Python starts with `-E -s`, so the session's Python environment cannot
# stop the check (AGENTS.md, "Rules").

set -euo pipefail

exec python3 -E -s "$(dirname "${BASH_SOURCE[0]}")/install_check.py"
