"""Behavioral pin for the install check (``hooks/``).

Run in process against fake config dirs and checkouts: each deviation it
reports, its near neighbours it must leave alone, and every malformed shape
it must read as quiet. The registered command, the hostile environments and
the Python floor are pinned end to end in test_hooks_json.py.
"""

import io
import json
from pathlib import Path
from typing import Any

import pytest

import install_check as ic

_PLUGIN = "agent-kit@agent-kit"
_CODEX = json.loads(
    (Path(__file__).parent / "fixtures" / "codex_hook_payloads.json").read_text(
        encoding="utf-8"
    )
)["SessionStart"]
_REF = {"source": "git", "url": "https://example.test/agent-kit.git"}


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


def test_the_config_dir_follows_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert ic.config_dir() == tmp_path
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert ic.config_dir() == tmp_path / ".claude"


def test_a_clean_install_is_quiet(config: Path, repo: Path) -> None:
    _records(config, {"scope": "user", "version": "0.8.0"})
    _market(config, {**_REF, "ref": "release"})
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


@pytest.mark.parametrize("scope", ["project", "local"])
def test_a_project_scope_record_for_the_checkout_is_reported(
    config: Path, repo: Path, scope: str
) -> None:
    _records(
        config,
        {"scope": "user"},
        {"scope": scope, "projectPath": str(repo)},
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


@pytest.mark.parametrize(
    "enabled",
    [{_PLUGIN: False}, {_PLUGIN: "true"}, {"other@x": True}, {}, [_PLUGIN]],
)
def test_other_declarations_are_quiet(
    config: Path, repo: Path, enabled: Any
) -> None:
    _write(repo / ".claude" / "settings.json", {"enabledPlugins": enabled})
    assert not ic.declared_here(str(repo))


@pytest.mark.parametrize(
    "record",
    [
        {"scope": "user", "projectPath": "{repo}"},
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
    if isinstance(record, dict) and record.get("projectPath") == "{repo}":
        record = {**record, "projectPath": str(repo)}
    _records(config, record)
    assert not ic.recorded_here(config, str(repo))


def test_a_source_without_a_ref_is_reported(config: Path, repo: Path) -> None:
    _market(config, _REF)
    assert ic.notices(_payload(config, repo), config) == [ic.REF_NOTICE]


@pytest.mark.parametrize(
    "source",
    [
        {**_REF, "ref": "release"},
        {**_REF, "ref": "v0.8.0"},
        {**_REF, "ref": ""},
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
    _market(config, _REF)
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


def test_a_directory_where_a_file_belongs_is_quiet(
    config: Path, repo: Path
) -> None:
    (repo / ".claude" / "settings.json").mkdir(parents=True)
    assert not ic.declared_here(str(repo))


def test_a_cwd_that_is_not_a_string_checks_only_the_marketplace(
    config: Path, repo: Path
) -> None:
    _market(config, _REF)
    for cwd in (None, 3, ["x"]):
        payload = {**_payload(config, repo), "cwd": cwd}
        assert ic.notices(payload, config) == [ic.REF_NOTICE]
    assert ic.notices({**_payload(config, repo), "cwd": "a\0b"}, config) == [
        ic.REF_NOTICE
    ]


def test_a_codex_session_is_quiet(config: Path, repo: Path) -> None:
    _records(config, {"scope": "project", "projectPath": str(repo)})
    _market(config, _REF)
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
    _market(config, _REF)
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
    secret = "https://user:s3cr3t-token@example.test/agent-kit.git"
    _market(config, {"source": "git", "url": secret})
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(config))
    monkeypatch.setattr(
        "sys.stdin", io.StringIO(json.dumps(_payload(config, repo)))
    )
    ic.main()
    out = capsys.readouterr().out
    assert out == ic.REF_NOTICE + "\n"
    assert "s3cr3t" not in out


def test_main_prints_each_notice_on_its_own_line(
    config: Path,
    repo: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _records(config, {"scope": "project", "projectPath": str(repo)})
    _market(config, _REF)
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

    _market(config, _REF)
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
