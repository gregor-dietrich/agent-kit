"""The bash the bridge tests run under, once per leg (#37).

Both bridges, ``scripts/codex-agent.sh`` and ``scripts/agy-agent.sh``, claim
in their headers to be portable down to bash 3.2, stock macOS's. Nothing
else verifies it, so each ``bridge`` test runs under up to two legs:

- ``bash-path``: the first ``bash`` on PATH, whatever it is (bash 5 on
  Linux CI, or on a Mac with a newer bash installed).
- ``bash-3.2``: ``/bin/bash``, only where it is a real bash 3.2 (stock
  macOS). Elsewhere the leg is not generated, and one test in
  ``test_bash_legs.py`` is skipped with what ``/bin/bash`` is instead, so
  a run's skip summary shows in one line that the leg is not generated.

``BASH_COMPAT=32`` on a newer bash is no substitute: it keeps ``mapfile``,
``${x,,}`` and associative arrays, which 3.2 lacks, so it would look like
coverage without being any.

Where the PATH's bash is itself that ``/bin/bash`` 3.2, only ``bash-3.2``
is generated: the other leg would run the same binary again.
"""

import functools
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

_BASH32 = "/bin/bash"
_PRINT_VERSION = 'printf "%s.%s" "${BASH_VERSINFO[0]}" "${BASH_VERSINFO[1]}"'
_SHEBANG = "#!/usr/bin/env bash"


def _version(bash: str, env: dict[str, str] | None = None) -> str:
    """``major.minor`` as ``bash`` reports it, run with ``env``.

    With no ``env`` it gets an empty one, not the runner's: a ``BASH_ENV``
    there is sourced by ``bash -c`` and could print into the answer.
    """
    return subprocess.run(
        [bash, "-c", _PRINT_VERSION],
        env=env or {},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout


@functools.cache
def _probe_32() -> tuple[str | None, str]:
    """(``/bin/bash`` if it is 3.2 else None, what was found); once."""
    if not Path(_BASH32).exists():
        return None, "it does not exist"
    try:
        found = _version(_BASH32)
    except (OSError, subprocess.SubprocessError):
        return None, "it does not report a version"
    return (_BASH32 if found == "3.2" else None), f"it is {found}"


def _legs() -> list[str]:
    """The legs this machine can run, without running one binary twice."""
    if not _probe_32()[0]:
        return ["path"]
    found = shutil.which("bash")
    if found and os.path.realpath(found) == os.path.realpath(_BASH32):
        return ["3.2"]
    return ["path", "3.2"]


_LEGS = _legs()


@pytest.fixture(params=_LEGS, ids=[f"bash-{leg}" for leg in _LEGS])
def bash(request: pytest.FixtureRequest) -> str:
    """Absolute path of the bash this leg's bridge test runs under."""
    if request.param == "3.2":
        return _BASH32
    found = shutil.which("bash")
    assert found, "test needs bash on PATH"
    return found


@pytest.fixture
def no_bash_32() -> str | None:
    """Why the ``bash-3.2`` leg does not run here; None where it does."""
    path, found = _probe_32()
    return None if path else f"no real bash 3.2 at {_BASH32} ({found})"


@pytest.fixture
def assert_bash_leg(
    request: pytest.FixtureRequest, bash: str
) -> Callable[[dict[str, str], Path], None]:
    """The leg's assertion: ``check(env, wrapper)``.

    The bridge's own PATH decides the bash its wrapper runs under, and that
    bash is the leg's (exactly 3.2 on the ``bash-3.2`` leg).
    """

    def check(env: dict[str, str], wrapper: Path) -> None:
        expected = _version(bash)
        if request.node.callspec.params["bash"] == "3.2":
            assert expected == "3.2"
        assert _version("bash", env) == expected
        resolved = shutil.which("bash", path=env["PATH"])
        assert resolved
        assert os.path.realpath(resolved) == os.path.realpath(bash)
        first = wrapper.read_text(encoding="utf-8").splitlines()[0]
        assert first == _SHEBANG

    return check
