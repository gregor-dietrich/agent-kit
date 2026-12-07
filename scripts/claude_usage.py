"""Sum Claude Code dispatches' token usage from the session's own logs.

Usage: ``claude-usage.sh <agent-id>...``; each id matches
``[A-Za-z0-9_-]{1,128}`` and none is repeated. An agent id is what follows
``agent-`` in a subagent log's file name (the task notification's
``<task-id>``).

Where it reads: ``<config>/projects/<slug>/<session>/subagents/
agent-<id>.jsonl`` for each dispatch and ``<config>/projects/<slug>/
<session>.jsonl`` for the steering loop, whose only use is its advisor calls
(its own-model usage is not reported). ``<config>`` is ``CLAUDE_CONFIG_DIR``,
else ``~/.claude``. Nothing is written and nothing is run: stdlib only,
read-only, no network.

Output: one Markdown table on stdout, printed only after every log is read:
a row per dispatch and model run (``own``), one per advisor call a dispatch
made (``advisor``, the advisor's model), one per advisor model for the
steering loop (``steering``), then ``total`` rows per kind and model over all
of them; ``calls``, ``input``, ``cache write``, ``cache read`` and
``output`` counts with comma grouping. A dispatch whose log made no API call
prints a zero ``own`` row with model ``-``; the steering loop with no advisor
call, a zero ``advisor`` row with model ``-``.

Exit status: 0 when every log was read. 3 when at least one unit (a dispatch
or the steering loop) is ``unavailable``: the table is still printed, stderr
names each such unit and its reason (``claude-usage: <id|steering>: <reason>``
with ``, line <n>`` where a line is to blame) and a last line says how many
dispatches the totals cover. 2 for a call it cannot start from: no id, a
malformed or repeated id, or no ``<config>/projects`` directory (empty
stdout, one ``claude-usage:`` line on stderr). Anything else is a crash.

Only validated model names, integers, the caller's ids and fixed strings are
ever printed: never anything else read from a log.

The format is Claude Code's private, unversioned one, measured on Claude Code
2.1.334 to 2.1.337. A log is read whole or not at all: any row that breaks a
rule below makes that one log unavailable, never a partial sum. Each rule
guards a measured fact:

1. Every non-blank line is a JSON object (a truncated last line, a log being
   written, is refused).
2. A row whose ``type`` is not ``assistant`` is ignored, and carries no
   ``message.usage``; one that does is a shape this reader does not know.
3. The steering log holds ``<synthetic>`` rows with ``iterations`` null and
   four zero counts: skipped. With any non-zero count, refused (checked
   before rule 4, which they would fail).
4. An ``assistant`` row has a non-empty string ``message.id``, a plausible
   ``message.model`` and the four counts as non-negative integers.
5. ``message.usage.iterations`` is a non-empty list of ``message`` and
   ``advisor_message`` entries, each with the four counts; an advisor entry
   names its ``model``. A call cut off mid-stream is logged without
   ``iterations``, and its final counts never arrive (3 rows in 2 of 271
   logs measured), so that log is refused rather than under-counted.
6. The ``message`` entries add up exactly to the top-level counts (0
   mismatches in 1,307 measured rows): advisor tokens are in the entries
   only, so they are never mixed into ``own``.
7. An API call is one or more rows sharing ``message.id``, with identical
   ``model`` and ``usage`` (0 differing among 1,263 ids): counted once,
   from the first row; a row that differs is refused.

Every dispatch observed ran asynchronously and wrote its own log under
``subagents/``: an id with no such log is ``no log``, one with several is
``several logs``, and ids from different sessions leave the steering loop
``unavailable`` (``dispatches in several sessions``), since its log is the
one next to their common session directory.

Accepted risks: the format can drift, which refuses (or reads ``no log``)
rather than guesses, and the repair adds a fixture for the new version
beside the old. Calls logged outside the files read (a subagent's
compaction, a nested agent's own file) would give a low figure with no
signal; none was observed. A dispatch still running when it is read
under-counts; the caller passes only dispatches that ended.
"""

import json
import os
import re
import sys
from operator import add
from pathlib import Path

