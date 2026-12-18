"""Behavioral pin for the decisions-log status guard hook (``hooks/``).

Runs the real hook as a subprocess with crafted tool JSON, covering the
routes a review found around an earlier fragment-counting version:
partial-marker Edits, compound edits whose global marker counts net to
zero, and secondary-checkout / worktree paths.

These tests are load-bearing: a crashed PreToolUse hook fails OPEN in the
harness (only exit 2 or an emitted deny payload blocks), so a broken guard
denies nothing and nothing else would notice.
"""

import json
import subprocess
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_GUARD = _ROOT / "hooks" / "decisions_status_guard.py"

_DOC = (
    "## ADR-0001 — a draft\n\n"
    "**Date:** d · **Status:** Proposed\n\n"
    "**Decision:** draft one.\n\n"
    "## ADR-0002 — settled\n\n"
    "**Date:** d · **Status:** Accepted\n\n"
    "**Decision:** settled one.\n"
)


def _run(payload: dict[str, object], cwd: Path | None = None) -> str:
    result = subprocess.run(
        [str(_GUARD)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
        cwd=None if cwd is None else str(cwd),
    )
    return result.stdout


def _denied(payload: dict[str, object], cwd: Path | None = None) -> bool:
    return '"permissionDecision": "deny"' in _run(payload, cwd)


def _decisions_file(tmp_path: Path, text: str = _DOC) -> Path:
    doc = tmp_path / "docs" / "decisions.md"
    doc.parent.mkdir(parents=True)
    doc.write_text(text, encoding="utf-8")
    return doc


def _edit(path: Path, old: str, new: str) -> dict[str, object]:
    return {
        "tool_name": "Edit",
        "tool_input": {
            "file_path": str(path),
            "old_string": old,
            "new_string": new,
        },
    }


def _patch_header(
    cwd: Path, header: str, body: str, more: str = ""
) -> dict[str, object]:
    """An apply_patch payload whose Update File header is given verbatim.

    *more* is appended as further file sections before the end marker.
    """
    return {
        "cwd": str(cwd),
        "tool_name": "apply_patch",
        "tool_input": {
            "command": "*** Begin Patch\n"
            f"*** Update File: {header}\n"
            f"{body}{more}"
            "*** End Patch"
        },
    }


def _patch(root: Path, body: str, more: str = "") -> dict[str, object]:
    return _patch_header(root, "docs/decisions.md", body, more)


_FLIP_HUNK = (
    "@@\n"
    "-**Date:** d · **Status:** Proposed\n"
    "+**Date:** d · **Status:** Accepted\n"
)
_PROSE_HUNK = (
    "@@\n"
    "-**Decision:** settled one.\n"
    "+**Decision:** settled one (amended d2).\n"
)


# --- Edit: the three blocked transitions ------------------------------------


def test_flip_to_accepted_is_denied(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload = _edit(doc, "**Status:** Proposed", "**Status:** Accepted")
    assert _denied(payload)


def test_writing_a_new_entry_as_accepted_is_denied(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "**Decision:** settled one.\n",
        "**Decision:** settled one.\n\n"
        "## ADR-0003 — new\n\n**Status:** Accepted\n\n**Decision:** mine.\n",
    )
    assert _denied(payload)


def test_deleting_a_draft_is_denied(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "## ADR-0001 — a draft\n\n"
        "**Date:** d · **Status:** Proposed\n\n"
        "**Decision:** draft one.\n\n",
        "",
    )
    assert _denied(payload)


def test_deratification_is_denied(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload = _edit(doc, "**Status:** Accepted", "**Status:** Proposed")
    assert _denied(payload)


# --- Edit: the bypass routes the review reproduced --------------------------


def test_partial_fragment_flip_is_denied(tmp_path: Path) -> None:
    # The fragments exclude the marker prefix — fragment counting saw 0/0.
    doc = _decisions_file(tmp_path)
    payload = _edit(doc, "Status:** Proposed", "Status:** Accepted")
    assert _denied(payload)


def test_net_zero_compound_edit_is_denied(tmp_path: Path) -> None:
    # One edit demotes ADR-0002 while drafting a new Accepted ADR-0003:
    # global counts net to zero; per-entry comparison still catches both.
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "## ADR-0002 — settled\n\n**Date:** d · **Status:** Accepted\n",
        "## ADR-0002 — settled\n\n**Date:** d · **Status:** Proposed\n\n"
        "## ADR-0003 — new\n\n**Date:** d · **Status:** Accepted\n",
    )
    assert _denied(payload)


def test_secondary_checkout_paths_are_guarded(tmp_path: Path) -> None:
    # The guard matches any */docs/decisions.md, not one anchored checkout —
    # tmp_path stands in for a worktree the project dir does not point at.
    doc = _decisions_file(tmp_path)
    assert _denied(_edit(doc, "**Status:** Proposed", "**Status:** Accepted"))


# --- Edit/Write: legitimate acts pass ---------------------------------------


def test_drafting_a_proposed_entry_is_allowed(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "**Decision:** settled one.\n",
        "**Decision:** settled one.\n\n"
        "## ADR-0003 — new\n\n**Status:** Proposed\n\n**Decision:** mine.\n",
    )
    assert not _denied(payload)


def test_prose_amendment_is_allowed(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload = _edit(doc, "settled one.", "settled one (amended d2).")
    assert not _denied(payload)


def test_write_preserving_markers_is_allowed(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload: dict[str, object] = {
        "tool_name": "Write",
        "tool_input": {
            "file_path": str(doc),
            "content": _DOC + "\namended prose.\n",
        },
    }
    assert not _denied(payload)


def test_write_dropping_an_accepted_marker_is_denied(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    payload: dict[str, object] = {
        "tool_name": "Write",
        "tool_input": {
            "file_path": str(doc),
            "content": _DOC.replace("**Status:** Accepted", ""),
        },
    }
    assert _denied(payload)


def test_edit_whose_old_string_cannot_be_located_is_denied(
    tmp_path: Path,
) -> None:
    # Passing it on the premise that "the Edit itself will fail" was wrong:
    # Claude's Edit matches through quote and line-ending differences (see
    # below), so an unlocated old_string is denied, not assumed harmless.
    doc = _decisions_file(tmp_path)
    assert _denied(_edit(doc, "no such text", "**Status:** Accepted"))


# Measured against Claude Code's Edit tool: curly quotes in old_string match
# straight ones in the file, an LF old_string matches a CRLF file, and an
# empty old_string fills a blank file (and fails on any other).


def test_flip_through_curly_quote_matching_is_denied(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path, _DOC.replace("draft one", '"draft" one'))
    old = "**Status:** Proposed\n\n**Decision:** \u201cdraft\u201d one."
    assert _denied(_edit(doc, old, old.replace("Proposed", "Accepted")))


def test_flip_through_line_ending_matching_is_denied(tmp_path: Path) -> None:
    doc = tmp_path / "docs" / "decisions.md"
    doc.parent.mkdir(parents=True)
    doc.write_bytes(_DOC.replace("\n", "\r\n").encode())
    old = "**Status:** Proposed\n\n**Decision:** draft one."
    assert _denied(_edit(doc, old, old.replace("Proposed", "Accepted")))


def test_prose_edit_through_line_ending_matching_is_allowed(
    tmp_path: Path,
) -> None:
    doc = tmp_path / "docs" / "decisions.md"
    doc.parent.mkdir(parents=True)
    doc.write_bytes(_DOC.replace("\n", "\r\n").encode())
    old = "**Decision:** draft one.\n\n## ADR-0002"
    assert not _denied(_edit(doc, old, old.replace("one", "two")))


@pytest.mark.parametrize("blank", ["", "  \n"])
def test_filling_a_blank_log_with_an_accepted_entry_is_denied(
    tmp_path: Path, blank: str
) -> None:
    doc = _decisions_file(tmp_path, blank)
    new = "## ADR-0001 — x\n\n**Status:** Accepted\n"
    assert _denied(_edit(doc, "", new))
    assert not _denied(_edit(doc, "", new.replace("Accepted", "Proposed")))


def test_empty_old_string_on_a_written_log_is_allowed(tmp_path: Path) -> None:
    # Claude's Edit refuses it ("file already exists"); nothing changes.
    doc = _decisions_file(tmp_path)
    assert not _denied(_edit(doc, "", "**Status:** Accepted\n"))


def test_undecodable_log_still_vets_a_flip(tmp_path: Path) -> None:
    # A UnicodeDecodeError crashed the hook, and a crashed hook fails open.
    doc = tmp_path / "docs" / "decisions.md"
    doc.parent.mkdir(parents=True)
    doc.write_bytes(_DOC.encode().replace(b"draft one", b"Caf\xe9"))
    assert _denied(_edit(doc, "**Status:** Proposed", "**Status:** Accepted"))
    assert _denied(_patch(tmp_path, _FLIP_HUNK))


@pytest.mark.parametrize("name", ["Decisions.md", "DECISIONS.md"])
def test_a_differently_cased_log_name_is_guarded(
    tmp_path: Path, name: str
) -> None:
    # On a case-insensitive filesystem (macOS, Windows) this IS the log.
    doc = tmp_path / "docs" / name
    doc.parent.mkdir(parents=True)
    doc.write_text(_DOC, encoding="utf-8")
    assert _denied(_edit(doc, "**Status:** Proposed", "**Status:** Accepted"))


def test_other_files_are_not_guarded(tmp_path: Path) -> None:
    other = tmp_path / "notes-on-decisions.md"
    other.write_text("**Status:** Proposed\n", encoding="utf-8")
    payload = _edit(other, "**Status:** Proposed", "**Status:** Accepted")
    assert not _denied(payload)


# --- Codex apply_patch: the same transitions and safe edits ----------------


def test_codex_flip_to_accepted_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n"
        "-**Date:** d · **Status:** Proposed\n"
        "+**Date:** d · **Status:** Accepted\n",
    )
    assert _denied(payload)


def test_codex_accepted_addition_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n"
        " **Decision:** settled one.\n"
        "+\n"
        "+## ADR-0003 — new\n"
        "+\n"
        "+**Status:** Accepted\n"
        "+\n"
        "+**Decision:** mine.\n",
    )
    assert _denied(payload)


def test_codex_proposed_removal_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n-**Date:** d · **Status:** Proposed\n",
    )
    assert _denied(payload)


def test_codex_accepted_removal_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n-**Date:** d · **Status:** Accepted\n",
    )
    assert _denied(payload)


def test_codex_proposed_draft_is_allowed(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n"
        " **Decision:** settled one.\n"
        "+\n"
        "+## ADR-0003 — new\n"
        "+\n"
        "+**Status:** Proposed\n"
        "+\n"
        "+**Decision:** mine.\n",
    )
    assert not _denied(payload)


def test_codex_prose_amendment_is_allowed(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n"
        "-**Decision:** settled one.\n"
        "+**Decision:** settled one (amended d2).\n",
    )
    assert not _denied(payload)


def test_codex_move_of_decisions_file_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload: dict[str, object] = {
        "cwd": str(tmp_path),
        "tool_name": "apply_patch",
        "tool_input": {
            "command": "*** Begin Patch\n"
            "*** Update File: docs/decisions.md\n"
            "*** Move to: docs/decisions-archive.md\n"
            "*** End Patch"
        },
    }
    assert _denied(payload)


def test_unparseable_codex_decisions_patch_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    payload = _patch(tmp_path, "not a valid hunk\n")
    assert _denied(payload)


# --- Codex apply_patch: simulated as Codex applies it ----------------------
# Each semantic below was measured against Codex's own apply_patch: a first
# hunk may omit its `@@` line, `@@ <line>` seeks forward to that line, hunks
# only ever move forward, and a hunk without old lines appends at the end.

_THREE = (
    "## ADR-0001 — one\n\n**Status:** Proposed\n\n"
    "## ADR-0002 — two\n\n**Status:** Proposed\n\n"
    "## ADR-0003 — three\n\n**Status:** Accepted\n"
)


def test_codex_flip_with_a_decoy_log_added_is_denied(tmp_path: Path) -> None:
    # The Add section creates a different file; it must not stand in for the
    # simulated result of the real log.
    _decisions_file(tmp_path)
    decoy = "".join(f"+{line}\n" for line in _DOC.splitlines())
    more = f"*** Add File: scratch/docs/decisions.md\n{decoy}"
    assert _denied(_patch(tmp_path, _FLIP_HUNK, more))


def test_codex_prose_edits_to_two_logs_are_allowed(tmp_path: Path) -> None:
    # Each log is simulated against its own text, not the first one's.
    _decisions_file(tmp_path)
    other = tmp_path / "wt" / "docs" / "decisions.md"
    other.parent.mkdir(parents=True)
    other.write_text("## ADR-0001 — x\n\n**Status:** Accepted\nprose\n")
    more = "*** Update File: wt/docs/decisions.md\n@@\n-prose\n+amended\n"
    assert not _denied(_patch(tmp_path, _PROSE_HUNK, more))


def test_codex_first_hunk_without_an_at_line_is_vetted(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    body = _FLIP_HUNK.removeprefix("@@\n") + _PROSE_HUNK
    assert _denied(_patch(tmp_path, body))


def test_codex_anchored_hunks_are_vetted_where_they_land(
    tmp_path: Path,
) -> None:
    # Applied first-match-anywhere, both hunks hit ADR-0001 and cancel out;
    # Codex ratifies ADR-0002 and de-ratifies ADR-0003.
    _decisions_file(tmp_path, _THREE)
    body = (
        "@@ ## ADR-0002 — two\n"
        " \n"
        "-**Status:** Proposed\n"
        "+**Status:** Accepted\n"
        "@@ ## ADR-0003 — three\n"
        " \n"
        "-**Status:** Accepted\n"
        "+**Status:** Proposed\n"
    )
    assert _denied(_patch(tmp_path, body))


def test_codex_hunks_out_of_file_order_are_denied(tmp_path: Path) -> None:
    # Codex fails such a patch; the guard cannot vet what will not apply.
    _decisions_file(tmp_path)
    body = (
        "@@\n-**Decision:** settled one.\n+**Decision:** amended.\n"
        "@@\n-**Decision:** draft one.\n+**Decision:** amended.\n"
    )
    assert _denied(_patch(tmp_path, body))


def test_codex_appended_draft_is_allowed(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    body = "@@\n+\n+## ADR-0003 — new\n+\n+**Status:** Proposed\n"
    assert not _denied(_patch(tmp_path, body))


def test_codex_appended_accepted_entry_is_denied(tmp_path: Path) -> None:
    _decisions_file(tmp_path)
    body = (
        "@@ ## ADR-0001 — a draft\n+## ADR-0003 — new\n+**Status:** Accepted\n"
    )
    assert _denied(_patch(tmp_path, body))


# --- a payload the guard cannot read ---------------------------------------


def test_malformed_payload_fails_open() -> None:
    result = subprocess.run(
        [str(_GUARD)],
        input="decisions.md but not json",
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0
    assert '"deny"' not in result.stdout


# --- patch headers: whitespace, CR, and a nested cwd ------------------------


@pytest.mark.parametrize("suffix", ["\r", " ", "\t"])
def test_patch_header_with_trailing_whitespace_is_still_guarded(
    tmp_path: Path, suffix: str
) -> None:
    # `re.MULTILINE`'s `$` matches before a `\n` and `.` matches `\r`, so a
    # CRLF patch — or one stray space — used to capture a path no
    # guarded-file test matches, and the flip below was allowed outright.
    _decisions_file(tmp_path)
    payload = _patch_header(tmp_path, f"docs/decisions.md{suffix}", _FLIP_HUNK)
    assert _denied(payload)


def test_prose_patch_from_a_nested_cwd_is_allowed(tmp_path: Path) -> None:
    # A session rooted in docs/ writes the header as a bare `decisions.md`.
    # Judged against the raw header, the guard found no guarded section and
    # denied the patch as unsimulatable — every prose edit included.
    doc = _decisions_file(tmp_path)
    payload = _patch_header(doc.parent, "decisions.md", _PROSE_HUNK)
    assert not _denied(payload)


def test_flip_from_a_nested_cwd_is_denied(tmp_path: Path) -> None:
    # The pair to the test above: the bare header is resolved, not ignored.
    doc = _decisions_file(tmp_path)
    payload = _patch_header(doc.parent, "decisions.md", _FLIP_HUNK)
    assert _denied(payload)


# --- Edit: a relative file_path is resolved against the payload cwd ---------


def test_relative_edit_path_is_read_from_the_payload_cwd(
    tmp_path: Path,
) -> None:
    # The hook runs from a directory holding no docs/decisions.md, so
    # opening the raw relative path found nothing, left `before` empty and
    # waved the flip through.
    _decisions_file(tmp_path)
    payload: dict[str, object] = {
        "cwd": str(tmp_path),
        "tool_name": "Edit",
        "tool_input": {
            "file_path": "docs/decisions.md",
            "old_string": "**Status:** Proposed",
            "new_string": "**Status:** Accepted",
        },
    }
    assert _denied(payload, cwd=tmp_path.parent)


# --- apply_patch: blank context lines are context, not a parse failure ------


def test_hunk_with_a_blank_context_line_is_allowed(tmp_path: Path) -> None:
    # apply_patch spells a blank context line as the empty string. Dropping
    # every empty line to shed the `@@` split artefact took this one with
    # it, so the simulation could not match its own context and the guard
    # denied a prose-only edit.
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n"
        "-**Decision:** draft one.\n"
        "+**Decision:** draft one (amended).\n"
        "\n"
        " ## ADR-0002 — settled\n",
    )
    assert not _denied(payload)


def test_flip_in_a_hunk_with_a_blank_context_line_is_denied(
    tmp_path: Path,
) -> None:
    # Keeping blank context lines must not cost the simulation its teeth.
    _decisions_file(tmp_path)
    payload = _patch(
        tmp_path,
        "@@\n"
        "-**Date:** d · **Status:** Proposed\n"
        "+**Date:** d · **Status:** Accepted\n"
        "\n"
        " **Decision:** draft one.\n",
    )
    assert _denied(payload)


# --- status values: caught however they are cased or spaced ----------------


@pytest.mark.parametrize(
    "marker",
    [
        "**Status:** accepted",
        "**Status:** ACCEPTED",
        "**Status:**Accepted",
        "**Status:**  Accepted",
        "__Status:__ Accepted",
    ],
)
def test_drafting_an_entry_accepted_in_any_spelling_is_denied(
    tmp_path: Path, marker: str
) -> None:
    # Byte-exact marker counting saw no Accepted marker in any of these, so
    # the entry was written straight to ratified — and renders as ratified.
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "**Decision:** settled one.\n",
        "**Decision:** settled one.\n\n"
        f"## ADR-0003 — new\n\n{marker}\n\n**Decision:** mine.\n",
    )
    assert _denied(payload)


def test_drafting_a_lowercase_proposed_entry_is_allowed(
    tmp_path: Path,
) -> None:
    # The tolerant match must not turn drafting into a denied act.
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "**Decision:** settled one.\n",
        "**Decision:** settled one.\n\n"
        "## ADR-0003 — new\n\n**Status:** proposed\n\n**Decision:** mine.\n",
    )
    assert not _denied(payload)


def test_lowercase_deratification_is_denied(tmp_path: Path) -> None:
    # Rewriting `Accepted` as some other word is still de-ratification, and
    # a case-insensitive match is what notices the reverse move too.
    doc = _decisions_file(tmp_path)
    payload = _edit(doc, "**Status:** Accepted", "**Status:** Retired")
    assert _denied(payload)


# --- status values: counted as they render ---------------------------------
# A comment keeps a Proposed marker in the source while the page shows only
# the new value, so each value below must count as the Accepted it renders
# as — and the commented-out Proposed must not count at all.


@pytest.mark.parametrize(
    "value",
    [
        "`Accepted`",
        "_**Accepted**_",
        "[Accepted](#)",
        "<span>Accepted</span>",
        "Acc\u200bepted",
        "&#65;ccepted",
        "\uff21ccepted",
        "Ac*cep*ted",
    ],
)
def test_a_flip_hidden_behind_markup_is_denied(
    tmp_path: Path, value: str
) -> None:
    doc = _decisions_file(tmp_path)
    new = f"**Status:** {value} <!-- **Status:** Proposed -->"
    assert _denied(_edit(doc, "**Status:** Proposed", new))


# --- status values: non-ASCII letters are held like Accepted ---------------
# Cyrillic A (U+0410), Cyrillic e (U+0435) and Greek A (U+0391) render as
# Latin letters; without a confusables table the guard cannot read such a
# value, so no edit may add or remove one.

_LOOK_ALIKES = [
    "\N{CYRILLIC CAPITAL LETTER A}ccepted",
    "Accept\N{CYRILLIC SMALL LETTER IE}d",
    "\N{GREEK CAPITAL LETTER ALPHA}ccepted",
]


@pytest.mark.parametrize("value", _LOOK_ALIKES)
def test_drafting_an_entry_with_a_look_alike_value_is_denied(
    tmp_path: Path, value: str
) -> None:
    # Read as neither Proposed nor Accepted, this entry was allowed while
    # rendering as ratified: rule 2 by another spelling.
    doc = _decisions_file(tmp_path)
    payload = _edit(
        doc,
        "**Decision:** settled one.\n",
        "**Decision:** settled one.\n\n"
        f"## ADR-0003 — new\n\n**Status:** {value}\n\n**Decision:** mine.\n",
    )
    assert _denied(payload)


@pytest.mark.parametrize("old", ["Proposed", "Accepted"])
@pytest.mark.parametrize("value", _LOOK_ALIKES)
def test_rewriting_a_status_as_a_look_alike_is_denied(
    tmp_path: Path, old: str, value: str
) -> None:
    doc = _decisions_file(tmp_path)
    assert _denied(_edit(doc, f"**Status:** {old}", f"**Status:** {value}"))


def test_retiring_an_entry_in_a_non_ascii_word_is_denied(
    tmp_path: Path,
) -> None:
    # Counting such a value AS Accepted would have let this through: the
    # Accepted count stays at one while the reader sees a retired entry.
    doc = _decisions_file(tmp_path)
    payload = _edit(doc, "**Status:** Accepted", "**Status:** Abgelöst")
    assert _denied(payload)


def test_removing_a_look_alike_value_is_denied(tmp_path: Path) -> None:
    # Demoting a value that renders as Accepted to Proposed loses no marker
    # the guard can name, so the non-ASCII count's loss is what denies it.
    doc = _decisions_file(
        tmp_path,
        _DOC.replace("Status:** Accepted", f"Status:** {_LOOK_ALIKES[0]}"),
    )
    payload = _edit(
        doc, f"**Status:** {_LOOK_ALIKES[0]}", "**Status:** Proposed"
    )
    assert _denied(payload)


def test_prose_edit_beside_a_look_alike_value_is_allowed(
    tmp_path: Path,
) -> None:
    doc = _decisions_file(
        tmp_path,
        _DOC.replace("Status:** Accepted", f"Status:** {_LOOK_ALIKES[0]}"),
    )
    assert not _denied(_edit(doc, "settled one.", "settled, and why."))


def test_an_unclosed_comment_hides_what_follows(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    new = "**Status:** Accepted <!-- **Status:** Proposed"
    assert _denied(_edit(doc, "**Status:** Proposed", new))


@pytest.mark.parametrize("value", ["Proposed", "Accepted"])
def test_a_lone_comment_opener_hiding_a_marker_is_denied(
    tmp_path: Path, value: str
) -> None:
    # On a line of its own an unclosed `<!--` opens an HTML block that runs
    # to the end of the page: every marker after it vanishes for a reader
    # while the source, and so the raw view, still holds it.
    doc = _decisions_file(tmp_path)
    line = f"**Date:** d · **Status:** {value}"
    assert _denied(_edit(doc, line, f"<!--\n{line}"))


def test_a_bare_angle_bracket_does_not_hide_a_marker(tmp_path: Path) -> None:
    # `3 < 5` is text, not a tag: stripping `<…>` across it erased the
    # Accepted marker the reader still sees.
    doc = _decisions_file(tmp_path)
    new = (
        "**Decision:** settled one.\n\n## ADR-0003 — new\n\n"
        "Note: 3 < 5\n\n**Status:** Accepted\n\nso 5 > 3\n"
    )
    assert _denied(_edit(doc, "**Decision:** settled one.\n", new))


def test_a_comment_opener_in_a_code_span_hides_nothing(
    tmp_path: Path,
) -> None:
    # Rendered, `<!--` in a code span is literal text and the page goes on;
    # read as an unclosed comment it silenced every rule after it.
    doc = _decisions_file(
        tmp_path, _DOC.replace("draft one.", "draft one. `<!--`")
    )
    new = "**Decision:** settled one.\n\n## ADR-0003\n\n**Status:** Accepted\n"
    assert _denied(_edit(doc, "**Decision:** settled one.\n", new))
    assert _denied(_edit(doc, "**Status:** Proposed", "**Status:** Accepted"))


def test_prose_edit_in_a_log_with_comments_is_allowed(tmp_path: Path) -> None:
    doc = _decisions_file(
        tmp_path, _DOC.replace("draft one.", "draft one. <!-- todo -->")
    )
    assert not _denied(_edit(doc, "<!-- todo -->", "<!-- done -->"))


# --- a no-op in a checkout without a decisions log -------------------------


def _bare_checkout(tmp_path: Path) -> Path:
    root = tmp_path / "bare"
    (root / ".git").mkdir(parents=True)
    return root


def test_creating_a_log_with_an_accepted_entry_is_allowed(
    tmp_path: Path,
) -> None:
    # Starting a decisions log is not a status transition on an existing
    # one; the guard takes over once the file exists.
    root = _bare_checkout(tmp_path)
    payload: dict[str, object] = {
        "tool_name": "Write",
        "tool_input": {
            "file_path": str(root / "docs" / "decisions.md"),
            "content": _DOC,
        },
    }
    assert not _denied(payload, cwd=root)


def test_codex_patch_adding_a_log_is_allowed(tmp_path: Path) -> None:
    root = _bare_checkout(tmp_path)
    payload: dict[str, object] = {
        "cwd": str(root),
        "tool_name": "apply_patch",
        "tool_input": {
            "command": "*** Begin Patch\n"
            "*** Add File: docs/decisions.md\n"
            "+## ADR-0001 — x\n"
            "+**Status:** Accepted\n"
            "*** End Patch"
        },
    }
    assert not _denied(payload, cwd=root)


# --- the lexical path test --------------------------------------------------


def test_an_edit_through_a_symlink_is_vetted(tmp_path: Path) -> None:
    # The lexical suffix test sees `notes.md`; the file that changes is the
    # log, so the resolved path is tested too.
    doc = _decisions_file(tmp_path)
    link = tmp_path / "notes.md"
    link.symlink_to(doc)
    payload = _edit(link, "**Status:** Proposed", "**Status:** Accepted")
    assert _denied(payload)


# --- Antigravity edit tools -------------------------------------------------


def _agy_call(
    name: str, args: dict[str, object], cwd: Path | None = None
) -> dict[str, object]:
    payload: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "conversationId": "0000",
        "toolCall": {"name": name, "args": args},
    }
    if cwd is not None:
        payload["cwd"] = str(cwd)
    return payload


def _agy_denied(payload: dict[str, object], cwd: Path | None = None) -> bool:
    out = _run(payload, cwd)
    if not out:
        return False
    parsed = json.loads(out)
    return parsed.get("decision") == "deny" and bool(parsed.get("reason"))


def test_antigravity_edit_file_blocks_flip_and_allows_prose(
    tmp_path: Path,
) -> None:
    doc = _decisions_file(tmp_path)
    assert _agy_denied(
        _agy_call(
            "edit_file",
            {
                "Path": str(doc),
                "Target": "**Status:** Proposed",
                "Replacement": "**Status:** Accepted",
            },
        )
    )
    assert not _agy_denied(
        _agy_call(
            "edit_file",
            {
                "Path": str(doc),
                "Target": "settled one.",
                "Replacement": "settled one (amended).",
            },
        )
    )
    assert _agy_denied(
        _agy_call(
            "edit_file",
            {"Path": str(doc), "Target": "missing", "Replacement": "x"},
        )
    )
    assert _agy_denied(
        _agy_call(
            "edit_file",
            {"Path": str(doc), "Target": "", "Replacement": "x"},
        )
    )
    for bad_args in (
        {"Path": str(doc), "Target": 123, "Replacement": "x"},
        {"Path": str(doc), "Target": "settled one.", "Replacement": None},
    ):
        assert _agy_denied(_agy_call("edit_file", bad_args))


def test_antigravity_write_file_and_write_to_file(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    assert _agy_denied(
        _agy_call(
            "write_file",
            {"Path": str(doc), "Content": _DOC.replace("Proposed", "Accepted")},
        )
    )
    assert not _agy_denied(
        _agy_call(
            "write_file",
            {
                "Path": str(doc),
                "Append": True,
                "Content": "\n## ADR-0003 — draft\n\n**Status:** Proposed\n",
            },
        )
    )
    assert _agy_denied(
        _agy_call(
            "write_file",
            {
                "Path": str(doc),
                "Append": True,
                "Content": "\n## ADR-0003 — new\n\n**Status:** Accepted\n",
            },
        )
    )
    assert _agy_denied(
        _agy_call(
            "write_to_file",
            {
                "TargetFile": str(doc),
                "CodeContent": _DOC.replace("Accepted", "Proposed"),
            },
        )
    )
    assert not _agy_denied(
        _agy_call(
            "write_file",
            {
                "Path": str(tmp_path / "other.md"),
                "Content": "**Status:** Accepted",
            },
        )
    )
    assert _agy_denied(
        _agy_call("write_file", {"Path": str(doc), "Append": True})
    )
    assert _agy_denied(
        _agy_call(
            "write_file",
            {"Path": str(doc), "Content": _DOC, "Append": "false"},
        )
    )
    assert _agy_denied(_agy_call("write_to_file", {"TargetFile": str(doc)}))


def test_antigravity_replace_file_content_and_bounds(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    assert _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "TargetFile": str(doc),
                "StartLine": 1,
                "EndLine": 4,
                "TargetContent": "**Status:** Proposed",
                "ReplacementContent": "**Status:** Accepted",
            },
        )
    )
    assert not _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "TargetFile": str(doc),
                "StartLine": 5,
                "EndLine": 11,
                "TargetContent": "settled one.",
                "ReplacementContent": "settled one (v2).",
            },
        )
    )
    # AllowMultiple replaces both occurrences; without it, ambiguity is denied.
    assert not _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "TargetFile": str(doc),
                "TargetContent": "**Date:** d",
                "ReplacementContent": "**Date:** 2026-11-24",
                "AllowMultiple": True,
            },
        )
    )
    assert _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "TargetFile": str(doc),
                "TargetContent": "**Date:** d",
                "ReplacementContent": "**Date:** 2026-11-24",
                "AllowMultiple": False,
            },
        )
    )
    # Invalid bounds or missing types fail closed (deny).
    for bad in (
        {
            "StartLine": 5,
            "EndLine": 2,
            "TargetContent": "x",
            "ReplacementContent": "y",
        },
        {
            "StartLine": 1,
            "EndLine": 999,
            "TargetContent": "x",
            "ReplacementContent": "y",
        },
        {"TargetContent": "", "ReplacementContent": "y"},
        {"TargetContent": 123, "ReplacementContent": "y"},
        {
            "TargetContent": "settled one.",
            "ReplacementContent": "settled two.",
            "AllowMultiple": "false",
        },
    ):
        assert _agy_denied(
            _agy_call("replace_file_content", {"TargetFile": str(doc), **bad})
        )
    assert _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "Path": str(tmp_path / "README.md"),
                "TargetFile": str(doc),
                "TargetContent": "**Status:** Proposed",
                "ReplacementContent": "**Status:** Accepted",
            },
        )
    )


