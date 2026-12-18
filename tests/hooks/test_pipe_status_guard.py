"""Behavioral pin for the Bash pipe-status guard hook (``hooks/``).

Runs the real hook — the bash prefilter wrapper plus ``pipe_status_guard.py``
— as a subprocess with crafted tool JSON. Load-bearing like every hook's
pin: a crashed guard refuses every call that reaches it, and one that
wrongly passes a call is silent, so these tests are what notices a broken
guard.

The guard exists because ``make test | tail`` reports **tail's** exit status,
so a red gate reads as green — a trap that prose already named and that
kept happening anyway, twice in one session. The two halves worth pinning
are therefore symmetric: the traps are denied, and ordinary browsing is not
— an over-eager guard that blocks ``git log | head`` would simply be turned
off.
"""

import json
from pathlib import Path

import pytest
from bash_hook import deny_reason, run_agy_command_hook, run_bash_hook

_ROOT = Path(__file__).resolve().parents[2]
_HOOK = _ROOT / "hooks" / "pipe-status-guard.sh"


def _run_hook(command: str, login_shell: str = "/bin/zsh") -> str:
    return run_bash_hook(_HOOK, command, SHELL=login_shell)


def _denied(command: str, login_shell: str = "/bin/zsh") -> bool:
    return '"permissionDecision": "deny"' in _run_hook(command, login_shell)


# --- a gate's status read through a pass-through filter ---------------------


def test_make_test_piped_to_tail_is_denied() -> None:
    assert _denied("make test | tail -5")


def test_pytest_piped_to_head_is_denied() -> None:
    assert _denied("pytest tests/ | head -20")


def test_repo_script_gate_piped_to_tail_is_denied() -> None:
    assert _denied("scripts/test.sh core | tail -3")


def test_gate_piped_to_tee_is_denied() -> None:
    # tee is pass-through too: its success says nothing about the gate.
    assert _denied("make lint | tee lint.log")


@pytest.mark.parametrize(
    "command",
    [
        "mvn verify | tail -20",
        "./mvnw -q test | tail -5",
        "gradle build | tail -5",
        "./gradlew check | head -40",
    ],
)
def test_jvm_build_gates_piped_to_a_filter_are_denied(command: str) -> None:
    assert _denied(command)


def test_jvm_build_gate_through_a_redirect_is_allowed() -> None:
    assert not _denied('./mvnw verify > build.log 2>&1; echo "EXIT=$?"')


def test_gate_behind_a_runner_is_denied() -> None:
    # effective_tool unwraps the runner, so hiding behind uv does not help.
    assert _denied("uv run pytest | tail -1")


# --- git commit / git push run gates --------------------------------------
#
# In a clone whose git hooks run gates, a refused commit or push is visible
# only in git's exit status. The subcommand decides: every other git
# subcommand is browsing and stays allowed.


@pytest.mark.parametrize(
    "command",
    [
        "git push origin main | tail -3",
        "git push --force-with-lease | tail -3",
        "git commit -m 'x' | head -5",
        # Global options before the subcommand, with and without a value.
        "git -C /some/repo push | tail -2",
        "git -c core.pager=cat commit -am x | tee commit.log",
        "git --no-pager push origin HEAD | tail -1",
        # Every global option that takes its value as the NEXT word, so
        # the value is never mistaken for the subcommand.
        "git --git-dir x push | tail",
        "git --work-tree x push | tail",
        "git --namespace x push | tail",
        "git --super-prefix x push | tail",
        "git --config-env x=Y push | tail",
        "git --attr-source x push | tail",
        # Behind an assignment, a builtin and a precommand modifier.
        "GIT_DIR=x git push | tail",
        "command git push | tail",
        "sudo git push | tail",
    ],
)
def test_git_gate_subcommands_piped_to_a_filter_are_denied(
    command: str,
) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "git log --oneline | head -5",
        "git show HEAD | head -40",
        "git status --short | tail -3",
        # `push`/`commit` as a VALUE, not the subcommand.
        "git -C push log | head -3",
        "git log --grep push | head -3",
        # `push` as a stash sub-subcommand: no hook runs.
        "git stash push | tail -3",
    ],
)
def test_other_git_subcommands_stay_browsing(command: str) -> None:
    assert not _denied(command)


