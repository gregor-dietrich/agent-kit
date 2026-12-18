"""CI's verdict on `claude plugin validate --json .`: the expected warnings
pass, anything more or less fails."""

import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_CHECK = _ROOT / ".gitea/validate-plugin/check.py"
_NO_AUTHOR = (
    "No author information provided. Consider adding author details for "
    "plugin attribution"
)


def _part(file: str, path: str, message: str) -> dict[str, Any]:
    warning = {"path": path, "message": message, "code": None}
    return {"file": str(_ROOT / file), "errors": [], "warnings": [warning]}


def _report() -> dict[str, Any]:
    """The CLI's 2.1.353 report on this repository, cut to what is read."""
    return {
        "success": True,
        "manifest": _part(
            ".claude-plugin/marketplace.json",
            "plugins[0] plugin.json → author",
            _NO_AUTHOR,
        ),
        "contents": [
            _part(".claude-plugin/plugin.json", "author", _NO_AUTHOR),
            _part(
                "CLAUDE.md",
                "root",
                "CLAUDE.md at the plugin root is not loaded as project "
                "context. To ship context with your plugin, use a skill "
                "(skills/<name>/SKILL.md) instead.",
            ),
        ],
        "directory": {
            "findings": [
                {
                    "code": "ICON_MISSING",
                    "severity": "warning",
                    "file": ".claude-plugin/plugin.json",
                    "field": "icon",
                }
            ]
        },
    }


def _check(report: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, _CHECK],
        input=report,
        cwd=_ROOT,
        capture_output=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


def test_the_expected_warnings_pass() -> None:
    checked = _check(json.dumps(_report()))
    assert (checked.returncode, checked.stderr) == (0, "")


def _manifest_error(report: dict[str, Any]) -> None:
    report["manifest"]["errors"] = [{"path": "name", "message": "Invalid"}]


def _file_error(report: dict[str, Any]) -> None:
    # The CLI runs no directory check on a plugin.json it cannot parse.
    report["contents"][0]["errors"] = [{"path": "json", "message": "Bad JSON"}]
    report["directory"] = None


def _new_warning(report: dict[str, Any]) -> None:
    report["contents"].append(_part("hooks/hooks.json", "hooks", "unknown"))


def _reworded_warning(report: dict[str, Any]) -> None:
    report["contents"][0]["warnings"][0]["message"] = "reworded"


def _new_finding(report: dict[str, Any]) -> None:
    report["directory"]["findings"].append(
        {"code": "MANIFEST_NOT_FOUND", "file": "plugin.json", "field": None}
    )


def _no_marketplace(report: dict[str, Any]) -> None:
    # What the CLI prints, exiting 0, once marketplace.json is deleted.
    report["manifest"] = report["contents"].pop(0)


def _nothing_checked(report: dict[str, Any]) -> None:
    report |= {"manifest": None, "contents": [], "directory": None}


@pytest.mark.parametrize(
    ("plant", "named"),
    [
        (
            _manifest_error,
            "error: .claude-plugin/marketplace.json: name: Invalid",
        ),
        (_file_error, "error: .claude-plugin/plugin.json: json: Bad JSON"),
        (_new_warning, "unexpected warning: hooks/hooks.json: hooks: unknown"),
        (
            _reworded_warning,
            "unexpected warning: .claude-plugin/plugin.json: author: reworded",
        ),
        (
            _new_finding,
            "unexpected warning: plugin.json: None: MANIFEST_NOT_FOUND",
        ),
        (
            _no_marketplace,
            "expected warning missing: .claude-plugin/marketplace.json",
        ),
        (_nothing_checked, "expected warning missing: CLAUDE.md"),
    ],
)
def test_anything_else_fails_and_is_named(
    plant: Callable[[dict[str, Any]], None], named: str
) -> None:
    report = _report()
    plant(report)
    checked = _check(json.dumps(report))
    assert checked.returncode == 1
    assert named in checked.stderr


def test_a_report_it_cannot_read_fails() -> None:
    assert _check("").returncode == 1
