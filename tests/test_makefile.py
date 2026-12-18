"""lint-repo, the target hooks and CI run, still runs lint-shell; lint,
which CI runs, still runs lint-types, and that still finds a type error."""

import os
import re
import subprocess
import tomllib
from pathlib import Path

import pytest

import hook_lib

_ROOT = Path(__file__).resolve().parents[1]
# Extends devkit's gate.sh list (MAKEFLAGS, MFLAGS, MAKELEVEL, MAKEFILES) with
# GNUMAKEFLAGS: keeps an outer make's jobserver, or an injected makefile, out
# of the run.
_MAKE_ENV = ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEFILES", "GNUMAKEFLAGS")


def _make(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["make", *args],
        cwd=_ROOT,
        env={k: v for k, v in os.environ.items() if k not in _MAKE_ENV},
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
        timeout=60,
    )


def _rules(target: str) -> tuple[int, str, list[str]]:
    """Return make's exit status, its stderr and *target*'s rule lines.

    -n runs no recipe; only the parse-time devkitw lookup executes. -p dumps
    the environment, so stdout and the environment stay inside this helper:
    neither can reach an assert, a failure message or a `-l` locals dump.
    """
    made = _make("-pn", target)
    rules = re.findall(rf"^{target}:(.*)$", made.stdout, re.MULTILINE)
    return made.returncode, made.stderr, rules


@pytest.mark.parametrize(
    ("target", "own"), [("lint-repo", "lint-shell"), ("lint", "lint-types")]
)
def test_a_devkit_target_runs_this_projects_own(target: str, own: str) -> None:
    returncode, stderr, rules = _rules(target)
    if returncode:
        pytest.fail(stderr, pytrace=False)
    assert len(rules) == 1, rules
    prereqs = rules[0].split()
    assert own in prereqs
    # Were devkit's target renamed, the Makefile's own line would still
    # define one whose only prerequisite is this project's.
    assert set(prereqs) - {own}


def test_pyright_checks_both_folders_at_the_hooks_floor() -> None:
    # pyright exits 0 on a missing folder and on a setting it does not know,
    # so a rename or a typo would weaken the check in silence.
    project = tomllib.loads(
        (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    )
    assert project["tool"]["pyright"] == {
        "include": ["hooks", "scripts"],
        "typeCheckingMode": "standard",
        "pythonVersion": ".".join(map(str, hook_lib.FLOOR)),
    }
    for folder in ("hooks", "scripts"):
        assert list((_ROOT / folder).glob("*.py")), folder


def test_lint_types_fails_on_a_planted_error(tmp_path: Path) -> None:
    # The Makefile's own recipe, run on a project of two planted files. The
    # name is in 3.11's stdlib, so a check at the venv's 3.13 would pass it.
    recipe = _make("-n", "-o", "install", "lint-types")
    assert recipe.returncode == 0, recipe.stderr
    (tmp_path / "pyproject.toml").write_bytes(
        (_ROOT / "pyproject.toml").read_bytes()
    )
    (tmp_path / ".venv").symlink_to(_ROOT / ".venv")
    # A config file of the user's own must not displace the project's.
    (tmp_path / "pyrightconfig.json").write_text(
        '{"include": ["nowhere"]}', encoding="utf-8"
    )
    planted = [tmp_path / d / "planted.py" for d in ("hooks", "scripts")]
    for file in planted:
        file.parent.mkdir()
        file.write_text("from datetime import UTC\n", encoding="utf-8")
    checked = subprocess.run(
        ["bash", "-c", recipe.stdout],
        cwd=tmp_path,
        # The caller's could put escape codes into the line looked for.
        env={**os.environ, "FORCE_COLOR": "0"},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert checked.returncode == 1, checked.stdout + checked.stderr
    for file in planted:
        # 1:22 is UTC; the message after it follows the locale.
        assert f"{file}:1:22 - error" in checked.stdout, checked.stderr
