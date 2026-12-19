"""Registration pins for hooks/hooks.json (Claude/Codex) and hooks.json (Agy).

A guard that is registered but cannot start has no wrapper to deny for it:
the call is refused where the registration says so (``onFailure``) and
proceeds under Antigravity. So the wiring is pinned as carefully as the
guards. The ``python3_dir`` and ``hostile`` fixtures these tests use
are shared with ``tests/scripts`` and live in ``tests/conftest.py``.
"""

import json
import os
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from bash_hook import NO_VERDICT

import hook_lib
import install_check

_ROOT = Path(__file__).resolve().parents[2]
_HOOKS: dict[str, list[dict[str, Any]]] = json.loads(
    (_ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8")
)["hooks"]
_CODEX_PAYLOADS: dict[str, Any] = json.loads(
    (_ROOT / "tests/hooks/fixtures/codex_hook_payloads.json").read_text(
        encoding="utf-8"
    )
)
_FLOOR_TEXT = f"need Python {hook_lib.FLOOR[0]}.{hook_lib.FLOOR[1]} or newer"
# Both clients expand ${CLAUDE_PLUGIN_ROOT} (Codex sets it for compatibility
# alongside its own PLUGIN_ROOT), so it is the one spelling that serves both.
_COMMAND = re.compile(r'^"\$\{CLAUDE_PLUGIN_ROOT\}/hooks/([\w.-]+)"$')

# The PreToolUse registrations' `"timeout": 5` is enough: measured on the
# development machine (8 cores), 40 runs of each guard took at most 84 ms
# idle and 568 ms with four busy processes per core. (Load on memory or disk
# was not measured.) A guard that exceeds its timeout has its call refused
# under Claude Code and Codex and let through under Antigravity, so the
# value needs a recorded reason; it stays unless a measurement says
# otherwise. (The SessionStart hooks were not measured and have no call to
# refuse.)


def _registrations() -> list[tuple[str, str, str]]:
    return [
        (event, group.get("matcher", ""), hook["command"])
        for event, groups in _HOOKS.items()
        for group in groups
        for hook in group["hooks"]
    ]


def _script(command: str) -> Path:
    match = _COMMAND.fullmatch(command)
    assert match, f"not a plugin-root hook command: {command}"
    return _ROOT / "hooks" / match.group(1)


def _registered(name: str) -> str:
    """The one registered command that runs hooks/*name*."""
    [command] = [c for _, _, c in _registrations() if _script(c).name == name]
    return command


@pytest.mark.parametrize(("event", "matcher", "command"), _registrations())
def test_every_registered_script_exists_and_is_executable(
    event: str, matcher: str, command: str
) -> None:
    script = _script(command)
    assert script.is_file(), script
    assert os.access(script, os.X_OK), f"{script} lost its exec bit"


def test_the_guards_are_wired_to_the_tools_they_guard() -> None:
    wired = {
        (event, matcher, _script(command).name)
        for event, matcher, command in _registrations()
    }
    assert wired == {
        ("SessionStart", "", "session-context.sh"),
        ("SessionStart", "", "prune-session-tmp.sh"),
        ("SessionStart", "", "install-check.sh"),
        ("PreToolUse", "Bash", "pipe-status-guard.sh"),
        ("PreToolUse", "Bash", "tea-guard.sh"),
        ("PreToolUse", "Bash", "commit-guard.sh"),
        ("PreToolUse", "Write|Edit|apply_patch", "decisions-status-guard.sh"),
    }


def test_a_guard_that_fails_or_times_out_blocks_the_call() -> None:
    # The wrapper cannot deny when it does not start, dies or outlasts the
    # timeout; then this field makes Claude Code and Codex refuse the call.
    policies = {
        _script(hook["command"]).name: hook.get("onFailure")
        for group in _HOOKS["PreToolUse"]
        for hook in group["hooks"]
    }
    assert policies == dict.fromkeys(policies, "block")


# What each Bash guard must deny, and what its prefilter hands on to Python.
_PROBE_COMMANDS = {
    "pipe-status-guard.sh": "make test | tail -5",
    "tea-guard.sh": "tea issues 1",
    "commit-guard.sh": "git commit -m 'Fixes #1'",
}


def _deny_envelope(kind: str, reason: str) -> dict[str, Any]:
    """The deny envelope hook_lib.deny() prints for *kind*'s client."""
    if kind == "agy":
        return {"decision": "deny", "reason": reason}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def _checked_reason(kind: str, out: dict[str, Any]) -> str:
    """The reason of *out*, which must be the whole deny envelope of *kind*."""
    reason: str = (
        out["reason"]
        if kind == "agy"
        else out["hookSpecificOutput"]["permissionDecisionReason"]
    )
    assert out == _deny_envelope(kind, reason), out
    return reason


def _probe(matcher: str, script: str, root: Path) -> dict[str, Any]:
    """A payload the registered guard must deny, run from *root*."""
    log = root / "docs" / "decisions.md"
    if script == "decisions-status-guard.sh":
        return {
            "cwd": str(root),
            "tool_name": "Edit",
            "tool_input": {
                "file_path": str(log),
                "old_string": "**Status:** Proposed",
                "new_string": "**Status:** Accepted",
            },
        }
    return {
        "cwd": str(root),
        "tool_name": "Bash",
        "tool_input": {"command": _PROBE_COMMANDS[script]},
    }


_GUARDS = [r for r in _registrations() if r[0] == "PreToolUse"]


def _run_guard_proc(
    command: str,
    run_cwd: Path,
    root: Path,
    payload: dict[str, Any] | str,
    path_prefix: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run *command* on *payload* (raw text as is) in a repo under *root*."""
    (root / ".git").mkdir()
    (root / "docs").mkdir()
    (root / "docs" / "decisions.md").write_text(
        "## ADR-0001 — x\n\n**Status:** Proposed\n", encoding="utf-8"
    )
    env = {**os.environ, **(extra_env or {})}
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        ["sh", "-c", command],
        cwd=run_cwd,
        env=env,
        input=payload if isinstance(payload, str) else json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def _run_guard_cmd(
    command: str,
    run_cwd: Path,
    root: Path,
    payload: dict[str, Any],
    path_prefix: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Run *command* on *payload*; return the decision the guard printed.

    The wrapper's own denial, for a guard that crashed, is not one.
    """
    result = _run_guard_proc(
        command, run_cwd, root, payload, path_prefix, extra_env
    )
    assert result.returncode == 0, result.stderr
    assert NO_VERDICT not in result.stdout, result.stderr
    return json.loads(result.stdout)


def _run_guard(
    matcher: str,
    command: str,
    root: Path,
    path_prefix: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> str:
    """Run a registered guard on its probe; return its denial's reason.

    Expanded and run through a shell the way the clients invoke it.
    *path_prefix* goes first on PATH, so its ``python3`` is the one the
    wrappers find. *extra_env* joins the environment.
    """
    raw = _run_guard_cmd(
        command,
        root,
        root,
        _probe(matcher, _script(command).name, root),
        path_prefix=path_prefix,
        extra_env={"CLAUDE_PLUGIN_ROOT": str(_ROOT), **(extra_env or {})},
    )
    return _checked_reason("claude", raw)


@pytest.mark.parametrize(("event", "matcher", "command"), _GUARDS)
def test_the_registered_command_denies_end_to_end(
    event: str, matcher: str, command: str, tmp_path: Path
) -> None:
    # A guard whose prefilter drops what it should pass on would let a call
    # through in silence, and one that cannot start would refuse every call
    # (under Antigravity, let it through) — here either fails the test.
    _run_guard(matcher, command, tmp_path)


@pytest.mark.parametrize(("event", "matcher", "command"), _GUARDS)
def test_the_registered_command_ignores_a_hostile_python_environment(
    event: str,
    matcher: str,
    command: str,
    tmp_path: Path,
    hostile: tuple[dict[str, str], Path | None],
) -> None:
    # Each case stops or hijacks a Python started without -E -s (a
    # stdlib-named module on PYTHONPATH, a bad PYTHONHOME, a raising
    # usercustomize in the user site), so the guard would give no verdict
    # and its wrapper would refuse every call. Started with -E -s, it still
    # reaches its verdict.
    env, prefix = hostile
    _run_guard(matcher, command, tmp_path, prefix, env)


@pytest.mark.parametrize("version", ["3.8", "3.9", "3.10"])
@pytest.mark.parametrize(("event", "matcher", "command"), _GUARDS)
def test_the_registered_command_holds_the_python_floor(
    event: str,
    matcher: str,
    command: str,
    version: str,
    tmp_path: Path,
    python3_dir: Callable[[str], Path],
) -> None:
    # The hooks run under whatever python3 a client finds first on PATH,
    # not under this venv's. Below the floor each must deny from hook_lib's
    # own check, which names the interpreter it found, not by crashing; at
    # the floor each must reach its own verdict, which keeps the floor
    # honest.
    reason = _run_guard(matcher, command, tmp_path, python3_dir(version))
    below = tuple(map(int, version.split("."))) < hook_lib.FLOOR
    assert (_FLOOR_TEXT in reason) == below, reason


# Run under the floor interpreter: prints every import in a ``*.py`` directly
# in argv[1] that is not 3.10's stdlib, nor (when argv[2] is "siblings") a
# sibling module. The hooks import their siblings; a script started
# ``python3 -I`` has its own directory off the path, so it cannot.
_IMPORT_CHECK = """
import ast, sys
from pathlib import Path

files = sorted(Path(sys.argv[1]).glob("*.py"))
known = sys.stdlib_module_names
if sys.argv[2] == "siblings":
    known = known | {f.stem for f in files}
for file in files:
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module] if node.module else []
        else:
            continue
        for name in names:
            if name.split(".")[0] not in known:
                print(f"{file.name}:{node.lineno}: {name.split('.')[0]}")
"""


def _unknown_imports(
    directory: Path, bin_dir: Path, siblings: bool
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            bin_dir / "python3",
            "-I",
            "-c",
            _IMPORT_CHECK,
            str(directory),
            "siblings" if siblings else "none",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("directory", "siblings"), [("hooks", True), ("scripts", False)]
)
def test_python_files_import_only_the_floors_stdlib(
    directory: str, siblings: bool, python3_dir: Callable[[str], Path]
) -> None:
    # The floor test probes one path per guard (and one run of
    # claude-usage.sh); an import inside a function on an unprobed path would
    # pass it, and the venv the tests run under has third-party packages that
    # would satisfy the import anyway. Checked against 3.10's stdlib, a
    # function-level ``tomllib`` (3.11+) shows too.
    result = _unknown_imports(_ROOT / directory, python3_dir("3.10"), siblings)
    assert (result.returncode, result.stdout) == (0, ""), result.stdout


@pytest.mark.parametrize(
    ("siblings", "expected"),
    [
        (True, ["b.py:5: tomli", "b.py:6: tomllib"]),
        (False, ["b.py:1: a", "b.py:5: tomli", "b.py:6: tomllib"]),
    ],
)
def test_the_import_check_names_what_its_mode_does_not_allow(
    siblings: bool,
    expected: list[str],
    tmp_path: Path,
    python3_dir: Callable[[str], Path],
) -> None:
    (tmp_path / "a.py").write_text("import json\n", encoding="utf-8")
    (tmp_path / "b.py").write_text(
        "import a\n\n\ndef f():\n"
        "    import tomli\n"
        "    from tomllib import loads\n",
        encoding="utf-8",
    )
    result = _unknown_imports(tmp_path, python3_dir("3.10"), siblings)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == expected


@pytest.mark.parametrize(
    "stdin_payload",
    [
        pytest.param("{}", id="empty-object"),
        pytest.param(
            json.dumps(
                {
                    "hook_event_name": "SessionStart",
                    "cwd": '/work/"conversationId',
                }
            ),
            id="claude-cwd-with-substring",
        ),
    ],
)
def test_session_context_is_injected_verbatim(
    tmp_path: Path, stdin_payload: str
) -> None:
    command = _registered("session-context.sh")
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=tmp_path,
        env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(_ROOT)},
        input=stdin_payload,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    context = (_ROOT / "hooks" / "session-context.md").read_text(
        encoding="utf-8"
    )
    assert result.stdout == context


def test_session_context_stays_small() -> None:
    # It is injected into every session in every repository the plugin is
    # installed for; anything longer belongs in a skill.
    context = (_ROOT / "hooks" / "session-context.md").read_text(
        encoding="utf-8"
    )
    assert len(context) <= 1200


_SESSION = "00000000-0000-4000-8000-00000000000{}"


def _run_pruner(
    base: Path,
    path_prefix: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> Path:
    """Run the registered pruner on a stale session and the current one.

    Returns the stale one; the current one must outlive every run. The
    registry it consults is an empty directory, not this machine's, and
    ``CLAUDE_CODE_TMPDIR`` is all that confines the sweep to *base*:
    without it this machine's real ``/tmp/claude-<uid>`` is a candidate.
    """
    root = base / f"claude-{os.getuid()}"
    root.mkdir(exist_ok=True)
    root.chmod(0o700)  # as Claude Code makes it, whatever the umask
    sessions = root / "-proj"
    for n in (0, 1):
        (sessions / _SESSION.format(n)).mkdir(parents=True, exist_ok=True)
        os.utime(sessions / _SESSION.format(n), (0, 0))
    env = {
        **os.environ,
        "CLAUDE_PLUGIN_ROOT": str(_ROOT),
        "CLAUDE_CODE_TMPDIR": str(base),
        "CLAUDE_CONFIG_DIR": str(base / "config"),
        **(extra_env or {}),
    }
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        ["sh", "-c", _registered("prune-session-tmp.sh")],
        cwd=base,
        env=env,
        input=json.dumps(
            {
                "hook_event_name": "SessionStart",
                "session_id": _SESSION.format(1),
            }
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")
    return sessions / _SESSION.format(0)


def _gone(path: Path) -> bool:
    """Whether *path* disappears within a generous wait for the child."""
    deadline = time.monotonic() + 20
    while path.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    return not path.exists()


def test_the_pruner_removes_a_stale_session_in_the_background(
    tmp_path: Path,
) -> None:
    # Smoke only: that it returns cleanly (_run_pruner) and that the
    # detached child finishes the job. What it keeps is pinned in process,
    # deterministically, in test_prune_session_tmp.py.
    assert _gone(_run_pruner(tmp_path))


def test_the_pruner_ignores_a_hostile_python_environment(
    tmp_path: Path, hostile: tuple[dict[str, str], Path | None]
) -> None:
    # Same as the guards: none of these environments may stop the pruner
    # (status 0, empty stdout, as _run_pruner checks) or keep it from
    # pruning.
    env, prefix = hostile
    assert _gone(_run_pruner(tmp_path, prefix, env))


@pytest.mark.parametrize("version", ["3.8", "3.9", "3.10"])
def test_the_pruner_holds_the_python_floor(
    version: str, tmp_path: Path, python3_dir: Callable[[str], Path]
) -> None:
    # A SessionStart hook has no call to deny: below the floor it exits
    # quietly, which _run_pruner checks (status 0, empty stdout: an import
    # crash would not give that), and it forks nothing, so the stale dir is
    # still there when the hook has exited; at the floor it prunes.
    stale = _run_pruner(tmp_path, python3_dir(version))
    below = tuple(map(int, version.split("."))) < hook_lib.FLOOR
    assert stale.is_dir() if below else _gone(stale)


# --- the install check -------------------------------------------------------


def _run_install_check(
    base: Path,
    path_prefix: Path | None = None,
    extra_env: dict[str, str] | None = None,
    transcript: Path | None = None,
    record_scope: str = "project",
    source: dict[str, Any] | None = None,
) -> str:
    """Run the registered check in a directory holding an install record.

    The config dir is a fixture whose record has *record_scope* and whose
    marketplace has *source*, by default one with no ref, so a hook that ran
    prints both notices; empty stdout is also what one that never ran
    prints, which is why callers assert the positive output where it runs.
    """
    config = base / "config"
    plugins = config / "plugins"
    plugins.mkdir(parents=True, exist_ok=True)
    repo = base / "repo"
    repo.mkdir(exist_ok=True)
    (plugins / "installed_plugins.json").write_text(
        json.dumps(
            {
                "plugins": {
                    "agent-kit@agent-kit": [
                        {"scope": record_scope, "projectPath": str(repo)}
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    (plugins / "known_marketplaces.json").write_text(
        json.dumps(
            {
                "agent-kit": {
                    "source": source
                    or {"source": "git", "url": "https://x.test"}
                }
            }
        ),
        encoding="utf-8",
    )
    env = {
        **os.environ,
        "CLAUDE_PLUGIN_ROOT": str(_ROOT),
        "CLAUDE_CONFIG_DIR": str(config),
        **(extra_env or {}),
    }
    if path_prefix is not None:
        env["PATH"] = f"{path_prefix}{os.pathsep}{env['PATH']}"
    result = subprocess.run(
        ["sh", "-c", _registered("install-check.sh")],
        cwd=base,
        env=env,
        input=json.dumps(
            {
                **_CODEX_PAYLOADS["SessionStart"],
                "cwd": str(repo),
                "transcript_path": str(
                    transcript or config / "projects" / "-p" / "s.jsonl"
                ),
            }
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == ""
    return result.stdout


_NOTICES = f"{install_check.SCOPE_NOTICE}\n{install_check.REF_NOTICE}\n"


def test_the_install_check_prints_its_notices(tmp_path: Path) -> None:
    assert _run_install_check(tmp_path) == _NOTICES


def test_the_install_check_is_quiet_on_a_clean_config(tmp_path: Path) -> None:
    clean = {"source": "git", "url": "https://x.test", "ref": "release"}
    assert _run_install_check(tmp_path, record_scope="user", source=clean) == ""


def test_the_install_check_is_quiet_under_codex(tmp_path: Path) -> None:
    rollout = (
        tmp_path
        / ".codex/sessions/2026/12/03"
        / "rollout-2026-12-03T22-56-51-0000.jsonl"
    )
    assert _run_install_check(tmp_path, transcript=rollout) == ""


def test_the_install_check_ignores_a_hostile_python_environment(
    tmp_path: Path, hostile: tuple[dict[str, str], Path | None]
) -> None:
    # The positive notices, not empty stdout: that is also what a hook that
    # never ran prints.
    env, prefix = hostile
    assert _run_install_check(tmp_path, prefix, env) == _NOTICES


@pytest.mark.parametrize("version", ["3.8", "3.9", "3.10"])
def test_the_install_check_holds_the_python_floor(
    version: str, tmp_path: Path, python3_dir: Callable[[str], Path]
) -> None:
    # Below the floor a SessionStart hook exits quietly (status 0, empty
    # stdout, as _run_install_check's status check and this assert pin); at
    # the floor it reports.
    out = _run_install_check(tmp_path, python3_dir(version))
    below = tuple(map(int, version.split("."))) < hook_lib.FLOOR
    assert out == ("" if below else _NOTICES)


# --- Antigravity root hooks.json --------------------------------------------

_AGY_HOOKS: dict[str, Any] = json.loads(
    (_ROOT / "hooks.json").read_text(encoding="utf-8")
)["agent-kit"]
_AGY_COMMAND = re.compile(r"^\./hooks/([\w.-]+)$")
_AGY_PAYLOADS: dict[str, Any] = json.loads(
    (
        _ROOT / "tests" / "hooks" / "fixtures" / "agy_hook_payloads.json"
    ).read_text(encoding="utf-8")
)


def _agy_registrations() -> list[tuple[str, str, str]]:
    assert set(_AGY_HOOKS) <= {"SessionStart", "PreToolUse"}
    out: list[tuple[str, str, str]] = []
    for handler in _AGY_HOOKS.get("SessionStart", []):
        out.append(("SessionStart", "", handler["command"]))
    for group in _AGY_HOOKS.get("PreToolUse", []):
        matcher = group.get("matcher", "")
        for handler in group["hooks"]:
            out.append(("PreToolUse", matcher, handler["command"]))
    return out


def _agy_registered(name: str) -> str:
    """The one registered Antigravity command that runs hooks/*name*."""
    [command] = [
        c for _, _, c in _agy_registrations() if _agy_script(c).name == name
    ]
    return command


def _agy_script(command: str) -> Path:
    match = _AGY_COMMAND.fullmatch(command)
    assert match, f"not a relative plugin-root hook command: {command}"
    return _ROOT / "hooks" / match.group(1)


_AGY_GUARDS = [r for r in _agy_registrations() if r[0] == "PreToolUse"]


@pytest.mark.parametrize(("event", "matcher", "command"), _agy_registrations())
def test_every_antigravity_script_exists_and_is_executable(
    event: str, matcher: str, command: str
) -> None:
    script = _agy_script(command)
    assert script.is_file(), script
    assert os.access(script, os.X_OK), f"{script} lost its exec bit"


def test_antigravity_guards_are_wired_to_the_tools_they_guard() -> None:
    wired = {
        (event, matcher, _agy_script(command).name)
        for event, matcher, command in _agy_registrations()
    }
    assert wired == {
        ("SessionStart", "", "session-context.sh"),
        ("PreToolUse", "run_command", "pipe-status-guard.sh"),
        ("PreToolUse", "run_command", "tea-guard.sh"),
        ("PreToolUse", "run_command", "commit-guard.sh"),
        (
            "PreToolUse",
            (
                "write_file|edit_file|write_to_file|replace_file_content|"
                "multi_replace_file_content|sed_file"
            ),
            "decisions-status-guard.sh",
        ),
    }
    [dsg_matcher] = [
        matcher
        for _, matcher, name in wired
        if name == "decisions-status-guard.sh"
    ]
    assert set(dsg_matcher.split("|")) == hook_lib.ANTIGRAVITY_FILE_TOOLS


def _agy_probe(script: str, root: Path) -> dict[str, Any]:
    log = root / "docs" / "decisions.md"
    if script == "decisions-status-guard.sh":
        return {
            "hookEventName": "PreToolUse",
            "conversationId": "0000",
            "cwd": str(root),
            "toolCall": {
                "name": "edit_file",
                "args": {
                    "Path": str(log),
                    "Target": "**Status:** Proposed",
                    "Replacement": "**Status:** Accepted",
                },
            },
        }
    command = _PROBE_COMMANDS[script]
    return {
        "hookEventName": "PreToolUse",
        "conversationId": "0000",
        "cwd": str(root),
        "toolCall": {
            "name": "run_command",
            "args": {"CommandLine": command},
        },
    }


def _run_agy_guard(
    command: str,
    root: Path,
    path_prefix: Path | None = None,
    extra_env: dict[str, str] | None = None,
) -> str:
    # Antigravity runs plugin hooks with cwd = <plugin-root>.
    out = _run_guard_cmd(
        command,
        _ROOT,
        root,
        _agy_probe(_agy_script(command).name, root),
        path_prefix=path_prefix,
        extra_env=extra_env,
    )
    return _checked_reason("agy", out)


@pytest.mark.parametrize(("event", "matcher", "command"), _AGY_GUARDS)
def test_antigravity_registered_command_denies_end_to_end(
    event: str, matcher: str, command: str, tmp_path: Path
) -> None:
    _run_agy_guard(command, tmp_path)


@pytest.mark.parametrize(("event", "matcher", "command"), _AGY_GUARDS)
def test_antigravity_registered_command_ignores_a_hostile_python_environment(
    event: str,
    matcher: str,
    command: str,
    tmp_path: Path,
    hostile: tuple[dict[str, str], Path | None],
) -> None:
    # Same as the Claude registrations: none of these environments may
    # break a guard.
    env, prefix = hostile
    _run_agy_guard(command, tmp_path, prefix, env)


@pytest.mark.parametrize("version", ["3.8", "3.9", "3.10"])
@pytest.mark.parametrize(("event", "matcher", "command"), _AGY_GUARDS)
def test_antigravity_registered_command_holds_the_python_floor(
    event: str,
    matcher: str,
    command: str,
    version: str,
    tmp_path: Path,
    python3_dir: Callable[[str], Path],
) -> None:
    reason = _run_agy_guard(command, tmp_path, python3_dir(version))
    below = tuple(map(int, version.split("."))) < hook_lib.FLOOR
    assert (_FLOOR_TEXT in reason) == below, reason


def test_antigravity_session_context_emits_inject_steps() -> None:
    command = _agy_registered("session-context.sh")
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=_ROOT,
        input=json.dumps(_AGY_PAYLOADS["SessionStart"]),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    context = (_ROOT / "hooks" / "session-context.md").read_text(
        encoding="utf-8"
    )
    assert payload == {
        "injectSteps": [{"systemMessage": {"systemMessage": context}}]
    }


@pytest.mark.parametrize("python", ["venv", "3.10"])
@pytest.mark.parametrize("via", ["cwd", "PYTHONPATH"])
def test_session_context_python_never_imports_a_shadowing_json_py(
    tmp_path: Path,
    via: str,
    python: str,
    python3_dir: Callable[[str], Path],
) -> None:
    # Antigravity starts plugin hooks in the plugin root, so there the
    # exposure is PYTHONPATH. The working directory matters where a client
    # starts the hook in the session's directory and its payload holds one
    # of the two marker strings the hook switches on.
    #
    # The environment is built, not inherited, or the cwd case passes
    # without the flag: coverage's variable starts coverage in the venv's
    # python3 while `site` runs, which imports the stdlib json before the
    # working directory is on the path, and an ambient PYTHONSAFEPATH
    # keeps it off by itself. -I keeps it off by isolated mode at the 3.10
    # floor and by the -P it implies from 3.11, so both run.
    marker = tmp_path / "imported"
    (tmp_path / "json.py").write_text(
        f"open({str(marker)!r}, 'w').close()\n", encoding="utf-8"
    )
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("COVERAGE_", "PYTHON"))
    }
    if python != "venv":
        env["PATH"] = os.pathsep.join([str(python3_dir(python)), env["PATH"]])
    if via == "PYTHONPATH":
        env["PYTHONPATH"] = str(tmp_path)
    result = subprocess.run(
        ["bash", str(_ROOT / "hooks" / "session-context.sh")],
        cwd=tmp_path if via == "cwd" else _ROOT,
        env=env,
        input=json.dumps(_AGY_PAYLOADS["SessionStart"]),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "injectSteps" in json.loads(result.stdout)
    assert not marker.exists()


def test_antigravity_session_start_below_floor_exits_quietly(
    python3_dir: Callable[[str], Path],
    tmp_path: Path,
) -> None:
    env = {
        **os.environ,
        "PATH": f"{python3_dir('3.9')}{os.pathsep}{os.environ['PATH']}",
        "CLAUDE_CODE_TMPDIR": str(tmp_path),
        "CLAUDE_CONFIG_DIR": str(tmp_path / "config"),
    }
    result = subprocess.run(
        [str(_ROOT / "hooks" / "prune_session_tmp.py")],
        env=env,
        input=json.dumps(
            {"hookEventName": "SessionStart", "conversationId": "0000"}
        ),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


# --- a guard that ends without a verdict -------------------------------------

# "claude" is the hooks/hooks.json registration, which Codex shares.
_REGISTERED_GUARDS = [("claude", c) for _, _, c in _GUARDS] + [
    ("agy", c) for _, _, c in _AGY_GUARDS
]


@pytest.fixture
def no_python3(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A directory to be the whole PATH: what the wrappers need, no python3."""
    path = tmp_path_factory.mktemp('no"python3\t\\')
    for tool in ("sh", "bash", "cat", "dirname"):
        found = shutil.which(tool)
        assert found, tool
        (path / tool).symlink_to(found)
    assert shutil.which("python3", path=str(path)) is None
    return path


def _script_of(kind: str, command: str) -> str:
    return (_script if kind == "claude" else _agy_script)(command).name


def _with_command(kind: str, command: str) -> dict[str, Any]:
    """The recorded Bash-tool payload of *kind*, carrying *command*."""
    if kind == "claude":
        payload = json.loads(json.dumps(_CODEX_PAYLOADS["PreToolUse:Bash"]))
        payload["tool_input"]["command"] = command
    else:
        payload = json.loads(
            json.dumps(_AGY_PAYLOADS["PreToolUse:run_command"])
        )
        payload["toolCall"]["args"]["CommandLine"] = command
    return payload


def _payloads(kind: str, script: str, root: Path) -> list[dict[str, Any]]:
    """The probe, and the recorded shapes, for one guard."""
    if script != "decisions-status-guard.sh":
        return [
            _probe("", script, root)
            if kind == "claude"
            else _agy_probe(script, root),
            _with_command(kind, _PROBE_COMMANDS[script]),
        ]
    if kind == "claude":
        return [
            _probe("", script, root),
            _CODEX_PAYLOADS["PreToolUse:apply_patch"],
        ]
    return [
        _agy_probe(script, root),
        _AGY_PAYLOADS["PreToolUse:write_file"],
        _AGY_PAYLOADS["PreToolUse:edit_file"],
    ]


def _run_registered(
    kind: str,
    command: str,
    root: Path,
    payload: dict[str, Any] | str,
    plugin: Path = _ROOT,
    path: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the registered *command* of *kind* on *payload*, in a repo at *root*.

    *plugin* is the plugin root the command expands to; *path* replaces PATH.
    """
    env = {"CLAUDE_PLUGIN_ROOT": str(plugin)}
    if path is not None:
        env["PATH"] = str(path)
    # Antigravity runs plugin hooks with cwd = <plugin-root>.
    return _run_guard_proc(
        command,
        root if kind == "claude" else plugin,
        root,
        payload,
        extra_env=env,
    )


def _deny_reason(kind: str, result: subprocess.CompletedProcess[str]) -> str:
    assert result.returncode == 0, result.stderr
    return _checked_reason(kind, json.loads(result.stdout))


def _denials(
    kind: str,
    command: str,
    tmp_path: Path,
    plugin: Path = _ROOT,
    path: Path | None = None,
) -> list[str]:
    """The reasons the wrapper denies the probe and each recorded payload."""
    reasons = []
    payloads = _payloads(kind, _script_of(kind, command), tmp_path)
    for i, payload in enumerate(payloads):
        root = tmp_path / str(i)
        root.mkdir()
        result = _run_registered(kind, command, root, payload, plugin, path)
        reasons.append(_deny_reason(kind, result))
    return reasons


# What a failing python3 prints must not reach the client beside a denial.
_FAILING_PYTHON3 = "#!/bin/sh\necho stand-in\necho stand-in >&2\nexit 1\n"
# What each python3 that gives no verdict is, and the status bash reports.
_BAD_PYTHON3 = [("missing", 127), ("not-executable", 126), ("exits-1", 1)]


@pytest.mark.parametrize(("state", "status"), _BAD_PYTHON3)
@pytest.mark.parametrize(("kind", "command"), _REGISTERED_GUARDS)
def test_a_guard_denies_when_python_gives_no_verdict(
    kind: str,
    command: str,
    state: str,
    status: int,
    tmp_path: Path,
    no_python3: Path,
) -> None:
    # No interpreter to run hook_lib, or one that fails, so bash writes the
    # envelope itself; the probe and each recorded payload shape must all be
    # refused, the reason must keep step with FLOOR, name the status, the
    # wrapper and the python3 found. The directory's name holds a quote, a
    # tab and a backslash, which must not break the envelope's JSON.
    found = "missing"
    if state != "missing":
        stand_in = no_python3 / "python3"
        stand_in.write_text(_FAILING_PYTHON3)
        stand_in.chmod(0o755 if state == "exits-1" else 0o644)
        found = re.sub(r'["\t\\]', "_", str(stand_in))
    script = _script_of(kind, command)
    for reason in _denials(kind, command, tmp_path, path=no_python3):
        assert _FLOOR_TEXT in reason, reason
        assert f"{NO_VERDICT} (exit status {status})" in reason, reason
        assert f"agent-kit's {script} ended" in reason, reason
        assert f"python3 found here: {found}." in reason, reason


@pytest.mark.parametrize(("kind", "command"), _REGISTERED_GUARDS)
def test_a_guard_that_crashes_is_denied(
    kind: str, command: str, tmp_path: Path
) -> None:
    # A bug in hook_lib raises at import under a working python3: the
    # wrapper, not the guard, must refuse the call.
    plugin = tmp_path / "plugin"
    shutil.copytree(
        _ROOT / "hooks",
        plugin / "hooks",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (plugin / "hooks" / "hook_lib.py").write_text('raise RuntimeError("bug")\n')
    for reason in _denials(kind, command, tmp_path, plugin):
        assert f"{NO_VERDICT} (exit status 1)" in reason, reason


@pytest.mark.parametrize(("kind", "command"), _REGISTERED_GUARDS)
def test_a_guard_passes_a_payload_it_cannot_read(
    kind: str, command: str, tmp_path: Path
) -> None:
    # Where Python runs, text that is no JSON passes: the guard exits 0 and
    # prints nothing. The probe words carry it past each prefilter, so it
    # does reach Python.
    script = _script_of(kind, command)
    words = _PROBE_COMMANDS.get(script, "edit")
    result = _run_registered(
        kind, command, tmp_path, f"not JSON at all: {words} and more words"
    )
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize(
    ("kind", "command"),
    [
        (k, c)
        for k, c in _REGISTERED_GUARDS
        if _script_of(k, c) != "decisions-status-guard.sh"
    ],
)
def test_a_bash_guard_is_silent_on_what_its_prefilter_drops(
    kind: str, command: str, tmp_path: Path, no_python3: Path
) -> None:
    result = _run_registered(
        kind, command, tmp_path, _with_command(kind, "ls"), path=no_python3
    )
    assert (result.returncode, result.stdout) == (0, ""), result.stderr


@pytest.mark.parametrize("kind", ["claude", "agy"])
def test_the_decisions_guard_denies_a_huge_payload_without_python3(
    kind: str, tmp_path: Path, no_python3: Path
) -> None:
    # Over Linux's 128 KiB limit for one argument: the payload must never
    # travel as one.
    command = (_registered if kind == "claude" else _agy_registered)(
        "decisions-status-guard.sh"
    )
    big = "x" * 300_000
    if kind == "claude":
        payload: dict[str, Any] = {
            "tool_name": "Write",
            "tool_input": {"file_path": "/repo/a.txt", "content": big},
        }
    else:
        payload = json.loads(json.dumps(_AGY_PAYLOADS["PreToolUse:write_file"]))
        payload["toolCall"]["args"]["Content"] = big
    result = _run_registered(kind, command, tmp_path, payload, path=no_python3)
    assert _FLOOR_TEXT in _deny_reason(kind, result)


@pytest.mark.parametrize("kind", ["claude", "agy"])
def test_the_decisions_wrapper_keeps_the_guards_verdict_on_a_huge_payload(
    kind: str, tmp_path: Path
) -> None:
    # The wrapper reads stdin through bash: over 300 KB, with a backslash
    # and a quote in it, the guard must still judge the payload itself, so a
    # refused status flip is its refusal and not the wrapper's. json.dumps
    # escapes non-ASCII, so the payload is sent raw, and both roots have an
    # `é` in their names: a wrapper that dropped or mangled those bytes would
    # miss the log, and the test would fail.
    command = (_registered if kind == "claude" else _agy_registered)(
        "decisions-status-guard.sh"
    )
    pad = '\\"' * 100_000
    path_key = "file_path" if kind == "claude" else "Path"
    results = []
    for name in ("forbidden", "harmless"):
        root = tmp_path / f"{name}é"
        root.mkdir()
        payload = _payloads(kind, "decisions-status-guard.sh", root)[0]
        args = (
            payload["tool_input"]
            if kind == "claude"
            else payload["toolCall"]["args"]
        )
        args["padding"] = pad
        if name == "harmless":
            args[path_key] = str(root / "a.txt")
        results.append(
            _run_registered(
                kind, command, root, json.dumps(payload, ensure_ascii=False)
            )
        )
    reason = _deny_reason(kind, results[0])
    assert NO_VERDICT not in reason, reason
    assert (results[1].returncode, results[1].stdout) == (0, ""), results[1]


@pytest.mark.parametrize(
    ("payload", "kind"),
    [
        ({"hookEventName": "PreToolUse"}, "agy"),
        ({"conversationId": "0"}, "agy"),
        ({"toolCall": {}}, "agy"),
        (
            {
                "tool_name": "Edit",
                "tool_input": {"old_string": "toolCall", "new_string": "x"},
            },
            "claude",
        ),
        ({"tool_name": "Write", "cwd": '/work/"conversationId'}, "claude"),
        (
            {
                "tool_name": "Edit",
                "tool_input": {"new_string": '"hookEventName"'},
            },
            "claude",
        ),
        ("not JSON at all, and still not allowed through", "claude"),
    ],
    ids=[
        "hookEventName",
        "conversationId",
        "toolCall",
        "value-is-the-word",
        "value-ends-in-the-word",
        "value-quotes-the-word",
        "not-json",
    ],
)
def test_the_envelope_follows_the_clients_keys_without_python3(
    payload: dict[str, Any] | str, kind: str, tmp_path: Path, no_python3: Path
) -> None:
    # Only a key marks Antigravity's payload; a string value can equal or
    # end in the bare word, whose delimiting quote then matches, but a value
    # is never followed by a colon. Text that is no JSON at all is denied
    # too, with the Claude/Codex envelope: bash cannot parse it.
    result = _run_registered(
        "claude",
        _registered("decisions-status-guard.sh"),
        tmp_path,
        payload,
        path=no_python3,
    )
    assert _FLOOR_TEXT in _deny_reason(kind, result)


# --- SessionStart hooks without python3 -------------------------------------


def test_the_pruner_exits_quietly_without_python3(
    tmp_path: Path, no_python3: Path
) -> None:
    stale = _run_pruner(tmp_path, extra_env={"PATH": str(no_python3)})
    assert stale.is_dir()


def test_the_install_check_exits_quietly_without_python3(
    tmp_path: Path, no_python3: Path
) -> None:
    out = _run_install_check(tmp_path, extra_env={"PATH": str(no_python3)})
    assert out == ""


@pytest.mark.parametrize(
    ("kind", "failing"), [("claude", False), ("claude", True), ("agy", False)]
)
def test_session_context_without_a_working_python3(
    kind: str, failing: bool, no_python3: Path, tmp_path: Path
) -> None:
    # Only Antigravity's envelope needs Python: the other branch still
    # prints the context verbatim, also with a python3 that fails.
    if failing:
        stand_in = no_python3 / "python3"
        stand_in.write_text(_FAILING_PYTHON3)
        stand_in.chmod(0o755)
    if kind == "claude":
        command, cwd = _registered("session-context.sh"), tmp_path
        payload = _CODEX_PAYLOADS["SessionStart"]
    else:
        command = _agy_registered("session-context.sh")
        cwd, payload = _ROOT, _AGY_PAYLOADS["SessionStart"]
    result = subprocess.run(
        ["sh", "-c", command],
        cwd=cwd,
        env={
            **os.environ,
            "CLAUDE_PLUGIN_ROOT": str(_ROOT),
            "PATH": str(no_python3),
        },
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    context = (_ROOT / "hooks" / "session-context.md").read_text(
        encoding="utf-8"
    )
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        context if kind == "claude" else "",
        "",
    )