_COUNTS = (
    "input_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
    "output_tokens",
)
_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@-]{0,99}")
_SYNTHETIC = "<synthetic>"
_HEADER = (
    "| dispatch | kind | model | calls | input | cache write | cache read "
    "| output |\n| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |"
)
_NONE = (0, 0, 0, 0)

Counts = tuple[int, ...]
# A table row: dispatch, kind, model, then calls and the four counts (None
# for an unavailable unit).
Row = tuple[str, str, str, Counts | None]
# An API call a row vouches for: id, model, usage, counts, advisor calls.
Call = tuple[str, str, dict[str, object], Counts, list[tuple[str, Counts]]]


class Unavailable(Exception):
    """A unit whose tokens cannot be reported; ``reason`` is a fixed string."""

    def __init__(self, reason: str, line: int = 0) -> None:
        super().__init__(reason)
        self.reason = reason
        self.line = line


def _counts(obj: object) -> Counts | None:
    """The four counts of *obj* if all are non-negative ints, else None."""
    if not isinstance(obj, dict):
        return None
    values = tuple(obj.get(key) for key in _COUNTS)
    # `type(...) is int` leaves out bool.
    return values if all(type(v) is int and v >= 0 for v in values) else None


def _is_model(model: object) -> bool:
    return isinstance(model, str) and bool(_MODEL.fullmatch(model))


def _call(row: dict[str, object]) -> Call | None:
    """Rules 2 to 6 for one row; None for a row that is no API call.

    Raises ``Unavailable`` on a row it cannot vouch for.
    """
    message = row.get("message")
    if row.get("type") != "assistant":
        if isinstance(message, dict) and "usage" in message:
            raise Unavailable("non-assistant row with usage")
        return None
    if not isinstance(message, dict):
        raise Unavailable("assistant row without message")
    usage = message.get("usage")
    if message.get("model") == _SYNTHETIC:
        if _counts(usage) == _NONE:
            return None
        raise Unavailable("synthetic row with usage")
    call_id, model = message.get("id"), message.get("model")
    if not (isinstance(call_id, str) and call_id):
        raise Unavailable("bad message id")
    if not _is_model(model):
        raise Unavailable("bad model")
    counts = _counts(usage)
    if counts is None:
        raise Unavailable("bad token counts")
    iterations = usage.get("iterations")
    if not (isinstance(iterations, list) and iterations):
        raise Unavailable("bad iterations")
    advisors: list[tuple[str, Counts]] = []
    own = _NONE
    for entry in iterations:
        kind = entry.get("type") if isinstance(entry, dict) else None
        entry_counts = _counts(entry)
        if kind not in ("message", "advisor_message") or entry_counts is None:
            raise Unavailable("bad iteration entry")
        if kind == "message":
            own = tuple(map(add, own, entry_counts))
        elif _is_model(entry.get("model")):
            advisors.append((entry["model"], entry_counts))
        else:
            raise Unavailable("bad advisor model")
    if own != counts:
        raise Unavailable("iterations do not add up")
    return call_id, model, usage, counts, advisors


def _parse(line: str, number: int) -> Call | None:
    """Rule 1 for one line, then ``_call``; faults carry the line number."""
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        row = None
    try:
        if not isinstance(row, dict):
            raise Unavailable("line is not a JSON object")
        return _call(row)
    except Unavailable as bad:
        raise Unavailable(bad.reason, number) from None


def read_log(path: Path) -> tuple[dict[str, Counts], list[tuple[str, Counts]]]:
    """A log's own sums per model and its advisor calls, in log order.

    Each own sum is ``(calls, input, cache write, cache read, output)``.
    Raises ``Unavailable`` rather than return a partial sum.
    """
    seen: dict[str, tuple[str, dict[str, object]]] = {}
    own: dict[str, Counts] = {}
    advisors: list[tuple[str, Counts]] = []
    try:
        with open(path, encoding="utf-8") as log:
            for number, line in enumerate(log, 1):
                if not line.strip():
                    continue
                call = _parse(line, number)
                if call is None:
                    continue
                call_id, model, usage, counts, found = call
                if call_id in seen:
                    if seen[call_id] != (model, usage):
                        raise Unavailable("message id with other rows", number)
                    continue
                seen[call_id] = (model, usage)
                own[model] = tuple(
                    map(add, own.get(model, (0,) * 5), (1, *counts))
                )
                advisors += found
    except FileNotFoundError:
        raise Unavailable("no log") from None
    except (OSError, UnicodeDecodeError):
        raise Unavailable("log unreadable") from None
    return own, advisors


