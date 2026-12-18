"""PreToolUse guard (Bash): two rules for ``tea``.

Reads: ``tea issues <n>`` and ``tea pr <idx>`` look complete while silently
omitting comments — ``--output json`` even prints a ``"comments"`` key
that is ``[]`` when comments exist. That has shipped an implementation, and
then its review, against an issue whose decisive diagnosis sat in a
comment, so the honest form is enforced, not just documented: a ``tea``
read of a single issue/PR index is denied unless it carries
``--comments``. The flag composes with ``--output json`` (body and fields
unchanged), so no workflow loses anything by complying. Listings are
untouched.

Writes: the forge closes or reopens an issue on a keyword directly before
an issue reference wherever it stands, negated or quoted included. A
``tea`` comment or PR write (``comments``, ``pulls create|edit|approve|
reject|reply|merge``) carrying one is denied, and so is one whose text the
guard cannot read (an expansion, ``--description-file``, a comment with no
body argument): a call it has read but cannot model is denied. The one
admitted form is a line holding only ``Closes #N`` in a PR description.
A text holding what looks like a credential (a token with a known
prefix, a private key block, an ``Authorization``, ``Cookie`` or
``Set-Cookie`` header with its value, ``token``, ``secret``, ``password``
or ``key`` set to a value of 16 or more characters) is denied too; the
reason names the kind and never the value. ``tea issues create|edit`` is
read for credentials only: nothing else about an issue write is checked,
text the guard cannot read included. Text holding a ``$`` or a backtick
outside a quoted heredoc is denied even where the shell would leave it
literal in a comment or PR write; ``hook_lib.unreadable`` holds the rule
and its scope (every argument of a guarded write here).

Accepted limits: a credential value under 16 characters, without a digit
near its start, or with other punctuation in its first 16 characters; a
bare token without a listed prefix, Gitea's own included; and a value in
another spelling (a table cell, ``:=``, a URL's password) all pass. ``gh``
and ``glab`` writes are not read, because their body files and API calls
would have to be read or refused. The guard catches ordinary posting, not a
determined bypass, and each rule added to its shell reading is one more
place for it to disagree with the shell. Not seen: a ``tea`` call inside an
inner shell (``bash -c '...'``), in backticks, as the condition of ``if``,
``while`` or ``until``, or behind a wrapper the shared prefix list lacks
(``timeout 30 tea ...``); ``eval``; a shell function's body; a command
word, group or subcommand built from a variable (``tea "$g" 5 ...``);
brace expansion; a quoted redirect operator passed as an argument of its
own; a command that does not tokenize at all; text piped into a comment
that also has a body argument; and ``tea api`` calls, which are not read,
so a request body sent to an issue or comment endpoint passes unchecked (no
shipped skill sends one, and the ``ci`` mode's ``tea api -X POST`` reruns
carry no body). Commit messages are the commit guard's (commit_guard.py).

Behavior is pinned by tests/hooks/test_tea_guard.py and, for the text
forms it shares with the commit guard, tests/hooks/test_text_forms.py — a
crashed PreToolUse hook fails OPEN in the harness, so those tests are what
notices a broken guard. hook_lib.py holds the shared plumbing and the shell
tokenizer.
"""

import re

from hook_lib import (
    CLOSING_KEYWORD,
    FD,
    command_text,
    command_words,
    deny,
    lift_heredocs,
    read_payload,
    restore_heredocs,
    tool_input,
    unreadable,
)

