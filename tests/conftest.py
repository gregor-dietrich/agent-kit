"""Put the venv's ``bin`` first on PATH, and share ``python3_dir``.

The hooks and ``scripts/claude_usage.py`` the tests start then run under the
venv's python3, where coverage measures them; in a session they run under
the user's python3. The floor tests run each guard once at 3.8, 3.9 and 3.10
and ``claude-usage.sh`` once at 3.10, and an import check holds every
hooks/*.py and scripts/*.py import, function-level ones included, to 3.10's
stdlib. They get their interpreters from the ``python3_dir`` fixture here.
"""

import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]

os.environ["PATH"] = os.pathsep.join(
    [str(Path(sys.executable).parent), *filter(None, [os.environ.get("PATH")])]
)


@pytest.fixture(scope="session")
def python3_dir(
    pytestconfig: pytest.Config, tmp_path_factory: pytest.TempPathFactory
) -> Callable[[str], Path]:
    """A directory whose ``python3`` is CPython *version*, fetched by uv.

    Fetched into ``.test-python/`` under the repository (a temporary
    directory when the pytest cache plugin is disabled), with HOME, the XDG
    directories and uv's own pointed there as well, so the real global
    install is never touched and a warm directory skips the download. Not
    the pytest cache: devkit's test.sh passes ``--cache-clear``, which would
    wipe it and fetch both CPythons on every ``make test``.
    """
    if getattr(pytestconfig, "cache", None):
        root = _ROOT / ".test-python"
        root.mkdir(exist_ok=True)
    else:
        root = tmp_path_factory.mktemp("python3")
    env = {k: v for k, v in os.environ.items() if not k.startswith("UV_")}
    env |= {
        key: str(root / key.lower())
        for key in (
            "XDG_CACHE_HOME",
            "XDG_CONFIG_HOME",
            "XDG_DATA_HOME",
            "XDG_BIN_HOME",
            "UV_CACHE_DIR",
            "UV_PYTHON_INSTALL_DIR",
        )
    }
    env["HOME"] = str(root)
    uv = Path(sys.executable).with_name("uv")

    def run_uv(*args: str) -> str:
        result = subprocess.run(
            [str(uv), *args],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
        assert result.returncode == 0, result.stderr
        return result.stdout.strip()

    def fetch(version: str) -> Path:
        run_uv("python", "install", "--no-bin", version)
        found = run_uv(
            "python", "find", "--no-project", "--managed-python", version
        )
        bin_dir = root / f"bin-{version}"
        bin_dir.mkdir(exist_ok=True)
        # Renamed into place, so a session sharing the directory never finds
        # python3 missing and falls through to the next one on PATH.
        link = bin_dir / f".python3.{os.getpid()}"
        link.unlink(missing_ok=True)
        link.symlink_to(found)
        link.replace(bin_dir / "python3")
        ran = subprocess.run(
            [
                bin_dir / "python3",
                "-c",
                "import sys; print(*sys.version_info[:2], sep='.')",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout.strip()
        assert ran == version, ran
        return bin_dir

    return fetch
