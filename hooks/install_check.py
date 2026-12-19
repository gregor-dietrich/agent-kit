#!/usr/bin/env python3
"""SessionStart hook: report an undocumented agent-kit install.

The documented install is user scope only, from a marketplace source that
carries a ``ref`` the clone follows (README, "Installing"). Three
deviations are reported, each as one fixed line that never echoes a value
read from a file (a marketplace URL can carry a credential, a path is
untrusted text in context):

* the session's directory declares agent-kit in ``.claude/settings.json``
  or holds a project-scope install record for it;
* Claude Code's agent-kit marketplace source has no ``ref``, so the install
  tracks unreleased ``main``;
* the source has a ``ref`` but the marketplace clone's ``.git/HEAD`` is on
  another branch.

The first looks at the session's directory alone and never walks up to the
git root, because Claude Code does not either: a session started in a
subdirectory loads neither the root's project settings nor the plugins they
enable, and a project-scope install names the directory it ran in (measured
on Claude Code 2.1.353).

This reads Claude Code internals, as measured on Claude Code 2.1.336:
``plugins/installed_plugins.json`` and ``plugins/known_marketplaces.json``
in its config dir, and the marketplace clone's ``.git/HEAD``. When a file
or key moves, the readers see a shape they do not know and the hook goes
quiet, except that a ``ref`` renamed to another key reads as no ref. It
also goes quiet outside Claude Code, which it recognises by the payload's
``transcript_path`` lying under the config dir (Codex keeps its transcripts
under ``$CODEX_HOME/sessions``, ``~/.codex`` by default). Every reader
fails open: no file, no JSON, or any other shape is simply "no". Nothing is
written, forked or fetched.

Pinned by tests/hooks/test_install_check.py.
"""

import json
import os
from pathlib import Path
from typing import Any

from hook_lib import claude_config_dir, read_payload

PLUGIN = "agent-kit@agent-kit"
MARKETPLACE = "agent-kit"

SCOPE_NOTICE = (
    "agent-kit install check: the session's directory declares agent-kit in "
    "`.claude/settings.json` or holds a project-scope install record for "
    "it. agent-kit belongs at user scope only. Report this to the user "
    "rather than running the cleanup in agent-kit's README, "
    '"Installing": it can change a tracked file.'
)
REF_NOTICE = (
    "agent-kit install check: Claude Code's agent-kit marketplace has no "
    "`ref`, so this install tracks unreleased `main`. Report this to the "
    "user rather than running the repair in agent-kit's README, "
    '"Installing".'
)
OFF_REF_NOTICE = (
    "agent-kit install check: Claude Code's agent-kit marketplace clone is "
    "not on the branch its `ref` names, so this install does not follow "
    "that ref. Report this to the user rather than running the repair in "
    'agent-kit\'s README, "Installing".'
)
HEAD_PREFIX = "ref: refs/heads/"


def _read(path: Path) -> str | None:
    """The text of the regular file *path*, or None when unreadable.

    A settings file belongs to whatever checkout the session opened, so a
    symlink to a device or a FIFO must neither hang nor exhaust memory.
    """
    try:
        return path.read_text(encoding="utf-8") if path.is_file() else None
    except (OSError, ValueError):  # UnicodeDecodeError too
        return None


def _load(path: Path) -> Any:
    """The JSON in *path*, or None when it is missing or unreadable."""
    text = _read(path)
    try:
        return None if text is None else json.loads(text)
    except (ValueError, RecursionError):
        return None


def _entry(config: Path) -> dict[str, Any]:
    """The agent-kit entry of ``known_marketplaces.json``, or ``{}``."""
    data = _load(config / "plugins" / "known_marketplaces.json")
    entry = data.get(MARKETPLACE) if isinstance(data, dict) else None
    return entry if isinstance(entry, dict) else {}


def _git_source(entry: dict[str, Any]) -> dict[str, Any]:
    """The entry's source when it is a git source, else ``{}``."""
    source = entry.get("source")
    if isinstance(source, dict) and source.get("source") == "git":
        return source
    return {}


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
    """Whether a project-scope install record names *cwd*."""
    data = _load(config / "plugins" / "installed_plugins.json")
    plugins = data.get("plugins") if isinstance(data, dict) else None
    records = plugins.get(PLUGIN) if isinstance(plugins, dict) else None
    return isinstance(records, list) and any(
        isinstance(r, dict)
        and r.get("scope") == "project"
        and r.get("projectPath") == cwd
        for r in records
    )


def tracks_main(config: Path) -> bool:
    """Whether the agent-kit marketplace is a git source without a ref."""
    source = _git_source(_entry(config))
    return bool(source) and "ref" not in source


def off_ref(config: Path) -> bool:
    """Whether the marketplace clone is on another branch than its ref."""
    entry = _entry(config)
    ref = _git_source(entry).get("ref")
    where = entry.get("installLocation")
    if not (
        isinstance(ref, str)
        and ref
        and isinstance(where, str)
        and os.path.isabs(where)
    ):
        return False
    head = (_read(Path(where, ".git", "HEAD")) or "").strip()
    return head.startswith(HEAD_PREFIX) and head[len(HEAD_PREFIX) :] != ref


def _user_settings(cwd: str, config: Path) -> bool:
    """Whether the session's settings file is a profile's user settings.

    That is ``settings.json`` in *config*, or in the default ``~/.claude``
    another profile may use: a session in ``$HOME``, or a ``.claude`` or
    settings file linked there. Neither notice nor cleanup fits that file.
    """
    try:
        here = Path(cwd, ".claude", "settings.json").resolve()
        return (
            here == (config / "settings.json").resolve()
            or here == (Path.home() / ".claude" / "settings.json").resolve()
        )
    except (OSError, ValueError, RuntimeError):
        return False


def notices(payload: dict[str, Any], config: Path) -> list[str]:
    """The lines to report; none outside Claude Code."""
    if not in_claude_code(payload, config):
        return []
    cwd = payload.get("cwd")
    found = []
    if (
        isinstance(cwd, str)
        and not _user_settings(cwd, config)
        and (declared_here(cwd) or recorded_here(config, cwd))
    ):
        found.append(SCOPE_NOTICE)
    if tracks_main(config):
        found.append(REF_NOTICE)
    if off_ref(config):
        found.append(OFF_REF_NOTICE)
    return found


def main() -> None:
    payload = read_payload()
    try:
        config = claude_config_dir()
    except RuntimeError:  # no home directory to find the config dir in
        return
    for line in notices(payload, config):
        print(line)


if __name__ == "__main__":
    main()
