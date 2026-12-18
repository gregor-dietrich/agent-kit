"""Behavioral pin for the Bash tea guard hook (``hooks/``).

Runs the real hook — the bash prefilter wrapper plus ``tea_guard.py`` —
as a subprocess with crafted tool JSON. Load-bearing like every hook's
pin: a crashed guard refuses every call that reaches it, and one that
wrongly passes a call is silent, so these tests are what notices a broken
guard. (The guard exists because tea's single-entity views silently omit
comments, which has shipped work against a diagnosis already recorded on its
own issue, and because a closing keyword before an issue reference in posted
text closes that issue wherever it stands; and because a posted text is
copied into notification mail, so a credential in it cannot be taken back.)
"""

import json
import subprocess
from pathlib import Path

import pytest
from bash_hook import deny_reason, run_agy_command_hook

_ROOT = Path(__file__).resolve().parents[2]
_HOOK = _ROOT / "hooks" / "tea-guard.sh"


def _reason(command: str) -> str:
    return deny_reason(_HOOK, command)


def _denied(command: str) -> bool:
    return bool(_reason(command))


# --- single-entity reads must carry --comments ------------------------------


def test_issue_read_without_comments_is_denied() -> None:
    assert _denied("tea issues 256")
    assert _denied("tea i 256")


def test_issue_json_read_without_comments_is_denied() -> None:
    assert _denied("tea issues 256 --output json")


def test_flag_value_before_the_index_is_still_denied() -> None:
    assert _denied("tea issues --output json 256")


def test_issue_read_with_comments_is_allowed() -> None:
    assert not _denied("tea issues 256 --comments")
    assert not _denied("tea issues 256 --comments --output json")


def test_pr_read_without_comments_is_denied() -> None:
    assert _denied("tea pr 288 --output json")
    assert _denied("tea pulls 288")


def test_pr_read_with_comments_is_allowed() -> None:
    assert not _denied("tea pr 288 --comments --output json")


# --- what no rule denies ----------------------------------------------------


def test_writes_without_a_keyword_are_allowed() -> None:
    assert not _denied("tea pulls edit 288 --description 'x'")
    assert not _denied("tea comments 256 'a body'")
    assert not _denied("tea issues create --title 'x'")


def test_listings_are_allowed() -> None:
    assert not _denied("tea issues ls --limit 50")
    assert not _denied("tea comments list 256")


def test_a_here_string_does_not_swallow_the_rest() -> None:
    # `<<<` is a here-string, not a heredoc — it starts no body. The shared
    # heredoc regex matched at its second `<` and dropped everything after
    # it, so one here-string blinded this guard for the whole command.
    assert _denied("grep -c x <<< 'data'\ntea issues 256")


def test_tea_inside_a_quoted_string_is_ignored() -> None:
    assert not _denied("grep -rn 'tea issues 256' docs/")


def test_unrelated_commands_are_allowed() -> None:
    assert not _denied("git status")