READ_SUBCOMMANDS = {"issue", "issues", "pull", "pulls", "pr"}
# Flags that consume the following token as a value; their value must not
# be mistaken for the positional index (``tea issues --output json 256``).
# An unknown value-flag only fails open: its value reads as a non-numeric
# positional and the command passes.
VALUE_FLAGS = {
    "--output",
    "-o",
    "--login",
    "-l",
    "--repo",
    "-r",
    "--remote",
    "-R",
    "--fields",
    "-f",
    "--limit",
    "--page",
    "-d",
    "--description",
    "-t",
    "--title",
    "-m",
    "--message",
}
COMMENT_GROUPS = {"comments", "comment", "c"}
PULL_GROUPS = {"pulls", "pull", "pr"}
# The comment subcommands that post no text.
COMMENT_READS = {"list", "ls", "delete", "rm"}
PULL_GUARDED = {"approve", "lgtm", "a", "reject", "reply", "merge", "m"}
PULL_ADMITTING = {"create", "c", "edit", "e"}
ISSUE_GROUPS = {"issues", "issue", "i"}
ISSUE_WRITES = {"create", "c", "edit", "e"}
DESCRIPTION_FLAGS = {"-d", "--description"}
DESCRIPTION_PREFIXES = ("-d=", "--description=")
_CLOSES_LINE = re.compile(r"^[ \t]*Closes #\d+[ \t]*$", re.MULTILINE)
# What a credential looks like in posted text, by the kind a denial names.
# Not exhaustive and does not need to be. A value is 16 characters of the
# alphabet tokens use, with a digit among the first 65: without the digit,
# code a review quotes (`token=secrets.token_urlsafe(32)`) is denied. Every
# run is bounded, as in hook_lib's CLOSING_KEYWORD: a pattern that
# backtracks past the hook timeout lets the call through.
_SEP = r"[ \t*\"'`]{0,4}[=:][ \t*\"'`]{0,4}"
_VALUE = r"(?=[\w+/=%.-]{0,64}\d)[\w+/=%.-]{16}"
CREDENTIALS = {
    "a token": re.compile(
        r"\b(?:gh[pousr]_|github_pat_|glpat-|xox[a-z]-|sk-(?=[\w-]{0,64}\d))"
        r"[\w-]{16}"
    ),
    "a private key": re.compile(r"-----BEGIN [A-Z0-9 ]{0,40}PRIVATE KEY"),
    "an Authorization or Cookie header": re.compile(
        rf"\b(?:Authorization{_SEP}(?:[A-Za-z]{{1,20}}[ \t]{{1,4}})?"
        rf"|Cookie{_SEP}[^\r\n]{{0,200}}?=){_VALUE}",
        re.IGNORECASE,
    ),
    "a token, secret, password or key value": re.compile(
        rf"(?:token|secret|password|key){_SEP}{_VALUE}", re.IGNORECASE
    ),
}

_KEYWORD_MSG = (
    "This tea call would post {found!r}: a closing or reopen keyword "
    "directly before an issue reference. The forge acts on it wherever it "
    "stands, negated or quoted included. Reword it ('addresses #N', or the "
    "bare '#N'). The one admitted form is a line holding only 'Closes "
    "#N' in the description of 'tea pulls create' or 'tea pulls edit'."
)
_EXPANSION_MSG = (
    "The tea guard cannot read what this call would post: an argument "
    "holds a shell expansion ({found!r}), so it cannot be checked. Write "
    "every argument literally. "
    "For text with '$', backticks or several lines, use a quoted heredoc: "
    "tea comment <n> \"$(cat <<'EOF' ... EOF)\"."
)
_FILE_MSG = (
    "The tea guard cannot read a description that comes from "
    "--description-file, so it cannot be checked. Pass the text with "
    "--description, as a quoted "
    "heredoc if it is long: --description \"$(cat <<'EOF' ... EOF)\"."
)
_NO_BODY_MSG = (
    "This tea comment call has no body argument, so tea would read it from "
    "stdin or an editor, which the guard cannot read. Pass the body as an "
    "argument, as a quoted heredoc if it is long: tea comment <n> "
    "\"$(cat <<'EOF' ... EOF)\"."
)
_CREDENTIAL_MSG = (
    "This tea call would post what looks like {kind}. A posted text is "
    "copied into notification mail, so deleting it later does not take a "
    "credential back. Put a placeholder such as <token> in its place; if "
    "it is real, tell the operator where it is."
)