def test_git_push_through_a_redirect_is_allowed() -> None:
    assert not _denied(
        'git push origin main > push.log 2>&1; echo "EXIT=$?"; tail -5 push.log'
    )


# --- status explicitly consumed, even by a non-gate -------------------------


def test_pipe_to_tail_followed_by_and_is_denied() -> None:
    assert _denied("./gradlew build | tail -2 && echo OK")


def test_pipe_to_tail_followed_by_or_is_denied() -> None:
    assert _denied("./gradlew build | tail -2 || echo FAILED")


def test_pipe_to_tail_then_reading_status_var_is_denied() -> None:
    assert _denied('./gradlew build | tail -2; echo "EXIT=$?"')


def test_denial_names_the_filter_and_the_real_command() -> None:
    out = _run_hook("make test | tail -5")
    assert "tail" in out
    assert "make" in out


# --- what must stay allowed -------------------------------------------------


def test_browsing_output_is_allowed() -> None:
    # No gate, no status consumed — the overwhelmingly common case.
    assert not _denied("git log --oneline | head -5")


def test_grep_predicate_is_allowed() -> None:
    # grep is a real predicate, not a pass-through: its status is precisely
    # what the caller is asking for.
    assert not _denied("cat build.log | grep -q ERROR && echo found")


def test_pipefail_is_allowed_in_both_shells() -> None:
    # `set -o pipefail` means the same thing in bash and zsh.
    cmd = "set -o pipefail; make test | tail -5"
    assert not _denied(cmd, login_shell="/bin/zsh")
    assert not _denied(cmd, login_shell="/bin/bash")


def test_mentioning_pipefail_is_not_opting_into_it() -> None:
    # The word in a grep pattern, a commit message or an echo is prose.
    for cmd in (
        "grep -rn pipefail .claude/rules/; make test | tail -5",
        'git commit -m "use set -o pipefail" && make test | tail -5',
        "echo pipe_fail; make test | tee out.log",
        "set +o pipefail; make test | tail -5",
        "make test | tail -5 # pipefail",
    ):
        for shell in ("/bin/zsh", "/bin/bash"):
            assert _denied(cmd, login_shell=shell), (cmd, shell)


def test_zsh_options_that_turn_pipefail_off_are_denied() -> None:
    for cmd in ("setopt no_pipe_fail", "unsetopt pipefail"):
        assert _denied(f"{cmd}; make test | tail -5", login_shell="/bin/zsh")


def test_set_option_clusters_and_scopes_opt_into_pipefail() -> None:
    for cmd in (
        "set -euo pipefail; make test | tail -5",
        "set -euxo pipefail; make test | tail -5",
        "set -o errexit -o pipefail; make test | tail -5",
        "(set -o pipefail; make test | tail -5)",
        "{ set -o pipefail; make test | tail -5; }",
        "set -o pipefail\nmake test | tail -5",
    ):
        for shell in ("/bin/zsh", "/bin/bash"):
            assert not _denied(cmd, login_shell=shell), (cmd, shell)


def test_set_forms_that_still_enable_pipefail_are_allowed() -> None:
    for cmd in (
        "time set -o pipefail; make test | tail -5",
        "builtin set -o pipefail; make test | tail -5",
        "X=1 set -o pipefail; make test | tail -5",
        "set +o pipefail -o pipefail; make test | tail -5",
        # The set line does not tokenize: unreadable, so never blocked.
        'set -o pipefail; echo "a\nb"\nmake test | tail -5',
    ):
        for shell in ("/bin/zsh", "/bin/bash"):
            assert not _denied(cmd, login_shell=shell), (cmd, shell)