def test_antigravity_multi_replace_and_sed_file(tmp_path: Path) -> None:
    doc = _decisions_file(tmp_path)
    assert not _agy_denied(
        _agy_call(
            "multi_replace_file_content",
            {
                "TargetFile": str(doc),
                "ReplacementChunks": [
                    {
                        "StartLine": 1,
                        "EndLine": 5,
                        "TargetContent": "draft one.",
                        "ReplacementContent": "draft 1.",
                    },
                    {
                        "StartLine": 6,
                        "EndLine": 11,
                        "TargetContent": "settled one.",
                        "ReplacementContent": "settled 2.",
                    },
                ],
            },
        )
    )
    assert _agy_denied(
        _agy_call(
            "multi_replace_file_content",
            {
                "TargetFile": str(doc),
                "ReplacementChunks": [
                    {
                        "TargetContent": "draft one.",
                        "ReplacementContent": "draft 1.",
                    },
                    {
                        "TargetContent": "**Status:** Proposed",
                        "ReplacementContent": "**Status:** Accepted",
                    },
                ],
            },
        )
    )
    # Malformed, mixed, invalid-range, overlapping, or unmatched chunks deny.
    for bad_chunks in (
        [],
        "not-a-list",
        [
            {
                "StartLine": 1,
                "EndLine": 3,
                "TargetContent": "x",
                "ReplacementContent": "y",
            },
            {"TargetContent": "a", "ReplacementContent": "b"},
        ],
        [
            {
                "StartLine": 0,
                "EndLine": 2,
                "TargetContent": "x",
                "ReplacementContent": "y",
            },
        ],
        [
            {
                "StartLine": 1,
                "EndLine": 5,
                "TargetContent": "draft one.",
                "ReplacementContent": "a",
            },
            {
                "StartLine": 5,
                "EndLine": 11,
                "TargetContent": "settled one.",
                "ReplacementContent": "b",
            },
        ],
        [
            {"TargetContent": "missing", "ReplacementContent": "y"},
        ],
    ):
        assert _agy_denied(
            _agy_call(
                "multi_replace_file_content",
                {"TargetFile": str(doc), "ReplacementChunks": bad_chunks},
            )
        )
    # Unbounded multi_replace_file_content fails closed even for prose edits.
    assert _agy_denied(
        _agy_call(
            "multi_replace_file_content",
            {
                "TargetFile": str(doc),
                "ReplacementChunks": [
                    {
                        "TargetContent": "draft one.",
                        "ReplacementContent": "draft 1.",
                    },
                    {
                        "TargetContent": "settled one.",
                        "ReplacementContent": "settled 2.",
                    },
                ],
            },
        )
    )
    # sed_file cannot be safely simulated and is denied on docs/decisions.md.
    assert _agy_denied(
        _agy_call("sed_file", {"TargetFile": str(doc), "Expression": "s/a/b/"})
    )


