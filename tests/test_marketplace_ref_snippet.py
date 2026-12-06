"""Behavioral pin for the marketplace-ref repair snippet in ``README.md``.

Extracts the ``sh`` block under "Installing" that edits
``known_marketplaces.json`` and runs it as printed, under bash and, where
installed, zsh, against a scratch ``HOME`` and a fake ``claude`` that logs
its argv. Nothing leaves ``tmp_path``: PATH is a farm of the few tools the
snippet needs and the environment is built from scratch.
"""

import copy
import json
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ("git", "mv", "rm", "bash", "zsh")
_NO_ZSH = pytest.mark.skipif(shutil.which("zsh") is None, reason="no zsh")
_SHELLS = ["bash", pytest.param("zsh", marks=_NO_ZSH)]
_URL = "ssh://git@forge.invalid:222/o/agent-kit.git"
_UPDATE = ["plugin", "marketplace", "update", "agent-kit"]
_LIST = ["plugin", "list"]
_FAKE = f"""\
#!{sys.executable}
import json, os, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if args == {_UPDATE!r}:
    if os.environ.get("FAKE_UPDATE") == "fail":
        sys.exit(1)
    known = Path.home() / ".claude/plugins/known_marketplaces.json"
    loc = json.loads(known.read_text())["agent-kit"]["installLocation"]
    branch = os.environ.get("FAKE_BRANCH", "release")
    subprocess.run(["git", "init", "-q", "-b", branch, loc], check=True)
elif args == {_LIST!r}:
    print("agent-kit@agent-kit")
"""


def _snippet() -> str:
    lines = (_ROOT / "README.md").read_text().splitlines()
    start = lines.index("## Installing")
    first = next(
        i
        for i in range(start, len(lines))
        if lines[i].strip() == "```sh"
        and "known_marketplaces.json" in "\n".join(lines[i : i + 8])
    )
    body = lines[first + 1 :]
    text = textwrap.dedent("\n".join(body[: body.index("```")]))
    assert "known_marketplaces.json" in text, "extracted the wrong block"
    return text


_SNIPPET = _snippet()


def _ref(entry: dict) -> dict:
    entry["source"]["ref"] = "release"
    return entry


class _Case:
    def __init__(self, tmp_path: Path):
        farm = tmp_path / "bin"
        farm.mkdir()
        for name, found in {n: shutil.which(n) for n in _TOOLS}.items():
            if found:
                (farm / name).symlink_to(found)
            elif name != "zsh":
                pytest.fail(f"the snippet's tool is missing: {name}")
        (farm / "python3").symlink_to(sys.executable)
        (farm / "claude").write_text(_FAKE)
        (farm / "claude").chmod(0o755)
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        self.log = tmp_path / "claude.log"
        self.env = {
            "PATH": str(farm),
            "HOME": str(self.home),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(tmp_path / "gitconfig"),
            "GIT_CEILING_DIRECTORIES": str(tmp_path),
            "LC_ALL": "C",
            "FAKE_LOG": str(self.log),
        }
        self.settings = self.home / ".claude/settings.json"
        self.known = self.home / ".claude/plugins/known_marketplaces.json"
        self.loc = self.home / ".claude/plugins/marketplaces/agent-kit"
        self.known.parent.mkdir(parents=True)
        source = {"source": "git", "url": _URL}
        self.settings_data = {
            "extraKnownMarketplaces": {"agent-kit": {"source": dict(source)}},
            "enabledPlugins": {"agent-kit@agent-kit": True},
            "greeting": "Grüße",
        }
        self.known_data = {
            "other": {
                "source": {"source": "github", "repo": "o/other"},
                "installLocation": str(self.home / "other"),
            },
            "agent-kit": {
                "source": dict(source),
                "installLocation": str(self.loc),
                "autoUpdate": True,
            },
        }
        self.write()
        self.clone("main")

    def write(self):
        self.settings.write_text(
            json.dumps(self.settings_data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        self.known.write_text(json.dumps(self.known_data, indent=2))

    def clone(self, branch: str):
        subprocess.run(
            ["git", "init", "-q", "-b", branch, str(self.loc)],
            env=self.env,
            check=True,
        )
        (self.loc / "marker").write_text("old clone\n")

    def set_refs(self, settings=True, known=True):
        if settings:
            _ref(self.settings_data["extraKnownMarketplaces"]["agent-kit"])
        if known:
            _ref(self.known_data["agent-kit"])
        self.write()

    def run(self, shell: str, **extra):
        return subprocess.run(
            [*(["zsh", "-f"] if shell == "zsh" else ["bash"]), "-c", _SNIPPET],
            cwd=self.tmp,
            env={**self.env, **extra},
            capture_output=True,
            check=False,
            text=True,
            timeout=60,
        )

    def calls(self) -> list[list[str]]:
        text = self.log.read_text() if self.log.exists() else ""
        return [json.loads(line) for line in text.splitlines()]

    def branch(self) -> str:
        return subprocess.run(
            ["git", "-C", str(self.loc), "branch", "--show-current"],
            env=self.env,
            capture_output=True,
            check=True,
            text=True,
        ).stdout.strip()

    def assert_refs_written(self):
        raw = self.settings.read_text(encoding="utf-8")
        assert "Grüße" in raw
        want_settings = copy.deepcopy(self.settings_data)
        _ref(want_settings["extraKnownMarketplaces"]["agent-kit"])
        want_known = copy.deepcopy(self.known_data)
        _ref(want_known["agent-kit"])
        assert json.loads(raw) == want_settings
        assert json.loads(self.known.read_text()) == want_known
        assert not Path(f"{self.loc}.main").exists()

    def assert_repaired(self, done):
        assert done.returncode == 0, done.stderr
        self.assert_refs_written()
        assert self.branch() == "release"
        assert not (self.loc / "marker").exists()
        assert self.calls() == [_UPDATE, _LIST]

    def assert_restored(self, done):
        assert done.returncode == 0, done.stderr
        self.assert_refs_written()
        assert (self.loc / "marker").read_text() == "old clone\n"
        assert self.branch() == "main"


@pytest.fixture
def case(tmp_path):
    return _Case(tmp_path)


@pytest.mark.parametrize("shell", _SHELLS)
def test_repairs(case, shell):
    case.assert_repaired(case.run(shell))


@pytest.mark.parametrize("shell", _SHELLS)
def test_repairs_settings_only_ref(case, shell):
    case.set_refs(known=False)
    case.assert_repaired(case.run(shell))


@pytest.mark.parametrize("shell", _SHELLS)
def test_already_repaired(case, shell):
    shutil.rmtree(case.loc)
    case.clone("release")
    case.set_refs()
    done = case.run(shell)
    assert done.returncode == 0, done.stderr
    assert case.calls() == [_LIST]
    assert (case.loc / "marker").exists()
    assert case.branch() == "release"


@pytest.mark.parametrize("shell", _SHELLS)
def test_update_fails(case, shell):
    case.assert_restored(case.run(shell, FAKE_UPDATE="fail"))


@pytest.mark.parametrize("shell", _SHELLS)
def test_update_leaves_another_branch(case, shell):
    case.assert_restored(case.run(shell, FAKE_BRANCH="main"))


@pytest.mark.parametrize("shell", _SHELLS)
def test_no_known_entry(case, shell):
    del case.known_data["agent-kit"]
    case.write()
    before = case.settings.read_bytes()
    case.run(shell)
    assert case.settings.read_bytes() == before
    assert _UPDATE not in case.calls()