def _positionals(args: list[str]) -> list[str]:
    """Every non-flag token, skipping value-flag arguments."""
    out: list[str] = []
    i = 0
    while i < len(args):
        if args[i] in VALUE_FLAGS:
            i += 2
            continue
        if not args[i].startswith("-"):
            out.append(args[i])
        i += 1
    return out


def _first_positional(args: list[str]) -> str:
    return (_positionals(args) or [""])[0]


def _posted(rest: list[str], bodies: list[str], admit: bool) -> list[str]:
    """Each token as tea would send it, heredoc bodies put back.

    An admitting call's description, and nothing else, loses its
    `Closes #N` lines.
    """
    out = []
    for i, tok in enumerate(rest):
        text = restore_heredocs(tok, bodies)
        if admit and tok.startswith(DESCRIPTION_PREFIXES):
            text = _CLOSES_LINE.sub("", text.split("=", 1)[1])
        elif admit and i and rest[i - 1] in DESCRIPTION_FLAGS:
            text = _CLOSES_LINE.sub("", text)
        out.append(text)
    return out


def _deny_credential(text: str) -> None:
    for kind, pattern in CREDENTIALS.items():
        if pattern.search(text):
            deny(_CREDENTIAL_MSG.format(kind=kind))


def _check_write(group: str, rest: list[str], bodies: list[str]) -> None:
    sub = _first_positional(rest)
    if group in ISSUE_GROUPS and sub in ISSUE_WRITES:
        # Read for credentials only: no keyword rule, and text it cannot
        # read is let through.
        for text in _posted(rest, bodies, admit=False):
            _deny_credential(text)
        return
    comment = group in COMMENT_GROUPS
    pull = group in PULL_GROUPS
    admit = pull and sub in PULL_ADMITTING
    if not (
        (comment and sub not in COMMENT_READS)
        or (pull and (admit or sub in PULL_GUARDED))
    ):
        return
    if any(t.startswith("--description-file") for t in rest):
        deny(_FILE_MSG)
    for tok in rest:
        if found := unreadable(tok):
            deny(_EXPANSION_MSG.format(found=found))
    texts = _posted(rest, bodies, admit)
    if comment:
        # An index (after `add`/`edit`, when spelled out), then the body,
        # which tea joins with blanks when it comes as several arguments.
        pos = _positionals(rest)
        pos = pos[1:] if pos[:1] in (["add"], ["a"], ["edit"], ["e"]) else pos
        if len(pos) == 1 and not any(
            t in DESCRIPTION_FLAGS or t.startswith(DESCRIPTION_PREFIXES)
            for t in rest
        ):
            deny(_NO_BODY_MSG)
        texts.append(" ".join(_posted(pos[1:], bodies, admit=False)))
    for text in texts:
        _deny_credential(text)
        if found := CLOSING_KEYWORD.search(text):
            deny(_KEYWORD_MSG.format(found=found.group(0)))


def main() -> None:
    cmd = command_text(tool_input(read_payload()))
    cmd, bodies = lift_heredocs(cmd)
    for name, args in command_words(FD.sub("", cmd)):
        # tea's own global flags (`tea --debug comment ...`) take no value.
        while args and args[0].startswith("-"):
            args = args[1:]
        if name != "tea" or not args:
            continue
        group, rest = args[0], args[1:]
        if (
            group in READ_SUBCOMMANDS
            and _first_positional(rest).isdigit()
            and "--comments" not in rest
        ):
            deny(
                "tea's single-issue/PR view hides comments: --output json "
                'prints "comments": [] even when comments exist, and the '
                "plain view omits them too, so a diagnosis recorded in a "
                "comment is invisible. Add --comments — it composes with "
                "--output json and leaves body/fields unchanged: 'tea "
                "issues <n> --comments [--output json]'."
            )
        _check_write(group, rest, bodies)


if __name__ == "__main__":
    main()