def test_set_forms_that_leave_pipefail_off_are_denied() -> None:
    for cmd in (
        "set -- -o pipefail; make test | tail -5",
        "set x -o pipefail; make test | tail -5",
        'set "" -o pipefail; make test | tail -5',
        # zsh reads -oe as `-o e`; denied in bash too, conservatively.
        "set -oe pipefail; make test | tail -5",
        # Untokenizable line, but no pipefail mention: still denied.
        'echo "a\nb"\nmake test | tail -5',
    ):
        for shell in ("/bin/zsh", "/bin/bash"):
            assert _denied(cmd, login_shell=shell), (cmd, shell)


def test_setopt_is_not_a_bash_builtin() -> None:
    assert _denied(
        "setopt pipefail; make test | tail -5", login_shell="/bin/bash"
    )


def test_pipefail_opt_out_is_order_blind_by_decision() -> None:
    # Deliberate: any qualifying segment anywhere opts the whole command
    # out, even one that runs after the pipeline.
    cmd = "make test | tail -5; set -o pipefail"
    assert not _denied(cmd, login_shell="/bin/zsh")
    assert not _denied(cmd, login_shell="/bin/bash")


# --- the pipe-status array is spelled differently per shell -----------------
#
# Each array is silently EMPTY in the other shell, so the wrong spelling
# prints nothing and proves nothing while looking like a check. The guard is
# keyed to $SHELL, not written for one shell — these pin both directions.


def test_zsh_array_is_allowed_under_zsh() -> None:
    assert not _denied(
        'make test | tail -5; echo "${pipestatus[1]}"', login_shell="/bin/zsh"
    )


def test_bash_array_is_allowed_under_bash() -> None:
    assert not _denied(
        'make test | tail -5; echo "${PIPESTATUS[0]}"', login_shell="/bin/bash"
    )


def test_bash_array_under_zsh_is_denied() -> None:
    # The regression: this exact shape printed an empty PW_EXIT= during the
    # a review, and the guard's first version waved it through.
    assert _denied(
        'make test | tail -5; echo "${PIPESTATUS[0]}"', login_shell="/bin/zsh"
    )


def test_zsh_array_under_bash_is_denied() -> None:
    assert _denied(
        'make test | tail -5; echo "${pipestatus[1]}"', login_shell="/bin/bash"
    )


def test_zsh_braceless_subscript_is_allowed_under_zsh() -> None:
    # zsh subscripts without braces and does so idiomatically. This is a
    # fully correct check that the guard denied — the worst kind of miss,
    # since the denial pointed at the form already being used.
    assert not _denied(
        'make test | tail -5; echo "rc=$pipestatus[1]"', login_shell="/bin/zsh"
    )


def test_zsh_braceless_subscript_is_denied_under_bash() -> None:
    # bash has no lowercase `pipestatus` at all, braces or not.
    assert _denied(
        'make test | tail -5; echo "rc=$pipestatus[1]"', login_shell="/bin/bash"
    )


def test_reading_the_whole_array_is_allowed() -> None:
    # `$pipestatus` / `${PIPESTATUS[@]}` print every segment's status —
    # a genuine read, not a bare mention of the name.
    assert not _denied(
        'make test | tail -5; echo "all=$pipestatus"', login_shell="/bin/zsh"
    )
    assert not _denied(
        'make test | tail -5; echo "all=${PIPESTATUS[@]}"',
        login_shell="/bin/bash",
    )


def test_zsh_setopt_spelling_of_pipefail_is_allowed() -> None:
    # zsh option names ignore case and underscores, so `setopt PIPE_FAIL`
    # is the same request as `set -o pipefail` and must not be denied.
    for cmd in ("setopt PIPE_FAIL", "setopt pipe_fail", "setopt pipefail"):
        assert not _denied(
            f"{cmd}; make test | tail -5", login_shell="/bin/zsh"
        )


def test_explicitly_invoking_the_other_shell_is_allowed() -> None:
    # `bash -c '… ${PIPESTATUS[0]}'` really does run under bash.
    assert not _denied(
        "bash -c 'make test | tail -5; echo \"${PIPESTATUS[0]}\"'",
        login_shell="/bin/zsh",
    )


