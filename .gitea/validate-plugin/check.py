"""Judge `claude plugin validate --json .`, read from stdin, for CI.

Fails on any error, on a plugin-directory check the CLI did not finish, and
unless the warnings are exactly EXPECTED. The CLI's exit status is not
enough: it is 0 on a warning or an unfinished check, and also with
marketplace.json or all of .claude-plugin/ gone, which show here as
expected warnings that are missing. For some faults the CLI reports nothing,
such as a hook command whose file does not exist or an unknown model in a
role file; tests/ pins those two.

Run it and the CLI from the root of a clean export (AGENTS.md, Gates): the
CLI does not finish on a checkout that holds .venv and .test-python.
package.json beside it pins the CLI.
"""

import json
import os
import sys

_NO_AUTHOR = (
    "No author information provided. Consider adding author details for "
    "plugin attribution"
)
_NOT_CONTEXT = (
    "CLAUDE.md at the plugin root is not loaded as project context. To ship "
    "context with your plugin, use a skill (skills/<name>/SKILL.md) instead."
)
# (file, path, message), or (file, field, code) for a finding of the
# plugin-directory check.
EXPECTED = {
    (
        ".claude-plugin/marketplace.json",
        "plugins[0] plugin.json → author",
        _NO_AUTHOR,
    ),
    (".claude-plugin/plugin.json", "author", _NO_AUTHOR),
    # This repository's own instructions, not the plugin's.
    ("CLAUDE.md", "root", _NOT_CONTEXT),
    (".claude-plugin/plugin.json", "icon", "ICON_MISSING"),
}

report = json.load(sys.stdin.buffer)
# `manifest` and `directory` can each be null.
parts = [p for p in (report["manifest"], *report["contents"]) if p]
errors, warnings = (
    {
        (os.path.relpath(part["file"]), item["path"], item["message"])
        for part in parts
        for item in part[kind]
    }
    for kind in ("errors", "warnings")
)
directory = report["directory"] or {"findings": [], "incomplete": False}
warnings |= {(f["file"], f["field"], f["code"]) for f in directory["findings"]}

problems = [
    f"{label}: {file}: {where}: {what}"
    for label, found in (
        ("error", errors),
        ("unexpected", warnings - EXPECTED),
        ("expected warning missing", EXPECTED - warnings),
    )
    for file, where, what in sorted(found)
]
if directory["incomplete"]:
    problems += ["unfinished check:", *directory["notes"]]
sys.exit("\n".join(problems) or 0)
