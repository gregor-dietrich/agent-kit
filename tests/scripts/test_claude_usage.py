"""Behavioral pin for ``scripts/claude-usage.sh`` (the cost report's reader).

Black box: the real wrapper, run against a config directory under
``tmp_path`` holding logs these helpers build. What it sums, what it refuses
(a log is read whole or not at all, never a partial sum) and what it never
prints are what keep a cost report from under-counting in silence. Rows carry
made-up ids and model names; the recorded fixtures are reduced cuts of real
logs, with no content, path or identifier left in them.
"""

import ast
import json
import os
import re
import shutil
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _ROOT / "scripts" / "claude-usage.sh"
_FIXTURES = Path(__file__).parent / "fixtures"
_SUBAGENT_FIXTURE = "claude_subagent_2.1.337.jsonl"
_SESSION_FIXTURE = "claude_session_2.1.337.jsonl"
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,99}")

_USAGE_LINE = "claude-usage: usage: claude-usage.sh <agent-id>...\n"
_KEYS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)
_HEADER = (
    "| dispatch | kind | model | calls | input | cache write | cache read "
    "| output |\n| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |\n"
)
_ZERO = (0, 0, 0, 0, 0)
_DEL = object()


# --- building logs and expected output ----------------------------------------


def _counts(values: Sequence[int]) -> dict[str, int]:
    return dict(zip(_KEYS, values, strict=True))


def _usage(
    *parts: Sequence[int],
    advisors: Sequence[tuple[str, Sequence[int]]] = (),
) -> dict[str, Any]:
    """A ``message.usage``: one ``message`` entry per part, then advisors.

    The top-level counts are the parts' sum, as the client logs them.
    """
    return {
        **_counts([sum(c) for c in zip(*parts, strict=True)]),
        "service_tier": "standard",
        "iterations": [
            *({"type": "message", **_counts(p)} for p in parts),
            *(
                {"type": "advisor_message", "model": m, **_counts(c)}
                for m, c in advisors
            ),
        ],
    }


def _row(
    call_id: str = "m1",
    model: str = "model-a",
    usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "type": "assistant",
        "isSidechain": False,
        "message": {
            "id": call_id,
            "model": model,
            "usage": _usage((1, 2, 3, 4)) if usage is None else usage,
        },
    }


_USER = {"type": "user", "message": {"content": "hello"}}
_SYNTHETIC = _row(
    "syn",
    "<synthetic>",
    {**_counts([0] * 4), "iterations": None, "speed": None},
)


def _cells(*values: int) -> str:
    return " | ".join(f"{v:,}" for v in values)


def _line(label: str, kind: str, model: str, *values: int) -> str:
    return f"| {label} | {kind} | {model} | {_cells(*values)} |\n"


def _unavailable(label: str) -> str:
    return f"| {label} | unavailable | - | - | - | - | - | - |\n"


def _table(*rows: str) -> str:
    return _HEADER + "".join(rows)


def _edit(*path: str | int, value: object) -> Callable[[dict[str, Any]], None]:
    """A mutation of a ``message``: set (or ``_DEL``) the value at *path*."""

    def mutate(message: dict[str, Any]) -> None:
        target = message
        for key in path[:-1]:
            target = target[key]
        if value is _DEL:
            del target[path[-1]]
        else:
            target[path[-1]] = value

    return mutate