def test_unknown_shell_disables_the_array_arm() -> None:
    # Fail open on a shell we have no spelling for; the pass-through rule
    # below is shell-agnostic and still applies.
    assert not _denied(
        'make test | tail -5; echo "${PIPESTATUS[0]}"',
        login_shell="/usr/bin/fish",
    )


def test_naming_the_array_without_dereferencing_is_not_a_claim() -> None:
    # A grep pattern mentioning PIPESTATUS is not an attempt to check it.
    assert not _denied("grep -rn PIPESTATUS scripts/", login_shell="/bin/zsh")


def test_redirect_then_check_is_allowed() -> None:
    # The form the denial message recommends must itself pass.
    assert not _denied('make test > out.log 2>&1; echo "EXIT=$?"')


def test_gate_without_a_pipe_is_allowed() -> None:
    assert not _denied("make test")


def test_status_var_belonging_to_an_earlier_command_is_allowed() -> None:
    # Regression: `$?` here reports the push, not the browsing pipeline that
    # follows it. Scanning the whole command for `$?` (rather than only the
    # pipeline that immediately consumes it) denied this real command.
    assert not _denied(
        'git push origin main > push.log 2>&1; echo "EXIT=$?"; '
        "git status -sb | head -1"
    )


def test_status_var_read_by_the_very_next_pipeline_is_still_denied() -> None:
    # The narrowing above must not blind the guard to the real case.
    assert _denied('make test | tail -3; echo "EXIT=$?"')


def test_heredoc_body_is_data_not_commands() -> None:
    # Regression: a commit message *about* this rule contains the very
    # pipeline it forbids. Heredoc bodies must never be tokenized — this
    # exact command was denied when they were.
    assert not _denied(
        "git commit -F - <<'EOF'\n"
        "tooling: explain the pipe rule\n\n"
        'Never write `make test | tail -3; echo "EXIT=$?"` — it reads\n'
        "tail's status. Use ${PIPESTATUS[0]} instead.\n"
        "EOF"
    )


def test_a_real_pipeline_after_a_heredoc_is_still_denied() -> None:
    # Skipping the body must not skip what follows the terminator.
    assert _denied(
        "git commit -F - <<'EOF'\nsome message\nEOF\nmake test | tail -5"
    )


def test_a_here_string_does_not_swallow_the_rest() -> None:
    # `<<<` is a here-string — a one-line argument, not a heredoc, in both
    # shells. The heredoc regex matched at its second `<`, took `data` for
    # a delimiter no later line equals, and dropped everything after it:
    # one here-string anywhere blinded the guard for the whole command.
    assert _denied("grep -c x <<< 'data'\nmake test | tail -5")


# --- precommand modifiers: the command word is not the command --------------
#
# `time`/`command`/`builtin`/`exec` are shell keywords or builtins in both
# shells; `noglob`/`nocorrect` are zsh's own. All of them merely stand in
# front of the real command, and a gate hidden behind one was invisible.


def test_gate_behind_a_shell_keyword_is_denied() -> None:
    assert _denied("time make test | tail -5")
    assert _denied("command make test | tail -5")


def test_gate_behind_a_zsh_precommand_modifier_is_denied() -> None:
    assert _denied("noglob make test | tail -5")
    assert _denied("nocorrect make test | tail -5")


def test_gate_behind_a_prefix_program_is_denied() -> None:
    assert _denied("sudo make test | tail -5")
    assert _denied("nice -n 10 make test | tail -5")
    assert _denied("env FOO=1 make test | tail -5")


def test_unbalanced_quotes_fail_open() -> None:
    # A guard never blocks a command it cannot parse.
    assert not _denied("make test | tail -5 'unclosed")


# --- reads that hide behind a keyword, a group, a wrapper or a filter -------
#
# Each of these reads a gate's status through a filter that succeeds whatever
# the gate did, or hides the gate from a first-word check.


