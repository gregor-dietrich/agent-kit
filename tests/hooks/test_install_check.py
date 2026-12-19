"""Behavioral pin for the install check (``hooks/``).

Run in process against fake config dirs and checkouts: each deviation it
reports, its near neighbours it must leave alone, and every malformed shape
it must read as quiet. The registered command, the hostile environments and
the Python floor are pinned end to end in test_hooks_json.py.
"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import install_check as ic

try:
    import resource
except ImportError:  # no resource module on Windows
    resource = None  # type: ignore[assignment]

_PLUGIN = "agent-kit@agent-kit"
_CODEX = json.loads(
    (Path(__file__).parent / "fixtures" / "codex_hook_payloads.json").read_text(
        encoding="utf-8"
    )
)["SessionStart"]
_GIT_SOURCE = {"source": "git", "url": "https://example.test/agent-kit.git"}


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        data if isinstance(data, str) else json.dumps(data), encoding="utf-8"
    )


def _payload(config: Path, cwd: Path) -> dict[str, Any]:
    return {
        **_CODEX,
        "cwd": str(cwd),
        "transcript_path": str(config / "projects" / "-p" / "s.jsonl"),
    }


def _records(config: Path, *records: Any) -> None:
    _write(
        config / "plugins" / "installed_plugins.json",
        {"version": 2, "plugins": {_PLUGIN: list(records)}},
    )


def _market(config: Path, source: Any) -> None:
    _write(
        config / "plugins" / "known_marketplaces.json",
        {"agent-kit": {"source": source}},
    )


@pytest.fixture
def config(tmp_path: Path) -> Path:
    return tmp_path / "config"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    return path


def test_a_clean_install_is_quiet(config: Path, repo: Path) -> None:
    _records(config, {"scope": "user", "version": "0.8.0"})
    _market(config, {**_GIT_SOURCE, "ref": "release"})
    _write(repo / ".claude" / "settings.json", {"enabledPlugins": {}})
    assert ic.notices(_payload(config, repo), config) == []


def test_a_declaration_in_the_checkout_is_reported(
    config: Path, repo: Path
) -> None:
    _write(
        repo / ".claude" / "settings.json",
        {"enabledPlugins": {_PLUGIN: True}},
    )
    assert ic.notices(_payload(config, repo), config) == [ic.SCOPE_NOTICE]


def test_a_project_scope_record_for_the_directory_is_reported(
    config: Path, repo: Path
) -> None:
    _records(
        config,
        {"scope": "user"},
        {"scope": "project", "projectPath": str(repo)},
    )
    assert ic.notices(_payload(config, repo), config) == [ic.SCOPE_NOTICE]


def test_a_declaration_and_a_record_give_one_notice(
    config: Path, repo: Path
) -> None:
    _write(
        repo / ".claude" / "settings.json",
        {"enabledPlugins": {_PLUGIN: True}},
    )
    _records(config, {"scope": "project", "projectPath": str(repo)})
    assert ic.notices(_payload(config, repo), config) == [ic.SCOPE_NOTICE]


def test_a_session_in_a_subdirectory_of_the_checkout_is_quiet(
    config: Path, repo: Path
) -> None:
    # Claude Code applies neither there, so there is nothing to report.
    (repo / ".git").mkdir()
    (repo / "sub").mkdir()
    _write(
        repo / ".claude" / "settings.json",
        {"enabledPlugins": {_PLUGIN: True}},
    )
    _records(config, {"scope": "project", "projectPath": str(repo)})
    assert ic.notices(_payload(config, repo / "sub"), config) == []


@pytest.mark.parametrize(
    "enabled",
    [{_PLUGIN: False}, {_PLUGIN: "true"}, {"other@x": True}, {}, [_PLUGIN]],
)
def test_other_declarations_are_quiet(repo: Path, enabled: Any) -> None:
    _write(repo / ".claude" / "settings.json", {"enabledPlugins": enabled})
    assert not ic.declared_here(str(repo))


@pytest.mark.parametrize(
    "record",
    [
        {"scope": "user", "projectPath": "{repo}"},
        {"scope": "local", "projectPath": "{repo}"},
        {"scope": "project", "projectPath": "{parent}"},
        {"scope": "project", "projectPath": "{repo}/child"},
        {"scope": "project", "projectPath": "/elsewhere"},
        {"scope": "project"},
        {"scope": 3, "projectPath": "{repo}"},
        {"projectPath": "{repo}"},
        {"scope": "project", "projectPath": ["{repo}"]},
        "project",
        None,
    ],
)
def test_other_records_are_quiet(config: Path, repo: Path, record: Any) -> None:
    if isinstance(record, dict) and isinstance(record.get("projectPath"), str):
        path = record["projectPath"].format(repo=repo, parent=repo.parent)
        record = {**record, "projectPath": path}
    _records(config, record)
    assert not ic.recorded_here(config, str(repo))


def test_another_plugins_project_record_is_quiet(
    config: Path, repo: Path
) -> None:
    _write(
        config / "plugins" / "installed_plugins.json",
        {
            "plugins": {
                "other@x": [{"scope": "project", "projectPath": str(repo)}]
            }
        },
    )
    assert not ic.recorded_here(config, str(repo))


def test_a_source_without_a_ref_is_reported(config: Path, repo: Path) -> None:
    _market(config, _GIT_SOURCE)
    assert ic.notices(_payload(config, repo), config) == [ic.REF_NOTICE]


@pytest.mark.parametrize(
    "source",
    [
        {**_GIT_SOURCE, "ref": "release"},
        {**_GIT_SOURCE, "ref": "v0.8.0"},
        {**_GIT_SOURCE, "ref": ""},
        {"source": "github", "repo": "o/r"},
        {"source": "directory", "path": "/p"},
        {"url": "u"},
        "git",
        None,
        [],
    ],
)
def test_other_sources_are_quiet(config: Path, source: Any) -> None:
    _market(config, source)
    assert not ic.tracks_main(config)


def test_both_notices_come_scope_first(config: Path, repo: Path) -> None:
    _records(config, {"scope": "project", "projectPath": str(repo)})
    _market(config, _GIT_SOURCE)
    assert ic.notices(_payload(config, repo), config) == [
        ic.SCOPE_NOTICE,
        ic.REF_NOTICE,
    ]


_SHAPES = [
    "",
    "not json",
    "[]",
    "null",
    '"x"',
    "[" * 100000,
    '{"plugins": []}',
    '{"plugins": {"agent-kit@agent-kit": {}}}',
    '{"plugins": {"agent-kit@agent-kit": "x"}}',
    '{"enabledPlugins": "x"}',
    '{"agent-kit": []}',
    '{"agent-kit": {"source": "git"}}',
    b"\xff\xfe",
]


@pytest.mark.parametrize("shape", _SHAPES)
def test_every_malformed_file_is_quiet(
    config: Path, repo: Path, shape: Any
) -> None:
    payload = _payload(config, repo)
    for path in (
        config / "plugins" / "installed_plugins.json",
        config / "plugins" / "known_marketplaces.json",
        repo / ".claude" / "settings.json",
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(shape, bytes):
            path.write_bytes(shape)
        else:
            path.write_text(shape, encoding="utf-8")
    assert ic.notices(payload, config) == []


def test_missing_files_are_quiet(config: Path, repo: Path) -> None:
    assert ic.notices(_payload(config, repo), config) == []


def test_a_directory_where_a_file_belongs_is_quiet(repo: Path) -> None:
    (repo / ".claude" / "settings.json").mkdir(parents=True)
    assert not ic.declared_here(str(repo))


def test_a_cwd_that_is_not_a_string_checks_only_the_marketplace(
    config: Path, repo: Path
) -> None:
    _market(config, _GIT_SOURCE)
    for cwd in (None, 3, ["x"]):
        payload = {**_payload(config, repo), "cwd": cwd}
        assert ic.notices(payload, config) == [ic.REF_NOTICE]


def test_a_cwd_with_a_nul_checks_only_the_marketplace(
    config: Path, repo: Path
) -> None:
    _market(config, _GIT_SOURCE)
    payload = {**_payload(config, repo), "cwd": "a\0b"}
    assert ic.notices(payload, config) == [ic.REF_NOTICE]


def test_a_codex_session_is_quiet(config: Path, repo: Path) -> None:
    _records(config, {"scope": "project", "projectPath": str(repo)})
    _market(config, _GIT_SOURCE)
    rollout = (
        config.parent
        / ".codex"
        / "sessions"
        / "2026"
        / "12"
        / "03"
        / "rollout-2026-12-03T22-56-51-0000.jsonl"
    )
    payload = {**_CODEX, "cwd": str(repo), "transcript_path": str(rollout)}
    assert ic.notices(payload, config) == []


@pytest.mark.parametrize(
    "transcript",
    [None, "", 3, ["x"], "relative/s.jsonl", "<transcript_path>"],
)
def test_a_missing_or_odd_transcript_path_is_quiet(
    config: Path, repo: Path, transcript: Any
) -> None:
    _market(config, _GIT_SOURCE)
    payload = {**_payload(config, repo), "transcript_path": transcript}
    assert ic.notices(payload, config) == []
    del payload["transcript_path"]
    assert ic.notices(payload, config) == []


def test_the_gate_wants_a_path_strictly_under_the_config_dir(
    config: Path,
) -> None:
    inside = {"transcript_path": str(config / "projects" / "s.jsonl")}
    assert ic.in_claude_code(inside, config)
    for outside in (
        str(config),
        str(config) + "-other/s.jsonl",
        str(config / ".." / "x" / "s.jsonl"),
    ):
        assert not ic.in_claude_code({"transcript_path": outside}, config)
    dotted = {"transcript_path": str(config / "a" / ".." / "s.jsonl")}
    assert ic.in_claude_code(dotted, config)


def test_a_source_url_carrying_a_token_never_appears(
    config: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "https://user:s3cr3t-token@example.test/agent-kit.git"
    _market(config, {"source": "git", "url": url})
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps(_payload(config, repo)))
    )
    ic.main()
    out, err = capsys.readouterr()
    assert out == ic.REF_NOTICE + "\n"
    assert "s3cr3t" not in out + err


def test_main_prints_each_notice_on_its_own_line(
    config: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _records(config, {"scope": "project", "projectPath": str(repo)})
    _market(config, _GIT_SOURCE)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps(_payload(config, repo)))
    )
    ic.main()
    assert capsys.readouterr().out == f"{ic.SCOPE_NOTICE}\n{ic.REF_NOTICE}\n"


def test_main_is_quiet_without_a_home_directory(
    config: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    _market(config, _GIT_SOURCE)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(ic.Path, "home", no_home)
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps(_payload(config, repo)))
    )
    ic.main()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("stdin", ["", "not json", "[]"])
def test_main_exits_quietly_on_an_unreadable_payload(
    stdin: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(stdin))
    with pytest.raises(SystemExit) as stop:
        ic.main()
    assert stop.value.code == 0
    assert capsys.readouterr().out == ""


def test_another_ref_less_marketplace_beside_a_followed_one_is_quiet(
    config: Path,
) -> None:
    _write(
        config / "plugins" / "known_marketplaces.json",
        {
            "agent-kit": {"source": {**_GIT_SOURCE, "ref": "release"}},
            "other": {"source": _GIT_SOURCE},
        },
    )
    assert not ic.tracks_main(config)


# --- a profile's user settings are not a directory's -----------------------


def _enable(path: Path) -> None:
    _write(path / "settings.json", {"enabledPlugins": {_PLUGIN: True}})


def test_a_session_in_the_directory_holding_the_config_dir_is_quiet(
    tmp_path: Path,
) -> None:
    config = tmp_path / ".claude"
    _enable(config)
    _records(config, {"scope": "project", "projectPath": str(tmp_path)})
    assert ic.notices(_payload(config, tmp_path), config) == []


def test_a_claude_dir_symlinked_to_the_config_dir_is_quiet(
    config: Path, repo: Path
) -> None:
    _enable(config)
    _records(config, {"scope": "project", "projectPath": str(repo)})
    (repo / ".claude").symlink_to(config, target_is_directory=True)
    assert ic.notices(_payload(config, repo), config) == []


def test_a_settings_file_linked_to_the_user_settings_is_quiet(
    config: Path, repo: Path
) -> None:
    _enable(config)
    _records(config, {"scope": "project", "projectPath": str(repo)})
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").symlink_to(config / "settings.json")
    assert ic.notices(_payload(config, repo), config) == []


def test_a_session_in_home_under_another_profile_is_quiet(
    tmp_path: Path, config: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    _enable(home / ".claude")
    _records(config, {"scope": "project", "projectPath": str(home)})
    monkeypatch.setenv("HOME", str(home))
    assert ic.notices(_payload(config, home), config) == []


def test_the_active_config_needs_no_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    config = tmp_path / ".claude"
    _enable(config)
    monkeypatch.setattr(ic.Path, "home", no_home)
    assert ic.notices(_payload(config, tmp_path), config) == []


def test_settings_that_cannot_be_resolved_are_not_user_settings(
    config: Path, repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def loop(self: Path, *args: object) -> Path:
        raise RuntimeError("Symlink loop")

    _enable(repo / ".claude")
    monkeypatch.setattr(ic.Path, "resolve", loop)
    assert ic.notices(_payload(config, repo), config) == [ic.SCOPE_NOTICE]


# --- a checkout's settings file must not hang or crash the hook -------------


def _run_hook(config: Path, repo: Path) -> subprocess.CompletedProcess[str]:
    """The hook as a child under a memory cap and a timeout."""

    def cap() -> None:
        limit = 512 * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

    return subprocess.run(
        [sys.executable, "-E", "-s", str(Path(ic.__file__))],
        env={**os.environ, "CLAUDE_CONFIG_DIR": str(config)},
        input=json.dumps(_payload(config, repo)),
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
        preexec_fn=cap,
    )


@pytest.mark.skipif(
    resource is None or not hasattr(os, "mkfifo"),
    reason="needs resource and os.mkfifo",
)
@pytest.mark.parametrize("kind", ["/dev/zero", "fifo"])
def test_a_settings_file_that_is_not_a_regular_file_is_quiet(
    tmp_path: Path, config: Path, repo: Path, kind: str
) -> None:
    target = Path(kind)
    if kind == "fifo":
        target = tmp_path / "pipe"
        os.mkfifo(target)
    (repo / ".claude").mkdir()
    (repo / ".claude" / "settings.json").symlink_to(target)
    done = _run_hook(config, repo)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


# --- the marketplace clone's branch -----------------------------------------


def _clone(tmp_path: Path, head: Any) -> Path:
    where = tmp_path / "clone"
    (where / ".git").mkdir(parents=True)
    if head is not None:
        (where / ".git" / "HEAD").write_text(head, encoding="utf-8")
    return where


def _followed(config: Path, where: Any, ref: Any = "release") -> None:
    entry: dict[str, Any] = {
        "source": {**_GIT_SOURCE, "ref": ref},
        "installLocation": where,
    }
    for key in [k for k, v in entry.items() if v is None]:
        del entry[key]
    if ref is None:
        del entry["source"]["ref"]
    _write(config / "plugins" / "known_marketplaces.json", {"agent-kit": entry})


def test_a_clone_on_another_branch_than_its_ref_is_reported(
    tmp_path: Path, config: Path, repo: Path
) -> None:
    _followed(config, str(_clone(tmp_path, "ref: refs/heads/main\n")))
    assert ic.notices(_payload(config, repo), config) == [ic.OFF_REF_NOTICE]


def test_every_notice_comes_in_order(
    tmp_path: Path, config: Path, repo: Path
) -> None:
    _records(config, {"scope": "project", "projectPath": str(repo)})
    clone = str(_clone(tmp_path, "ref: refs/heads/main\n"))
    _followed(config, clone)
    assert ic.notices(_payload(config, repo), config) == [
        ic.SCOPE_NOTICE,
        ic.OFF_REF_NOTICE,
    ]
    _followed(config, clone, None)
    assert ic.notices(_payload(config, repo), config) == [
        ic.SCOPE_NOTICE,
        ic.REF_NOTICE,
    ]


@pytest.mark.parametrize(
    ("head", "ref"),
    [
        ("ref: refs/heads/release\n", "release"),
        ("0123456789abcdef0123456789abcdef01234567\n", "v0.8.0"),
        ("ref: refs/heads/main\n", None),
        ("ref: refs/heads/main\n", ""),
        ("ref: refs/heads/main\n", 3),
        (None, "release"),
        ("garbage", "release"),
        ("", "release"),
        ("ref: refs/tags/release\n", "release"),
    ],
)
def test_a_clone_that_follows_or_cannot_be_judged_is_quiet(
    tmp_path: Path, config: Path, head: Any, ref: Any
) -> None:
    _followed(config, str(_clone(tmp_path, head)), ref)
    assert not ic.off_ref(config)


@pytest.mark.parametrize("where", [None, "relative/clone", 3, ["x"]])
def test_an_odd_install_location_is_quiet(config: Path, where: Any) -> None:
    _followed(config, where)
    assert not ic.off_ref(config)


def test_a_head_that_is_a_directory_or_a_git_file_is_quiet(
    tmp_path: Path, config: Path
) -> None:
    where = _clone(tmp_path, None)
    (where / ".git" / "HEAD").mkdir()
    _followed(config, str(where))
    assert not ic.off_ref(config)
    gitfile = tmp_path / "other"
    gitfile.mkdir()
    (gitfile / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    _followed(config, str(gitfile))
    assert not ic.off_ref(config)


def test_a_non_git_source_is_never_off_its_ref(
    tmp_path: Path, config: Path
) -> None:
    where = str(_clone(tmp_path, "ref: refs/heads/main\n"))
    _write(
        config / "plugins" / "known_marketplaces.json",
        {
            "agent-kit": {
                "source": {"source": "github", "ref": "release"},
                "installLocation": where,
            }
        },
    )
    assert not ic.off_ref(config)