class Config:
    """A Claude Code config dir under a temporary path, and the script run."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def write(
        self,
        path: Path,
        lines: Sequence[object],
        final_newline: bool = True,
    ) -> Path:
        path.parent.mkdir(parents=True, exist_ok=True)
        text = "\n".join(
            line if isinstance(line, str) else json.dumps(line)
            for line in lines
        )
        path.write_text(text + "\n" * final_newline, encoding="utf-8")
        return path

    def dispatch(
        self,
        agent_id: str,
        lines: Sequence[object] = (_USER,),
        slug: str = "-p",
        session: str = "s0",
    ) -> Path:
        return self.write(
            self.root
            / "projects"
            / slug
            / session
            / "subagents"
            / f"agent-{agent_id}.jsonl",
            lines,
        )

    def steering(
        self,
        lines: Sequence[object] = (_USER,),
        slug: str = "-p",
        session: str = "s0",
    ) -> Path:
        return self.write(
            self.root / "projects" / slug / f"{session}.jsonl", lines
        )

    def run(
        self,
        *ids: str,
        env: dict[str, str | None] | None = None,
        python: Path | None = None,
        script: Path = _SCRIPT,
        bare: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        """The wrapper under bash; *env* values of None are unset.

        *python* is a directory whose ``python3`` goes first on PATH;
        *script* is the wrapper to run; *bare* leaves the ambient
        ``COVERAGE_*`` and ``PYTHON*`` variables out of the environment.
        """
        full: dict[str, str | None] = {
            **{
                k: v
                for k, v in os.environ.items()
                if not (bare and k.startswith(("COVERAGE_", "PYTHON")))
            },
            "CLAUDE_CONFIG_DIR": str(self.root),
            **(env or {}),
        }
        if python is not None:
            full["PATH"] = f"{python}{os.pathsep}{os.environ['PATH']}"
        return subprocess.run(
            ["bash", str(script), *ids],
            cwd=self.root,
            env={k: v for k, v in full.items() if v is not None},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )


@pytest.fixture
def config(tmp_path: Path) -> Config:
    (tmp_path / "config" / "projects").mkdir(parents=True)
    return Config(tmp_path / "config")


def _ok(result: subprocess.CompletedProcess[str], table: str) -> None:
    assert (result.returncode, result.stdout, result.stderr) == (0, table, "")


# --- sums ---------------------------------------------------------------------


def test_a_call_over_three_rows_counts_once(config: Config) -> None:
    whole = _usage((4, 8, 12, 16), (6, 12, 18, 24))
    config.dispatch(
        "a1",
        [
            _USER,
            _row("m1", usage=whole),
            _row("m1", usage=whole),
            _row("m1", usage=whole),
            _row("m2", usage=_usage((1, 1, 1, 1))),
            {"type": "attachment"},
        ],
    )
    config.steering()
    _ok(
        config.run("a1"),
        _table(
            _line("a1", "own", "model-a", 2, 11, 21, 31, 41),
            _line("steering", "advisor", "-", *_ZERO),
            _line("total", "own", "model-a", 2, 11, 21, 31, 41),
            _line("total", "advisor", "-", *_ZERO),
        ),
    )


def test_two_own_models_get_a_row_each_sorted_by_model(config: Config) -> None:
    config.dispatch(
        "a1",
        [
            _row("m1", "model-b", _usage((5, 5, 5, 5))),
            _row("m2", "model-a", _usage((1, 2, 3, 4))),
            _row("m3", "model-b", _usage((1, 1, 1, 1))),
        ],
    )
    config.steering()
    _ok(
        config.run("a1"),
        _table(
            _line("a1", "own", "model-a", 1, 1, 2, 3, 4),
            _line("a1", "own", "model-b", 2, 6, 6, 6, 6),
            _line("steering", "advisor", "-", *_ZERO),
            _line("total", "own", "model-a", 1, 1, 2, 3, 4),
            _line("total", "own", "model-b", 2, 6, 6, 6, 6),
            _line("total", "advisor", "-", *_ZERO),
        ),
    )


def test_advisor_tokens_stay_out_of_own_and_get_a_row_per_call(
    config: Config,
) -> None:
    config.dispatch(
        "a1",
        [
            _row(
                "m1",
                usage=_usage(
                    (3, 3, 3, 3),
                    (2, 3, 4, 5),
                    advisors=[
                        ("adv-x", (100, 0, 0, 50)),
                        ("adv-y", (200, 0, 0, 60)),
                    ],
                ),
            ),
            _row(
                "m2",
                usage=_usage((1, 1, 1, 1), advisors=[("adv-x", (10, 0, 0, 5))]),
            ),
        ],
    )
    config.steering()
    _ok(
        config.run("a1"),
        _table(
            _line("a1", "own", "model-a", 2, 6, 7, 8, 9),
            _line("a1", "advisor", "adv-x", 1, 100, 0, 0, 50),
            _line("a1", "advisor", "adv-y", 1, 200, 0, 0, 60),
            _line("a1", "advisor", "adv-x", 1, 10, 0, 0, 5),
            _line("steering", "advisor", "-", *_ZERO),
            _line("total", "own", "model-a", 2, 6, 7, 8, 9),
            _line("total", "advisor", "-", *_ZERO),
            _line("total", "advisor", "adv-x", 2, 110, 0, 0, 55),
            _line("total", "advisor", "adv-y", 1, 200, 0, 0, 60),
        ),
    )


def test_a_log_with_no_call_prints_a_zero_own_row(config: Config) -> None:
    config.dispatch("a1", [_USER, {"type": "attachment"}])
    config.steering()
    _ok(
        config.run("a1"),
        _table(
            _line("a1", "own", "-", *_ZERO),
            _line("steering", "advisor", "-", *_ZERO),
            _line("total", "own", "-", *_ZERO),
            _line("total", "advisor", "-", *_ZERO),
        ),
    )


def test_the_steering_loop_reports_advisor_calls_per_model_only(
    config: Config,
) -> None:
    config.dispatch("a1")
    config.steering(
        [
            _USER,
            _SYNTHETIC,
            *[
                _row(
                    "m1",
                    "model-s",
                    _usage(
                        (9, 9, 9, 9),
                        advisors=[
                            ("adv-y", (7, 0, 0, 3)),
                            ("adv-x", (1, 0, 0, 2)),
                        ],
                    ),
                )
            ]
            * 2,
            _SYNTHETIC,
            {"type": "last-prompt"},
            _row(
                "m2",
                "model-s",
                _usage((9, 9, 9, 9), advisors=[("adv-y", (3, 0, 0, 1))]),
            ),
        ]
    )
    _ok(
        config.run("a1"),
        _table(
            _line("a1", "own", "-", *_ZERO),
            _line("steering", "advisor", "adv-x", 1, 1, 0, 0, 2),
            _line("steering", "advisor", "adv-y", 2, 10, 0, 0, 4),
            _line("total", "own", "-", *_ZERO),
            _line("total", "advisor", "adv-x", 1, 1, 0, 0, 2),
            _line("total", "advisor", "adv-y", 2, 10, 0, 0, 4),
        ),
    )


def test_totals_add_up_across_dispatches_and_follow_argument_order(
    config: Config,
) -> None:
    config.dispatch(
        "a2",
        [
            _row("m1", "model-a", _usage((10, 20, 30, 40))),
            _row("m2", "model-b", _usage((5, 5, 5, 5))),
        ],
    )
    config.dispatch("a1", [_row("m1", "model-a", _usage((1, 2, 3, 4)))])
    config.steering()
    _ok(
        config.run("a2", "a1"),
        _table(
            _line("a2", "own", "model-a", 1, 10, 20, 30, 40),
            _line("a2", "own", "model-b", 1, 5, 5, 5, 5),
            _line("a1", "own", "model-a", 1, 1, 2, 3, 4),
            _line("steering", "advisor", "-", *_ZERO),
            _line("total", "own", "model-a", 2, 11, 22, 33, 44),
            _line("total", "own", "model-b", 1, 5, 5, 5, 5),
            _line("total", "advisor", "-", *_ZERO),
        ),
    )


def test_blank_lines_are_skipped_but_counted_in_line_numbers(
    config: Config,
) -> None:
    config.dispatch("a1", ["", json.dumps(_row()), "  ", "{broken"])
    config.steering()
    result = config.run("a1")
    assert result.stderr == (
        "claude-usage: a1: line is not a JSON object, line 4\n"
        "totals cover 0 of 1 dispatches\n"
    )


# --- refusals -----------------------------------------------------------------


def _bad(
    mutate: Callable[[dict[str, Any]], None],
    advisors: bool = False,
    call_id: str = "m3",
) -> dict[str, Any]:
    row = _row(
        call_id,
        usage=_usage(
            (1, 2, 3, 4),
            advisors=[("adv-x", (5, 6, 7, 8))] if advisors else (),
        ),
    )
    mutate(row["message"])
    return row


def _usage_edit(key: str, value: object) -> Callable[[dict[str, Any]], None]:
    return _edit("usage", key, value=value)


def _entry_edit(
    index: int, key: str, value: object
) -> Callable[[dict[str, Any]], None]:
    return _edit("usage", "iterations", index, key, value=value)


# (reason, the bad third line); the log is a user row, the good call m2 and
# this line, so the line number is always 3.
_REFUSALS: list[tuple[str, object]] = [
    # rule 1
    ("line is not a JSON object", "{not json"),
    ("line is not a JSON object", json.dumps(_row("m3"))[:-5]),
    ("line is not a JSON object", "[1, 2]"),
    ("line is not a JSON object", "42"),
    ("line is not a JSON object", "null"),
    ("line is not a JSON object", "[" * 100000),
    # rule 2
    (
        "non-assistant row with usage",
        {"type": "user", "message": {"usage": {}}},
    ),
    ("non-assistant row with usage", {"message": {"usage": None}}),
    # rule 3
    (
        "synthetic row with usage",
        _row("syn", "<synthetic>", _usage((0, 0, 0, 1))),
    ),
    (
        "synthetic row with usage",
        _row(
            "syn",
            "<synthetic>",
            {**_counts([0] * 4), "iterations": None, "input_tokens": None},
        ),
    ),
    ("synthetic row with usage", _row("syn", "<synthetic>", {})),
    # zero counts are not enough: an `iterations` that is not null is refused
    (
        "synthetic row with usage",
        _row(
            "syn",
            "<synthetic>",
            _usage((0, 0, 0, 0), advisors=[("adv-x", (0, 0, 0, 0))]),
        ),
    ),
    ("synthetic row with usage", _row("syn", "<synthetic>", _usage((0,) * 4))),
    # rule 4
    ("assistant row without message", {"type": "assistant"}),
    ("assistant row without message", {"type": "assistant", "message": []}),
    ("bad message id", _bad(_edit("id", value=_DEL))),
    ("bad message id", _bad(_edit("id", value=""))),
    ("bad message id", _bad(_edit("id", value=7))),
    ("bad model", _bad(_edit("model", value=_DEL))),
    ("bad model", _bad(_edit("model", value=None))),
    ("bad model", _bad(_edit("model", value=""))),
    ("bad model", _bad(_edit("model", value="-x"))),
    ("bad model", _bad(_edit("model", value="a b"))),
    ("bad model", _bad(_edit("model", value="a\n"))),
    ("bad model", _bad(_edit("model", value="é"))),
    ("bad model", _bad(_edit("model", value="m" * 101))),
    ("bad token counts", _bad(_edit("usage", value=None))),
    ("bad token counts", _bad(_usage_edit("input_tokens", _DEL))),
    ("bad token counts", _bad(_usage_edit("input_tokens", 1.0))),
    ("bad token counts", _bad(_usage_edit("input_tokens", True))),
    ("bad token counts", _bad(_usage_edit("output_tokens", -1))),
    ("bad token counts", _bad(_usage_edit("output_tokens", "4"))),
    ("bad token counts", _bad(_usage_edit("cache_read_input_tokens", None))),
    # rule 5
    ("bad iterations", _bad(_usage_edit("iterations", _DEL))),
    ("bad iterations", _bad(_usage_edit("iterations", None))),
    ("bad iterations", _bad(_usage_edit("iterations", []))),
    ("bad iterations", _bad(_usage_edit("iterations", {}))),
    ("bad iteration entry", _bad(_entry_edit(0, "type", "other"))),
    ("bad iteration entry", _bad(_entry_edit(0, "type", _DEL))),
    ("bad iteration entry", _bad(_entry_edit(0, "type", ["message"]))),
    ("bad iteration entry", _bad(_entry_edit(0, "input_tokens", -1))),
    ("bad iteration entry", _bad(_entry_edit(0, "input_tokens", _DEL))),
    ("bad iteration entry", _bad(_entry_edit(0, "output_tokens", 4.0))),
    ("bad iteration entry", _bad(_usage_edit("iterations", [5]))),
    (
        "bad iteration entry",
        _bad(_entry_edit(1, "output_tokens", True), advisors=True),
    ),
    ("bad advisor model", _bad(_entry_edit(1, "model", _DEL), advisors=True)),
    (
        "bad advisor model",
        _bad(_entry_edit(1, "model", "bad model!"), advisors=True),
    ),
    ("bad advisor model", _bad(_entry_edit(1, "model", 5), advisors=True)),
    # rule 6
    ("iterations do not add up", _bad(_usage_edit("input_tokens", 99))),
    (
        "iterations do not add up",
        _bad(_usage_edit("cache_read_input_tokens", 0), advisors=True),
    ),
    # a message entry's tokens added to the top level and an advisor's too
    (
        "iterations do not add up",
        _bad(_usage_edit("input_tokens", 1 + 5), advisors=True),
    ),
    # rule 7
    ("message id with other rows", _row("m2", usage=_usage((9, 9, 9, 9)))),
    ("message id with other rows", _row("m2", model="model-b")),
]


@pytest.mark.parametrize(("reason", "bad"), _REFUSALS)
def test_a_log_that_breaks_a_rule_is_unavailable_and_the_rest_is_printed(
    config: Config, reason: str, bad: object
) -> None:
    config.dispatch("a1", [_row("m1", usage=_usage((10, 20, 30, 40)))])
    config.dispatch("a2", [_USER, _row("m2"), bad])
    config.steering()
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stdout == _table(
        _line("a1", "own", "model-a", 1, 10, 20, 30, 40),
        _unavailable("a2"),
        _line("steering", "advisor", "-", *_ZERO),
        _line("total", "own", "model-a", 1, 10, 20, 30, 40),
        _line("total", "advisor", "-", *_ZERO),
    )
    assert result.stderr == (
        f"claude-usage: a2: {reason}, line 3\ntotals cover 1 of 2 dispatches\n"
    )


def test_a_truncated_last_line_without_a_newline_is_refused(
    config: Config,
) -> None:
    config.dispatch("a1")
    config.write(
        config.root / "projects/-p/s0/subagents/agent-a2.jsonl",
        [_USER, json.dumps(_row("m1"))[:20]],
        final_newline=False,
    )
    config.steering()
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stderr == (
        "claude-usage: a2: line is not a JSON object, line 2\n"
        "totals cover 1 of 2 dispatches\n"
    )


def test_an_undecodable_log_is_unreadable(config: Config) -> None:
    config.dispatch("a1")
    log = config.dispatch("a2")
    log.write_bytes(b'{"type": "user"}\n\xff\xfe\n')
    config.steering()
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stdout.splitlines()[3] == _unavailable("a2").strip()
    assert result.stderr == (
        "claude-usage: a2: log unreadable\ntotals cover 1 of 2 dispatches\n"
    )


def test_a_log_that_is_a_directory_is_unreadable(config: Config) -> None:
    config.dispatch("a1")
    (config.root / "projects/-p/s0/subagents/agent-a2.jsonl").mkdir()
    config.steering()
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stderr == (
        "claude-usage: a2: log unreadable\ntotals cover 1 of 2 dispatches\n"
    )


def _fifo(path: Path) -> None:
    os.mkfifo(path)


def _device(path: Path) -> None:
    path.symlink_to("/dev/null")


@pytest.mark.parametrize("make", [_fifo, _device], ids=["fifo", "device"])
def test_a_log_that_is_not_a_regular_file_is_refused_unopened(
    config: Config, make: Callable[[Path], None]
) -> None:
    # Opened, a FIFO hangs the script (the run's own timeout would fail the
    # case) and /dev/zero exhausts its memory. The device here is /dev/null,
    # which costs nothing: read, it is an empty log and exit 0.
    config.dispatch("a1")
    log = config.root / "projects/-p/s0/subagents/agent-a2.jsonl"
    make(log)
    config.steering()
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stderr == (
        "claude-usage: a2: log unreadable\ntotals cover 1 of 2 dispatches\n"
    )


def test_a_bad_steering_log_is_unavailable_and_dispatches_still_print(
    config: Config,
) -> None:
    config.dispatch("a1", [_row("m1", usage=_usage((10, 20, 30, 40)))])
    config.steering([_USER, _bad(_edit("model", value="no good"))])
    result = config.run("a1")
    assert result.returncode == 3
    assert result.stdout == _table(
        _line("a1", "own", "model-a", 1, 10, 20, 30, 40),
        _unavailable("steering"),
        _line("total", "own", "model-a", 1, 10, 20, 30, 40),
    )
    assert result.stderr == (
        "claude-usage: steering: bad model, line 2\n"
        "totals cover 1 of 1 dispatches\n"
    )


def test_a_cut_off_call_without_iterations_is_refused_not_under_counted(
    config: Config,
) -> None:
    # The shape measured in the client's logs: a streamed first snapshot that
    # never got its final counts: non-zero counts, no iterations key.
    cut = _row("m2")
    del cut["message"]["usage"]["iterations"]
    config.dispatch("a1", [_row("m1"), cut])
    config.steering()
    result = config.run("a1")
    assert result.returncode == 3
    assert "claude-usage: a1: bad iterations, line 2\n" in result.stderr
    assert _unavailable("a1") in result.stdout


# --- nothing from a log is echoed ---------------------------------------------

_SECRET = "SECRET-TEXT-9f3"  # noqa: S105 - made-up, looked for


def _injected() -> list[tuple[str, list[object]]]:
    """Logs carrying _SECRET where something might be printed."""
    return [
        ("model", [_bad(_edit("model", value=f"model; echo {_SECRET}"))]),
        (
            "entry type",
            [_bad(_entry_edit(0, "type", _SECRET))],
        ),
        (
            "advisor model",
            [_bad(_entry_edit(1, "model", f"x {_SECRET}"), advisors=True)],
        ),
        ("not json", [f"{_SECRET} {{"]),
        ("not an object", [json.dumps([_SECRET])]),
        ("message id", [_row(_SECRET)]),
        (
            "other row",
            [{"type": "user", "message": {"usage": _SECRET}}],
        ),
        (
            "content",
            [
                {
                    **_row("m4"),
                    "cwd": _SECRET,
                    "message": {**_row("m4")["message"], "content": _SECRET},
                }
            ],
        ),
        ("extra usage key", [_bad(_usage_edit("service_tier", _SECRET))]),
    ]


@pytest.mark.parametrize(("name", "lines"), _injected())
def test_nothing_read_from_a_log_is_echoed(
    config: Config, name: str, lines: list[object]
) -> None:
    config.dispatch("a1", [_USER, *lines])
    config.steering([_USER, *lines])
    result = config.run("a1")
    assert _SECRET not in result.stdout + result.stderr, name
    assert result.returncode in (0, 3)


# --- location -----------------------------------------------------------------


def test_the_config_dir_is_claude_config_dir(
    config: Config, tmp_path: Path
) -> None:
    config.dispatch("a1")
    config.steering()
    elsewhere = Config(tmp_path / "other")
    (elsewhere.root / "projects").mkdir(parents=True)
    result = config.run(
        "a1", env={"CLAUDE_CONFIG_DIR": str(elsewhere.root), "HOME": "/nowhere"}
    )
    assert result.returncode == 3
    assert result.stderr.startswith("claude-usage: a1: no log\n")
    elsewhere.dispatch("a1")
    elsewhere.steering()
    assert elsewhere.run("a1").returncode == 0


@pytest.mark.parametrize("unset", [None, ""])
def test_the_config_dir_defaults_to_dot_claude_under_home(
    config: Config, tmp_path: Path, unset: str | None
) -> None:
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    default = Config(home / ".claude")
    default.dispatch("a1", [_row("m1", usage=_usage((1, 2, 3, 4)))])
    default.steering()
    result = config.run(
        "a1", env={"CLAUDE_CONFIG_DIR": unset, "HOME": str(home)}
    )
    _ok(
        result,
        _table(
            _line("a1", "own", "model-a", 1, 1, 2, 3, 4),
            _line("steering", "advisor", "-", *_ZERO),
            _line("total", "own", "model-a", 1, 1, 2, 3, 4),
            _line("total", "advisor", "-", *_ZERO),
        ),
    )


def test_an_unknown_id_has_no_log_and_the_id_must_match_exactly(
    config: Config,
) -> None:
    config.dispatch("a1")
    config.dispatch("a10")
    config.steering()
    result = config.run("a1", "a")
    assert result.returncode == 3
    assert result.stdout == _table(
        _line("a1", "own", "-", *_ZERO),
        _unavailable("a"),
        _line("steering", "advisor", "-", *_ZERO),
        _line("total", "own", "-", *_ZERO),
        _line("total", "advisor", "-", *_ZERO),
    )
    assert result.stderr == (
        "claude-usage: a: no log\ntotals cover 1 of 2 dispatches\n"
    )


def test_an_id_with_several_logs_is_refused_and_not_located(
    config: Config,
) -> None:
    config.dispatch("a1")
    config.steering()
    config.dispatch("a2", slug="-q", session="s7")
    config.dispatch("a2", slug="-r", session="s8")
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stdout == _table(
        _line("a1", "own", "-", *_ZERO),
        _unavailable("a2"),
        _line("steering", "advisor", "-", *_ZERO),
        _line("total", "own", "-", *_ZERO),
        _line("total", "advisor", "-", *_ZERO),
    )
    assert result.stderr == (
        "claude-usage: a2: several logs\ntotals cover 1 of 2 dispatches\n"
    )


def test_ids_in_two_sessions_leave_the_steering_rows_unavailable(
    config: Config,
) -> None:
    config.dispatch("a1", session="s0")
    config.dispatch("a2", session="s1")
    config.steering(session="s0")
    config.steering(session="s1")
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert result.stdout == _table(
        _line("a1", "own", "-", *_ZERO),
        _line("a2", "own", "-", *_ZERO),
        _unavailable("steering"),
        _line("total", "own", "-", *_ZERO),
    )
    assert result.stderr == (
        "claude-usage: steering: dispatches in several sessions\n"
        "totals cover 2 of 2 dispatches\n"
    )


def test_ids_in_two_projects_leave_the_steering_rows_unavailable(
    config: Config,
) -> None:
    config.dispatch("a1", slug="-p")
    config.dispatch("a2", slug="-q")
    result = config.run("a1", "a2")
    assert result.returncode == 3
    assert "claude-usage: steering: dispatches in several sessions\n" in (
        result.stderr
    )


def test_a_missing_steering_log_is_no_log(config: Config) -> None:
    config.dispatch("a1")
    result = config.run("a1")
    assert result.returncode == 3
    assert result.stdout == _table(
        _line("a1", "own", "-", *_ZERO),
        _unavailable("steering"),
        _line("total", "own", "-", *_ZERO),
    )
    assert result.stderr == (
        "claude-usage: steering: no log\ntotals cover 1 of 1 dispatches\n"
    )


def test_no_located_id_leaves_no_session(config: Config) -> None:
    result = config.run("a1")
    assert result.returncode == 3
    assert result.stdout == _table(_unavailable("a1"), _unavailable("steering"))
    assert result.stderr == (
        "claude-usage: a1: no log\n"
        "claude-usage: steering: no session\n"
        "totals cover 0 of 1 dispatches\n"
    )


# --- exit 2 -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ids", "line"),
    [
        ([], _USAGE_LINE),
        (["../x"], "claude-usage: an agent id is malformed\n"),
        (["*"], "claude-usage: an agent id is malformed\n"),
        ([""], "claude-usage: an agent id is malformed\n"),
        (["a/b"], "claude-usage: an agent id is malformed\n"),
        (["a b"], "claude-usage: an agent id is malformed\n"),
        (["a.b"], "claude-usage: an agent id is malformed\n"),
        (["a\nb"], "claude-usage: an agent id is malformed\n"),
        (["é"], "claude-usage: an agent id is malformed\n"),
        (["x" * 129], "claude-usage: an agent id is malformed\n"),
        (["a1", "../x"], "claude-usage: an agent id is malformed\n"),
        (["a1", "a1"], "claude-usage: an agent id is repeated\n"),
        (["steering"], "claude-usage: an agent id is reserved\n"),
        (["total"], "claude-usage: an agent id is reserved\n"),
        (["a1", "total"], "claude-usage: an agent id is reserved\n"),
    ],
)
def test_a_call_it_cannot_start_from_exits_2_with_empty_stdout(
    config: Config, ids: list[str], line: str
) -> None:
    config.dispatch("a1")
    config.steering()
    result = config.run(*ids)
    assert (result.returncode, result.stdout, result.stderr) == (2, "", line)


def test_the_longest_id_is_accepted(config: Config) -> None:
    config.dispatch("x" * 128)
    config.steering()
    assert config.run("x" * 128).returncode == 0


@pytest.mark.parametrize("exists", [True, False], ids=["empty", "missing"])
def test_a_missing_projects_dir_exits_2(
    config: Config, tmp_path: Path, exists: bool
) -> None:
    root = tmp_path / "other"
    if exists:
        root.mkdir()
    result = config.run("a1", env={"CLAUDE_CONFIG_DIR": str(root)})
    assert (result.returncode, result.stdout, result.stderr) == (
        2,
        "",
        "claude-usage: no projects directory\n",
    )


# --- the interpreter ----------------------------------------------------------


@pytest.fixture
def good_config(config: Config) -> Config:
    config.dispatch(
        "a1",
        [
            _row(
                "m1",
                usage=_usage((1, 2, 3, 4), advisors=[("adv-x", (5, 6, 7, 8))]),
            )
        ],
    )
    config.steering()
    return config


def _good_table() -> str:
    return _table(
        _line("a1", "own", "model-a", 1, 1, 2, 3, 4),
        _line("a1", "advisor", "adv-x", 1, 5, 6, 7, 8),
        _line("steering", "advisor", "-", *_ZERO),
        _line("total", "own", "model-a", 1, 1, 2, 3, 4),
        _line("total", "advisor", "-", *_ZERO),
        _line("total", "advisor", "adv-x", 1, 5, 6, 7, 8),
    )


def test_a_hostile_python_environment_changes_nothing(
    good_config: Config, hostile: tuple[dict[str, str], Path | None]
) -> None:
    # A stdlib-named module on PYTHONPATH, a bad PYTHONHOME and a raising
    # usercustomize in the user site each break a Python started without
    # `-I` (`-E` alone leaves the user site on).
    env, prefix = hostile
    _ok(good_config.run("a1", env=env, python=prefix), _good_table())


def test_a_json_py_beside_the_script_is_never_imported(
    good_config: Config, tmp_path: Path
) -> None:
    # A script started by path has its own directory first on the path, and
    # at the 3.10 floor only `-I` takes it off: `-E`, with or without `-s`,
    # leaves it. The environment is built bare, or the case passes without
    # the flag: coverage's variable starts coverage while `site` runs, which
    # imports the stdlib json before this directory is on the path, and an
    # ambient PYTHONSAFEPATH takes the directory off by itself.
    kit = tmp_path / "kit"
    kit.mkdir()
    for name in ("claude-usage.sh", "claude_usage.py"):
        shutil.copy2(_SCRIPT.with_name(name), kit / name)
    (kit / "json.py").write_text(
        'raise RuntimeError("shadowed")\n', encoding="utf-8"
    )
    result = good_config.run("a1", script=kit / "claude-usage.sh", bare=True)
    _ok(result, _good_table())


@pytest.mark.parametrize("version", ["3.8", "3.9"])
def test_below_the_floor_it_says_so_and_exits_2(
    good_config: Config, python3_dir: Callable[[str], Path], version: str
) -> None:
    result = good_config.run("a1", python=python3_dir(version))
    assert (result.returncode, result.stdout, result.stderr) == (
        2,
        "",
        "claude-usage: needs Python 3.10 or later\n",
    )


def test_it_compiles_below_the_tested_pythons() -> None:
    # A syntax error would come before the floor's message.
    source = _SCRIPT.with_name("claude_usage.py").read_text(encoding="utf-8")
    ast.parse(source, feature_version=(3, 7))


def test_the_output_is_the_same_at_the_floor(
    good_config: Config, python3_dir: Callable[[str], Path]
) -> None:
    here = good_config.run("a1")
    floor = good_config.run("a1", python=python3_dir("3.10"))
    _ok(here, _good_table())
    assert (floor.returncode, floor.stdout, floor.stderr) == (
        here.returncode,
        here.stdout,
        here.stderr,
    )


# --- recorded logs ------------------------------------------------------------


def test_the_recorded_logs_are_accepted(config: Config) -> None:
    session = config.root / "projects" / "-p" / "s0"
    for name, target in (
        (_SUBAGENT_FIXTURE, session / "subagents/agent-a1.jsonl"),
        (_SESSION_FIXTURE, session.with_name("s0.jsonl")),
    ):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((_FIXTURES / name).read_bytes())
    result = config.run("a1")
    # Independent of the script: summed from the fixtures' unique call ids.
    own = ("claude-opus-5-5", 23, 50, 174_595, 2_610_579, 62_462)
    first = ("claude-fable-5-2", 1, 124_050, 0, 0, 14_454)
    second = ("claude-fable-5-2", 1, 168_053, 0, 0, 6_931)
    steer = ("claude-fable-5-2", 1, 103_836, 0, 0, 11_167)
    _ok(
        result,
        _table(
            _line("a1", "own", *own),
            _line("a1", "advisor", *first),
            _line("a1", "advisor", *second),
            _line("steering", "advisor", *steer),
            _line("total", "own", *own),
            _line(
                "total", "advisor", "claude-fable-5-2", 3, 395_939, 0, 0, 32_552
            ),
        ),
    )


_USAGE_STRINGS = {"standard", "global", "message", "advisor_message"}


def _leaves(obj: object) -> list[object]:
    """Every value under *obj*; a dict's keys must be plain field names."""
    if isinstance(obj, dict):
        assert all(re.fullmatch(r"[a-z0-9_]+", key) for key in obj), obj
        return [leaf for value in obj.values() for leaf in _leaves(value)]
    if isinstance(obj, list):
        return [leaf for value in obj for leaf in _leaves(value)]
    return [obj]