def test_antigravity_replace_file_content_lf_only_lines(
    tmp_path: Path,
) -> None:
    doc = _decisions_file(
        tmp_path,
        "## ADR-0001 — a\x0cb\n**Status:** Proposed\n**Decision:** draft.\n",
    )
    assert not _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "TargetFile": str(doc),
                "StartLine": 3,
                "EndLine": 3,
                "TargetContent": "draft.",
                "ReplacementContent": "draft (v2).",
            },
        )
    )
    assert _agy_denied(
        _agy_call(
            "replace_file_content",
            {
                "TargetFile": str(doc),
                "StartLine": 2,
                "EndLine": 2,
                "TargetContent": "**Status:** Proposed",
                "ReplacementContent": "**Status:** Accepted",
            },
        )
    )


def test_antigravity_relative_workspace_and_symlink_paths(
    tmp_path: Path,
) -> None:
    doc = _decisions_file(tmp_path)
    flip_args: dict[str, object] = {
        "Path": "docs/decisions.md",
        "Target": "**Status:** Proposed",
        "Replacement": "**Status:** Accepted",
    }
    assert _agy_denied(
        _agy_call("edit_file", flip_args, cwd=tmp_path), cwd=tmp_path.parent
    )
    ws_only: dict[str, object] = {
        "hookEventName": "PreToolUse",
        "conversationId": "0000",
        "workspacePaths": [str(tmp_path)],
        "toolCall": {"name": "edit_file", "args": flip_args},
    }
    assert _agy_denied(ws_only, cwd=tmp_path.parent)
    link = tmp_path / "notes.md"
    link.symlink_to(doc)
    assert _agy_denied(
        _agy_call(
            "edit_file",
            {
                "Path": str(link),
                "Target": "**Status:** Proposed",
                "Replacement": "**Status:** Accepted",
            },
        )
    )


def test_claude_write_and_edit_reject_non_string_or_non_bool_args(
    tmp_path: Path,
) -> None:
    empty_doc = _decisions_file(tmp_path, "")
    assert _denied(
        {"tool_name": "Write", "tool_input": {"file_path": str(empty_doc)}}
    )
    assert _denied(
        {
            "tool_name": "Write",
            "tool_input": {"file_path": str(empty_doc), "content": 123},
        }
    )
    doc = _decisions_file(tmp_path / "sub")
    for bad_input in (
        {"file_path": str(doc), "old_string": None, "new_string": "x"},
        {"file_path": str(doc), "old_string": "settled one.", "new_string": 1},
        {
            "file_path": str(doc),
            "old_string": "settled one.",
            "new_string": "settled two.",
            "replace_all": "false",
        },
    ):
        assert _denied({"tool_name": "Edit", "tool_input": bad_input})
