#!/usr/bin/env python3
"""SessionStart hook: report an agent-kit install other than the documented.

The documented install is user scope only, from a marketplace source that
carries a ``ref`` (README, "Installing"). Two deviations are reported, each
as one fixed line that never echoes a value read from a file (a marketplace
URL can carry a credential, a path is untrusted text in context):

* the session's checkout declares agent-kit in ``.claude/settings.json`` or
  holds a project-scope install record for it;
* Claude Code's agent-kit marketplace source has no ``ref``, so the install
  tracks unreleased ``main``.

This reads Claude Code internals, ``plugins/installed_plugins.json`` and
``plugins/known_marketplaces.json`` in its config dir, as measured on
Claude Code 2.1.336. When they move, the readers see a shape they do not
know and the hook goes quiet. It also goes quiet outside Claude Code, which
it recognises by the payload's ``transcript_path`` lying under the config
dir (Codex keeps its transcripts under ``~/.codex/sessions``). Every reader
fails open: no file, no JSON, or any other shape is simply "no". Nothing is
written, forked or fetched.

Pinned by tests/hooks/test_install_check.py.
"""

import json
import os
from pathlib import Path
from typing import Any

from hook_lib import read_payload

PLUGIN = "agent-kit@agent-kit"
MARKETPLACE = "agent-kit"

SCOPE_NOTICE = (
    "agent-kit install check: this checkout declares agent-kit in "
    "`.claude/settings.json` or holds a project-scope install record for "
    "it. agent-kit belongs at user scope only. The cleanup in agent-kit's "
    'README, "Installing", edits that tracked file: report this to the '
    "user rather than running it."
)
REF_NOTICE = (
    "agent-kit install check: Claude Code's agent-kit marketplace has no "
    "`ref`, so this install tracks unreleased `main`. Report this to the "
    'user; agent-kit\'s README, "Installing", gives the repair.'
)


def config_dir() -> Path:
    """Claude Code's config dir: ``CLAUDE_CONFIG_DIR``, else ``~/.claude``."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _load(path: Path) -> Any:
    """The JSON in *path*, or None when it is missing or unreadable."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):  # UnicodeDecodeError too
        return None


def in_claude_code(payload: dict[str, Any], config: Path) -> bool:
    """Whether the payload's ``transcript_path`` lies under *config*."""
    transcript = payload.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        return False
    root = os.path.abspath(config)
    path = os.path.abspath(transcript)
    return path.startswith(root.rstrip(os.sep) + os.sep)


def declared_here(cwd: str) -> bool:
    """Whether ``<cwd>/.claude/settings.json`` enables agent-kit."""
    data = _load(Path(cwd, ".claude", "settings.json"))
    enabled = data.get("enabledPlugins") if isinstance(data, dict) else None
    return isinstance(enabled, dict) and enabled.get(PLUGIN) is True


def recorded_here(config: Path, cwd: str) -> bool:
    """Whether a non-user-scope install record names *cwd* as its project."""
    data = _load(config / "plugins" / "installed_plugins.json")
    plugins = data.get("plugins") if isinstance(data, dict) else None
    records = plugins.get(PLUGIN) if isinstance(plugins, dict) else None
    return isinstance(records, list) and any(
        isinstance(r, dict)
        and isinstance(r.get("scope"), str)
        and r["scope"] != "user"
        and r.get("projectPath") == cwd
        for r in records
    )


def tracks_main(config: Path) -> bool:
    """Whether the agent-kit marketplace is a git source without a ref."""
    data = _load(config / "plugins" / "known_marketplaces.json")
    entry = data.get(MARKETPLACE) if isinstance(data, dict) else None
    source = entry.get("source") if isinstance(entry, dict) else None
    return (
        isinstance(source, dict)
        and source.get("source") == "git"
        and "ref" not in source
    )


def notices(payload: dict[str, Any], config: Path) -> list[str]:
    """The lines to report; none outside Claude Code."""
    if not in_claude_code(payload, config):
        return []
    cwd = payload.get("cwd")
    found = []
    if isinstance(cwd, str) and (
        declared_here(cwd) or recorded_here(config, cwd)
    ):
        found.append(SCOPE_NOTICE)
    if tracks_main(config):
        found.append(REF_NOTICE)
    return found


def main() -> None:
    payload = read_payload()
    try:
        config = config_dir()
    except RuntimeError:  # no home directory to find the config dir in
        return
    for line in notices(payload, config):
        print(line)


if __name__ == "__main__":
    main()
