"""Judge `claude plugin validate --json .`, read from stdin, for CI.

Fails on any error, and unless the warnings are exactly EXPECTED, the only
list of them. The CLI's exit status is not enough: it is 0 on a warning, and
also with marketplace.json or all of .claude-plugin/ gone. Both show here as
an expected warning that is missing.

Run it from the repository's root, with pipefail, so that the CLI's own
failure counts too. package.json beside it pins the CLI; the report's shape
and EXPECTED were measured with 2.1.353.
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
# plugin-directory check, the only warnings that carry a code.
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
# `manifest` and `directory` are null where the CLI found none to check.
parts = [p for p in (report["manifest"], *report["contents"]) if p]
errors, warnings = (
    {
        (os.path.relpath(part["file"]), item["path"], item["message"])
        for part in parts
        for item in part[kind]
    }
    for kind in ("errors", "warnings")
)
directory = report["directory"] or {"findings": []}
warnings |= {(f["file"], f["field"], f["code"]) for f in directory["findings"]}

problems = [
    f"{label}: {file}: {where}: {what}"
    for label, found in (
        ("error", errors),
        ("unexpected warning", warnings - EXPECTED),
        ("expected warning missing", EXPECTED - warnings),
    )
    for file, where, what in sorted(found, key=str)
]
sys.exit("\n".join(problems) or 0)