def locate(projects: Path, agent_id: str) -> Path:
    """The one log of dispatch *agent_id* under *projects*."""
    found = list(projects.glob(f"*/*/subagents/agent-{agent_id}.jsonl"))
    if len(found) != 1:
        raise Unavailable("several logs" if found else "no log")
    return found[0]


def steering_log(sessions: set[Path]) -> Path:
    """The steering log next to the one session directory of *sessions*."""
    if len(sessions) != 1:
        raise Unavailable(
            "dispatches in several sessions" if sessions else "no session"
        )
    [session] = sessions
    return session.with_name(f"{session.name}.jsonl")


def render(rows: list[Row]) -> str:
    """The Markdown table of *rows*, then a ``total`` row per kind and model."""
    totals: dict[tuple[str, str], Counts] = {}
    for _, kind, model, nums in rows:
        if nums is not None:
            key = (kind, model)
            totals[key] = tuple(map(add, totals.get(key, (0,) * 5), nums))
    ordered = sorted(totals.items(), key=lambda t: (t[0][0] != "own", t[0][1]))
    lines = [_HEADER]
    for label, kind, model, nums in [
        *rows,
        *(("total", *key, nums) for key, nums in ordered),
    ]:
        cells = ["-"] * 5 if nums is None else [f"{n:,}" for n in nums]
        lines.append(f"| {label} | {kind} | {model} | {' | '.join(cells)} |")
    return "\n".join(lines) + "\n"


def _config_dir() -> Path:
    """``CLAUDE_CONFIG_DIR``, else ``~/.claude``; RuntimeError: no home."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _refuse(why: str) -> int:
    sys.stderr.write(f"claude-usage: {why}\n")
    return 2


def _why(unit: str, bad: Unavailable) -> str:
    where = f", line {bad.line}" if bad.line else ""
    return f"claude-usage: {unit}: {bad.reason}{where}\n"


def main(ids: list[str]) -> int:
    """Run for the agent *ids*; the exit status (see the module docstring)."""
    if not ids:
        return _refuse("usage: claude-usage.sh <agent-id>...")
    if not all(_ID.fullmatch(i) for i in ids):
        return _refuse("an agent id is malformed")
    if len(set(ids)) != len(ids):
        return _refuse("an agent id is repeated")
    try:
        projects = _config_dir() / "projects"
    except RuntimeError:
        return _refuse("no home directory")
    if not projects.is_dir():
        return _refuse("no projects directory")

    rows: list[Row] = []
    problems: list[str] = []
    sessions: set[Path] = set()
    for agent_id in ids:
        try:
            path = locate(projects, agent_id)
            # Located is enough: an unreadable dispatch log still names it.
            sessions.add(path.parent.parent)
            own, advisors = read_log(path)
        except Unavailable as bad:
            problems.append(_why(agent_id, bad))
            rows.append((agent_id, "unavailable", "-", None))
            continue
        rows += [(agent_id, "own", m, n) for m, n in sorted(own.items())]
        rows += [] if own else [(agent_id, "own", "-", (0,) * 5)]
        rows += [(agent_id, "advisor", m, (1, *n)) for m, n in advisors]
    covered = len(ids) - len(problems)

    try:
        per_model: dict[str, Counts] = {}
        for model, nums in read_log(steering_log(sessions))[1]:
            per_model[model] = tuple(
                map(add, per_model.get(model, (0,) * 5), (1, *nums))
            )
        rows += [
            ("steering", "advisor", m, n) for m, n in sorted(per_model.items())
        ]
        rows += [] if per_model else [("steering", "advisor", "-", (0,) * 5)]
    except Unavailable as bad:
        problems.append(_why("steering", bad))
        rows.append(("steering", "unavailable", "-", None))

    sys.stdout.write(render(rows))
    if problems:
        sys.stderr.write("".join(problems))
        sys.stderr.write(f"totals cover {covered} of {len(ids)} dispatches\n")
    return 3 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