@pytest.mark.parametrize(
    "command",
    [
        "if make test | tail; then echo ok; fi",
        "if true; then :; elif make test | tail; then :; fi",
        "while make test | tail; do :; done",
        "until make test | tail; do :; done",
        "if git log | head; then :; fi",
    ],
)
def test_a_pipeline_read_by_a_condition_is_denied(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "(make test) | tail",
        "(cd x && make test) | tail",
        "x=$(make test | tail)",
        "make test | (cat)",
        "(make test)| tail",
        "x=$( (cd sub && make test) | tail )",
        "( x=$(pwd); make test ) | tail",
    ],
)
def test_a_subshells_last_command_starts_the_pipeline(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "while read l; do make test | tail; done < f",
        "if true; then make test | tail; fi",
        "if false; then :; else make test | tail; fi",
    ],
)
def test_a_gated_pipeline_in_a_body_is_denied(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "timeout 600 make test | tail",
        "timeout 10m make test | tail",
        "timeout 1.5s make test | tail",
        "timeout -k 5s 10 make test | tail",
        "timeout -s KILL 10 make test | tail",
        "timeout --signal=KILL --preserve-status 10 make test | tail",
        "timeout 600 uv run pytest | tail",
        "xargs make < f | tail",
        "xargs -n 1 -I {} make {} < f | tail",
        "sh ./gradlew test | tail",
        "bash x.sh | tail",
        "timeout 5 bash ./gradlew test | tail",
        "xargs -- make < f | tail",
    ],
)
def test_a_gate_behind_a_wrapper_or_shell_is_denied(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "./test.sh | tail",
        "test.sh | tail",
        "ci/run.sh | tail",
        "npx playwright test | tail",
    ],
)
def test_any_shell_script_and_npx_are_gates(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "shellcheck x.sh | head",
        "bats tests | tail",
        "cmake --build b | tail",
        "ctest | tail",
        "ninja | tail",
    ],
)
def test_shell_linters_and_native_builds_are_gates(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "shellcheck --version | head -2",
        "make --help | head -40",
        "make --version 2>&1 | head -1",
        "cmake --build b | grep -q warning",
    ],
)
def test_a_gate_asked_about_itself_or_read_by_grep_is_allowed(
    command: str,
) -> None:
    assert not _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        # A script may ignore the flag and run the gate.
        "bash x.sh --help | tail",
        "scripts/check.py --version | tail",
        # The flag is the child's, or not the only argument.
        "npm test -- --help | tail",
        "make test --version | tail",
        "make --version 2>&1 test | tail",
    ],
)
def test_an_info_flag_elsewhere_stays_denied(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "make test | wc -l",
        "make test | sort",
        "make test | sed 1d",
        "make test | cut -c1-80",
        "make test | uniq",
        "make test | tr -d x",
        "cat a | sort > b && wc -l b",
    ],
)
def test_text_filters_that_succeed_whatever_the_gate_did_are_denied(
    command: str,
) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "(git log) | head",
        "git log | wc -l",
        "echo $(git log | head)",
        "timeout 5 git log | head",
        "timeout -s | head",
        "timeout 5s | head",
        "xargs -n 1 echo < f | sort",
        "bash x.sh > out.log 2>&1",
        "bash -c 'make test' | head",
        "cat f | while read l; do :; done",
        "while read l; do git log | head; done < f",
        "git log | (head)",
        "if grep -q x f; then :; fi",
        # The same two with a `|`, so the prefilter lets Python judge them.
        "bash x.sh 2>&1 | grep -q ok && echo ok",
        "if grep -q x f | grep -q y; then :; fi",
        # A substitution's words are not the outer command's.
        "ls $(go env GOPATH)/bin | head",
        "ls $(npm root -g) | head",
        "du -sh $(uv cache dir) | sort",
        "cat $(./find-log.sh) | tail",
        # Only the first command is unwrapped: this `sed` is xargs's.
        "rg -l foo | xargs sed -i 's/foo/bar/g' && git diff",
        "grep -rl a . | xargs sed -i s/a/b/ && git diff",
        # `sort -c` answers whether its input is sorted.
        "cmd | sort -C && echo sorted",
        "cmd | sort -uc && echo sorted",
        "cmd | sort --check=quiet || echo unsorted",
    ],
)
def test_browsing_and_unreadable_wrappers_stay_allowed(command: str) -> None:
    assert not _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "git push origin $(git branch --show-current) | tail -5",
        "pytest $(git diff --name-only -- tests) | tail",
        "ruff check $(git ls-files '*.py') | tail",
        "{ make test | tail; }",
        "! make test | tail",
    ],
)
def test_a_gate_with_a_substitution_or_group_is_denied(command: str) -> None:
    assert _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        "{ make test; } | tail",
        'for t in a b; do make "$t"; done | tail',
    ],
)
def test_documented_accepted_risks_pass(command: str) -> None:
    # Seeing these needs a depth count over openers, closers, case patterns
    # and parentheses; the module docstring names them as accepted risks.
    assert not _denied(command)