def test_malformed_payload_fails_open() -> None:
    # Mentions tea so the bash prefilter passes it through to the Python
    # payload parse, which must exit clean and deny nothing.
    result = subprocess.run(
        ["bash", str(_HOOK)],
        input="tea, but not json",
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert result.stdout == ""


def test_antigravity_run_command_payload_denies_and_allows() -> None:
    out = run_agy_command_hook(_HOOK, "tea issues 256")
    parsed = json.loads(out)
    assert parsed["decision"] == "deny"
    assert "--comments" in parsed["reason"]
    assert run_agy_command_hook(_HOOK, "tea issues 256 --comments") == ""


# --- writes must not carry a closing or reopen keyword ----------------------

_HEREDOC = 'tea comment 5 "$(cat <<{delim}\n{body}\nEOF\n)"'
_KEYWORD = "closing or reopen keyword"
_EXPANSION = "shell expansion"
_FILE = "--description-file"
_NO_BODY = "no body argument"


@pytest.mark.parametrize(
    "command",
    [
        'tea comment 5 "this fixes #3"',
        'tea comments add 5 "Resolved #3"',
        'tea comments edit 12 "reopens #3"',
        'tea comment 5 -d "does not close #3"',
        'tea comment 5 -d="does not close #3"',
        'tea c 5 "fix: #3"',
        'tea comment 5 "closes owner/repo#3"',
        "tea comment 5 closes owner/repo#3",
        "tea comment 5 'first\nthen fixes #3'",
        'tea comment 5 "cout << x\nthis fixes #3"',
        'tea comment 5 "this fixes" "#3"',
        'tea comment 5 see#1 "a\nfixes #3"',
        'tea comment 5 "Closes #3"',
        'tea pulls merge 5 -m "Closes #3"',
        'tea pulls create -t "fixes #3"',
        "tea pulls create -d x -t \"$(cat <<'EOF'\nCloses #3\nEOF\n)\"",
        'tea pulls create -d "Closes #1\nand fixes #2"',
        'tea pulls edit 5 --description "Closes #1, fixes #2"',
        'tea pulls approve 5 "fixes #3"',
        'tea pulls reject 5 "fixes #3"',
        'tea pulls reply 5 "fixes #3"',
        'tea pulls merge 5 -t "fixes #3"',
        _HEREDOC.format(delim="'EOF'", body="line one\nthis closes #3"),
        _HEREDOC.format(delim='"EOF"', body="this closes #3"),
        _HEREDOC.format(delim="-'EOF'", body="this closes #3"),
        # the command word behind a wrapper, a flag or shell structure
        "command tea comment 5 'fixes #3'",
        "env X=1 tea comment 5 'fixes #3'",
        "tea --debug comment 5 'fixes #3'",
        'pr=$(tea pulls create -t "fixes #3")',
        'echo $(tea comment 5 "fixes #3")',
        '(tea comment 5 "fixes #3")',
        '{ tea comment 5 "fixes #3"; }',
        '! tea comment 5 "fixes #3"',
        'if true; then tea comment 5 "fixes #3"; fi',
        '2>&1 tea comment 5 "fixes #3"',
        '>/dev/null tea comment 5 "fixes #3"',
        'for i in 1; do tea comment 5 "fixes #3"; done',
        'cd x;# don\'t\ntea comment 5 "a\nfixes #3"',
    ],
)
def test_a_closing_keyword_is_denied(command: str) -> None:
    assert _KEYWORD in _reason(command)


@pytest.mark.parametrize(
    ("command", "why"),
    [
        ('tea comment 5 "$(cat body.md)"', _EXPANSION),
        ('tea comment 5 "$body"', _EXPANSION),
        ("tea comment 5 `cat body.md`", _EXPANSION),
        # tests/hooks/test_text_forms.py runs its forms as a comment only
        ("tea pulls create -d $'[x]\\nfixes #3'", _EXPANSION),
        # A lone quote in an unquoted-delimiter body once unbalanced the
        # whole command, which then passed unread.
        (_HEREDOC.format(delim="EOF", body='He said "fixes #3'), _EXPANSION),
        ("tea pulls create --description-file body.md", _FILE),
        ("tea pulls create --description-file=body.md", _FILE),
        ("tea pulls create --description-file -", _FILE),
        ("tea comment 5", _NO_BODY),
        ("tea comments edit 12", _NO_BODY),
        ("tea comment 5 < body.md", _NO_BODY),
        ('tea comment 5 <<< "text"', _NO_BODY),
        ("cat body.md | tea comments add 5", _NO_BODY),
    ],
)
def test_text_the_guard_cannot_read_is_denied(command: str, why: str) -> None:
    assert why in _reason(command)


def test_a_keyword_is_denied_through_the_antigravity_payload() -> None:
    out = run_agy_command_hook(_HOOK, 'tea comment 5 "fixes #3"')
    assert json.loads(out)["decision"] == "deny"


def test_a_redirect_does_not_hide_an_index() -> None:
    assert _denied("tea issues 2 > out.txt")


def test_a_wrapper_or_flag_does_not_hide_a_read() -> None:
    assert _denied("command tea issues 5")
    assert _denied("tea --debug issues 5")
    assert _denied("n=$(tea issues 5)")
    assert not _denied("command -v tea")


def test_apostrophes_in_comments_do_not_hide_a_read() -> None:
    assert _denied("echo a # don't\ntea issues 5\necho b # can't")


@pytest.mark.parametrize(
    "command",
    [
        'tea comment 5 "addresses #3, see #4"',
        'tea comment 5 "hotfix #3"',
        'tea comment 5 "fixes the parser, see #3"',
        'tea comment 5 -d="looks good"',
        "tea comments list 5",
        "tea comments add --help",
        "tea pulls edit 5 --add-labels bug",
        'tea pulls create --head feature -t "Title"',
        'tea pulls create -d "a\nCloses #97\nb"',
        'tea pulls create -d "Closes #97"',
        'tea pulls create --description="Closes #97"',
        'tea pulls create -t T -d="Closes #97"',
        'tea pulls create -d "Closes #1\nCloses #2"',
        'pr=$(tea pulls create -t T -d "Closes #97")',
        (
            "tea pulls create --description \"$(cat <<'EOF'\n"
            'Summary\n\nCloses #97\nEOF\n)"'
        ),
        'tea comment 5 "ok" && git log --grep "fixes #3"',
        'git commit -m "fixes #3"',
        "tea pulls -h 2>&1",
        "tea issues ls 2>/dev/null",
    ],
)
def test_reworded_and_unrelated_text_is_allowed(command: str) -> None:
    assert _reason(command) == ""


# --- writes must not carry what looks like a credential ---------------------

# Built from parts at run time, so that no scan of the tree finds one.
_V16 = "aB3dE5fG" + "7hJ9kL2m"  # exactly 16 characters, digits among them
_TOKEN = "ghp_" + _V16
_KEY = "-----BEGIN " + "PGP PRIVATE" + " KEY BLOCK-----"
_TOK = "a token"
_VAL = "a token, secret, password or key value"
_HDR = "an Authorization or Cookie header"


@pytest.mark.parametrize(
    ("command", "kind", "planted"),
    [
        (f'tea comment 5 "token: {_V16}"', _VAL, _V16),
        (f'tea comment 5 "SECRET={_V16}"', _VAL, _V16),
        (f'tea comment 5 \'{{"api_key": "{_V16}"}}\'', _VAL, _V16),
        (f'tea comment 5 "password={_V16}"', _VAL, _V16),
        (f'tea comment 5 "**Token:** {_V16}"', _VAL, _V16),
        (f'tea comment 5 "Set-Cookie: sid={_V16}"', _HDR, _V16),
        (f'tea comment 5 "Cookie: a=b; session={_V16}"', _HDR, _V16),
        (
            f'tea comment 5 "Authorization: Bearer eyJhbGc1OiJI.{_V16}"',
            _HDR,
            _V16,
        ),
        (f'tea comment 5 "leaked {_TOKEN} here"', _TOK, _V16),
        (f'tea comment 5 "see:\n{_KEY}"', "a private key", _KEY),
        # each character beside letters and digits that a value may hold
        (f'tea comment 5 "token=+{_V16}"', _VAL, _V16),
        (f'tea comment 5 "token=/{_V16}"', _VAL, _V16),
        (f'tea comment 5 "token=%{_V16}"', _VAL, _V16),
        (f'tea comment 5 "token=={_V16}"', _VAL, _V16),
        (f'tea comment 5 "token=-{_V16}"', _VAL, _V16),
        (f'tea comment 5 "sk-ab-{_V16}"', _TOK, _V16),
        # a long run before the first digit, and the widest separator
        (f'tea comment 5 "token=abcdefghijklmnopqrstuvwxyz{_V16}"', _VAL, _V16),
        (f'tea comment 5 "token:{" " * 16}{_V16}"', _VAL, _V16),
        # case
        (f'tea comment 5 "authorization: bearer {_V16}"', _HDR, _V16),
        (f'tea comment 5 "cookie: a=b; session={_V16}"', _HDR, _V16),
        # the ways in
        (
            _HEREDOC.format(delim="'EOF'", body=f"see\nsk-{_V16}\nthere"),
            _TOK,
            _V16,
        ),
        (f'tea pulls create --description "glpat-{_V16}"', _TOK, _V16),
        (f'tea pulls create -t "x {_TOKEN}"', _TOK, _V16),
        (f'tea pr reply 5 "{_TOKEN}"', _TOK, _V16),
        (f'tea issues create -t T --description "{_TOKEN}"', _TOK, _V16),
        (
            _HEREDOC.format(
                delim="'EOF'", body=f"log\ntoken: {_V16}\nend"
            ).replace("comment 5", "issues create -t T -d"),
            _VAL,
            _V16,
        ),
        (f'tea issues edit 5 -d "{_TOKEN}"', _TOK, _V16),
        (f'tea i c -t T -d "token={_V16}"', _VAL, _V16),
        (f'tea issue create -t "{_TOKEN}"', _TOK, _V16),
    ],
)
def test_a_credential_is_denied(command: str, kind: str, planted: str) -> None:
    reason = _reason(command)
    assert f"post what looks like {kind}." in reason
    assert planted not in reason


@pytest.mark.parametrize(
    "prefix",
    [
        "ghp_",
        "gho_",
        "ghu_",
        "ghs_",
        "ghr_",
        "github_pat_",
        "glpat-",
        "sk-",
        "xoxb-",
        "xoxc-",
        "xoxd-",
        "xoxp-",
    ],
)
def test_every_token_prefix_is_denied(prefix: str) -> None:
    assert _TOK in _reason(f'tea comment 5 "{prefix}{_V16}"')


def test_a_token_needs_16_characters_after_its_prefix() -> None:
    assert _reason(f'tea comment 5 "ghp_{_V16[:15]}"') == ""


def test_a_credential_is_denied_through_the_antigravity_payload() -> None:
    out = run_agy_command_hook(_HOOK, f'tea comment 5 "{_TOKEN}"')
    parsed = json.loads(out)
    assert parsed["decision"] == "deny"
    assert _TOK in parsed["reason"]
    assert _V16 not in parsed["reason"]


@pytest.mark.parametrize(
    "command",
    [
        # prose that names a prefix or a header
        'tea comment 5 "ghp_, gho_, github_pat_, glpat-, sk- and xox"',
        'tea comment 5 "the Authorization header is missing"',
        'tea comment 5 "the Cookie header: it is set by the server"',
        # no digit among the first 65 characters of the value
        'tea comment 5 "token=secrets.token_urlsafe(32)"',
        'tea comment 5 "token=process.env.GITHUB_TOKEN"',
        'tea comment 5 "existingSecret: my-chart-secret-name-prod"',
        'tea comment 5 "token: YOUR_API_TOKEN_HERE"',
        'tea comment 5 "class sk-circle-fold-rotate-large"',
        'tea comment 5 "Set-Cookie: id=abc; Path=/account/settings/profile"',
        # a prefix inside a word
        'tea comment 5 "see task-assignment-list-view-2024-plan"',
        # other punctuation within the first 16 characters
        'tea comment 5 "ssh key: SHA256:uNiVztksCsDhcc0u9e8BujQXVUpKZIDTM"',
        # a value on the next line
        'tea comment 5 "key:\n/home/user/.ssh/id_ed25519_work"',
        # a value of 15 characters
        f'tea comment 5 "token={_V16[:15]}"',
        # a value that opens like a variable or a placeholder
        _HEREDOC.format(
            delim="'EOF'", body=f"token: ${{{{ secrets.{_V16} }}}}"
        ),
        _HEREDOC.format(delim="'EOF'", body=f"Authorization: Basic ${_V16}"),
        _HEREDOC.format(delim="'EOF'", body=f"password=${_V16}"),
        f'tea comment 5 "token=<redacted-{_V16}>"',
        'tea comment 5 "password=****************"',
        f'tea comment 5 "key: ({_V16})"',
        # issues are read for credentials only
        "tea issues create -t T -d 'fixes #3'",
        'tea issues create -t T -d "cost in $5, see `x`"',
        "tea issues edit 5 --description-file body.md",
    ],
)
def test_text_without_a_credential_is_allowed(command: str) -> None:
    assert _reason(command) == ""


def test_a_long_cookie_run_does_not_hang_the_header_pattern() -> None:
    # An unbounded Cookie pattern backtracks quadratically over this body and
    # outlasts the helper's subprocess timeout; the bounded one returns.
    command = _HEREDOC.format(delim="'EOF'", body="Cookie: a=" * 11900)
    assert _reason(command) == ""