def _check_usage(usage: dict[str, Any]) -> None:
    entries = usage.get("iterations") or []
    for entry in entries:
        if "model" in entry:
            assert _MODEL.fullmatch(entry["model"]), entry["model"]
    bare = {
        **usage,
        "iterations": [
            {k: v for k, v in entry.items() if k != "model"}
            for entry in entries
        ],
    }
    for leaf in _leaves(bare):
        assert (
            leaf is None
            or type(leaf) in (int, bool)
            or (leaf in _USAGE_STRINGS)
        ), leaf


def test_the_recorded_logs_hold_no_identifying_text() -> None:
    names = sorted(path.name for path in _FIXTURES.glob("claude_*.jsonl"))
    assert names == sorted([_SUBAGENT_FIXTURE, _SESSION_FIXTURE])
    for name in names:
        for line in (_FIXTURES / name).read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            assert re.fullmatch(r"[a-z-]+", row["type"]), name
            if row["type"] != "assistant":
                assert set(row) == {"type"}, name
                continue
            assert set(row) == {"type", "isSidechain", "message"}, name
            assert type(row["isSidechain"]) is bool, name
            message = row["message"]
            assert set(message) == {"id", "model", "usage"}, name
            assert re.fullmatch(r"msg_\d+", message["id"]), name
            assert message["model"] == "<synthetic>" or _MODEL.fullmatch(
                message["model"]
            ), name
            _check_usage(message["usage"])


# --- wiring -------------------------------------------------------------------


def test_skill_references_executable_claude_usage_script() -> None:
    skill_md = _ROOT / "skills" / "delegation" / "SKILL.md"
    assert "<base>/../../scripts/claude-usage.sh" in skill_md.read_text(
        encoding="utf-8"
    )
    assert _SCRIPT.is_file()
    assert os.access(_SCRIPT, os.X_OK)