def test_antigravity_run_command_payload_denies_and_allows() -> None:
    out = run_agy_command_hook(_HOOK, "make test | tail -5", SHELL="/bin/zsh")
    parsed = json.loads(out)
    assert parsed["decision"] == "deny"
    assert "pipestatus" in parsed["reason"]
    assert run_agy_command_hook(_HOOK, "git log | head -5") == ""


# --- a `$?` read after a command substitution in the same command ----------
#
# `make test > log; echo "$(date) EXIT=$?"` prints date's 0: the substitution
# completes first, so a red gate reads as green. Neither pipefail nor a
# pipe-status array changes that, and there is no pipe in the command at all,
# so these also pin that the wrapper's prefilter lets a `$?` next to a
# substitution through. The rule never reads `$SHELL`, so one shell will do;
# which status each `$?` reads was measured in bash and zsh alike.

_SUBST_DENIED = [
    # The core case, and its backtick and `${?}` forms.
    'false; echo "$(true) rc=$?"',
    'make test > log 2>&1; echo "$(date) EXIT=$?"',
    'echo "`date` rc=${?}"',
    # Separate words, and an assignment-only command.
    'echo "$(date)" "rc=$?"',
    "x=$(make test) y=$?",
    # A later substitution, or a subshell in one, inherits that one has
    # completed; so does a nested one.
    'echo "$(true) $(echo in=$?)"',
    'echo "$(true) $( (echo in=$?) )"',
    'echo "$(echo "$(true)" in=$?)"',
    # Arithmetic is transparent: a substitution inside it counts, its
    # parentheses nest, and its operators end nothing.
    "echo $(( $(true) + $? ))",
    "echo $(( ($(echo 1)) + $? ))",
    'echo "$(date)" $(( 1 | 2 )) $?',
    # Quotes that must not confuse the scan: a literal apostrophe in double
    # quotes, single quotes inside a substitution, an ANSI-C string.
    'echo "$(date) it\'s rc=$?"',
    "echo \"$(grep 'x' f) rc=$?\"",
    "echo \"`grep 'x' f` rc=$?\"",
    "echo $'a' \"$(date)\" $?",
    # `$( (` is a substitution holding a subshell, `$((` is arithmetic.
    'echo "$( (cd x && make test) ) rc=$?"',
    # A case pattern's `)` ends nothing.
    'case "$(make test)" in *) echo $?;; esac',
    # A redirection's `&` or `|` is no separator.
    'echo "$(date)" 2>&1 "rc=$?"',
    'echo "$(date)" >| f "rc=$?"',
    'echo "$(date)" &> f "rc=$?"',
    # Newlines: quoted ones, and an unquoted one inside the substitution.
    'echo "$(\ntrue\n) rc=$?"',
    'echo $(\ntrue\n) "rc=$?"',
    # The outer shell expands both inside double quotes.
    'bash -c "echo $(date) $?"',
    # pipefail does not fix it.
    'set -o pipefail; make test > log; echo "$(date) EXIT=$?"',
]


@pytest.mark.parametrize("command", _SUBST_DENIED)
def test_status_read_after_a_substitution_is_denied(command: str) -> None:
    assert _denied(command)


def test_a_pipe_status_array_does_not_exempt_it() -> None:
    assert _denied(
        'echo "${pipestatus[1]}"; echo "$(date) EXIT=$?"', "/bin/zsh"
    )
    assert _denied(
        'echo "${PIPESTATUS[0]}"; echo "$(date) EXIT=$?"', "/bin/bash"
    )


