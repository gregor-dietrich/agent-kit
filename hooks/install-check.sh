#!/usr/bin/env bash
# SessionStart hook that reports an agent-kit install other than the
# documented one. The rules live in install_check.py, pinned by
# tests/hooks/test_install_check.py. Python starts with `-E -s`, so the
# session's Python environment cannot stop the check (AGENTS.md, "Rules").

set -euo pipefail

# No python3: nothing here can run; stay quiet.
command -v python3 >/dev/null || exit 0

exec python3 -E -s "$(dirname "${BASH_SOURCE[0]}")/install_check.py"