_SUBST_ALLOWED = [
    # `$?` before the substitution in its command.
    'false; echo "rc=$? $(true)"',
    # Single-quoted, ANSI-C and backslash-escaped are literal.
    "echo \"$(date)\" 'rc=$?'",
    "awk '{print $?}' \"$(ls f)\"",
    'echo "$(date) \\$?"',
    'echo "\\$(date) rc=$?"',
    "echo $(date) $'rc=$?'",
    # The idiomatic capture: separate commands.
    "out=$(make test); rc=$?",
    "out=$(make test)\nrc=$?",
    'out=$(make test) || echo "failed: $?"',
    "x=$(true) && echo $?",
    "if out=$(make test); then echo $?; fi",
    'echo "$(true)" | grep y; echo $?',
    # Arithmetic is no substitution; process substitution sets no status.
    "echo $(( 1 + 1 )) rc=$?",
    'cat <(true) "rc=$?"',
    'tee >(cat) "rc=$?"',
    # The first substitution's own `$?` reads the previous command, in a
    # backtick a pattern's `)` included.
    'echo "$(echo in=$?)"',
    "echo `case x in x) echo $?;; esac`",
    # `$$?` is the PID and a literal `?`.
    'echo "$(date) $$?"',
    # A comment, and a subshell's own commands.
    "echo $(date) # rc=$?",
    "(true) && echo $?",
    # Text the walk cannot read is let through: unbalanced quotes, and a
    # nested `"` with ` #` in it, which the line split takes for a comment
    # and so leaves the walk inside a quote.
    'echo "$(date) rc=$?',
    'msg="$(git log -1 --format="%s #%h")"\nout=$(make test)\nrc=$?',
    # The fix the denial recommends.
    'make test > log 2>&1; rc=$?; echo "$(date) EXIT=$rc"',
    # With no substitution the wrapper never starts the guard, so the pipe
    # rule's array check does not read a quoted pattern naming the array.
    "grep -n '${PIPESTATUS' f.py; echo \"rc=$?\"",
    # Out of reach: the text cannot show which status was meant.
    'grep x f; basename "$(pwd)"; echo $?',
    # Out of reach: a substitution `lift_heredocs` replaces before the walk,
    # and a balanced nesting the line split cannot read.
    "echo \"$(cat <<'EOF'\nbody\nEOF\n) rc=$?\"",
    'echo "$(printf "it\'s") rc=$?"',
    # Out of reach by choice: compound commands, where both shells read the
    # substitution's status but the scan reads `&&` as a new command.
    '[[ "$(make test)" == x && $? -eq 0 ]]',
    "(( $(make test; echo 1) && $? == 0 ))",
]


@pytest.mark.parametrize("command", _SUBST_ALLOWED)
def test_status_reads_that_are_not_after_a_substitution_pass(
    command: str,
) -> None:
    assert not _denied(command)


@pytest.mark.parametrize(
    "command",
    [
        # Heredoc bodies are data, bare or inside a substitution.
        ("git commit -F - <<'EOF'\nNever write echo \"$(date) EXIT=$?\".\nEOF"),
        (
            "git commit -m \"$(cat <<'EOF'\n"
            'Never write echo "$(date) EXIT=$?".\n'
            'EOF\n)"'
        ),
    ],
)
def test_a_heredoc_body_quoting_the_pattern_is_data(command: str) -> None:
    assert not _denied(command)


def test_the_substitution_denial_names_the_fix() -> None:
    reason = deny_reason(_HOOK, 'make test; echo "$(date) EXIT=$?"')
    assert "rc=$?" in reason
    assert "command substitution" in reason


def test_antigravity_payload_denies_a_status_after_a_substitution() -> None:
    out = run_agy_command_hook(_HOOK, 'make test; echo "$(date) EXIT=$?"')
    parsed = json.loads(out)
    assert parsed["decision"] == "deny"
    assert "rc=$?" in parsed["reason"]
