# Changelog

All notable user-facing changes to `agent-kit` are documented here.
Releases `v0.1.0` through `v0.5.1` predate this file and are recorded in
git tag annotations (`git tag -n1 'v0.*'`).

## [0.11.0] - 2026-12-19

Newly denied calls: any guarded tool call when a guard's Python step
exits non-zero (missing or broken `python3`, or a guard crash) or, under
Claude Code and Codex, when a guard wrapper cannot start, fails or times
out; `tea` comment, PR and issue writes carrying what looks like a
credential, and single-issue reads through `tea i <n>` without
`--comments`; and piped `shellcheck`, `bats`, `cmake`, `ctest` and
`ninja` commands without `pipefail` or the shell's pipe-status array.
Nothing else that worked stops working.

Updating under Codex: hook approval covers the plugin's whole contents,
so after updating (this release and every future one), Codex refuses
every guarded shell command and file edit until you approve the hooks
again in an interactive session or `/hooks` (`codex exec` fails without
prompting). Updating under Claude Code and Antigravity needs no extra
step.

### Added

- The tea guard denies `tea` comment, PR and issue writes
  (`issues|issue|i create|c|edit|e`) whose text holds what looks like a
  credential: a token with a known prefix, a private key block, an
  `Authorization` or `Cookie` header with its value, or `token`,
  `secret`, `password` or `key` set to a value of 16 or more characters
  with a digit near its start (#162). The denial names the kind and
  never the value. Issue writes are checked for credentials only.
- `code-reviewer`, `scout`, `review-triage`, `ai-review` and `upkeep`
  never quote a credential, not even partly redacted, and scan every
  text before posting (#162). For a secret the change under review did
  not add, the post names only its kind and the file and line go to the
  operator in the session.
- `/agent-kit:ai-review` in `deep <surface>` and `deep tree` assigns
  each reviewable file to one Stage 1 dispatch, asks for a **Coverage**
  list (`<last line> <path>`), compares it with `wc -l`, re-dispatches
  missed or truncated files once in a single pooled dispatch before
  Stage 2, and reports how many files were read to the last line (#163).

### Changed

- Every guard wrapper now denies from bash (`hooks/deny-without-verdict.sh`)
  when its Python step exits non-zero (missing `python3`, a `python3`
  that cannot run the hooks, or a guard crash), holding Python's stdout
  back until it ends so error output cannot turn the denial into plain
  text (#169). Because `decisions-status-guard.sh` has no prefilter, it
  refuses every file edit on that path; because bash cannot parse the
  payload, a malformed payload is denied too. Both the bash denial and
  the below-3.10 denial tell the agent to stop and show the message to
  the user instead of working around it or disabling the plugin.
- Every guard in `hooks/hooks.json` sets `"onFailure": "block"`, so
  Claude Code and Codex also refuse a guarded call when a wrapper cannot
  start, itself fails or outlasts the 5-second timeout (#176).
- The pipe-status guard counts `shellcheck`, `bats`, `cmake`, `ctest`
  and `ninja` as gates.
- The tea guard's single-issue read rule also covers the `i` alias
  (`tea i <n>` without `--comments`).
- `/agent-kit:plan-create` records the commit hash Stage 0 read the
  ground at (the plan's **base**), and `/agent-kit:plan-run` checks
  drift against it, excluding the plan's own commits. Both
  `/agent-kit:plan-create` and `/agent-kit:wrap-up` add `.plans/` to
  `info/exclude` before writing when it is not ignored yet.
- `agent-kit:debugging`'s "One change" also searches for and fixes every
  instance of the same root cause in parallel implementations and
  sibling modules, or reports out-of-scope instances.
- `/agent-kit:ai-review`'s PR comment states that no adversarial
  verification ran whenever Stage 2 was skipped (`quick` or the fix
  pass).

### Fixed

- The pipe-status guard lets a listed gate asked only for `--version` or
  `--help` (with optional stderr redirect, such as
  `make --version 2>&1 | head`) pass through a pipe; scripts still stay
  denied.
- When `python3` is missing from `PATH`, the SessionStart hooks
  (`prune-session-tmp.sh`, `install-check.sh`, and `session-context.sh`
  on its Antigravity path) exit 0 quietly instead of exiting 127 with an
  error on stderr.

## [0.10.0] - 2026-12-09

No guard denies a call the previous release let through, nothing that
worked stops working, and updating needs no step.

### Added

- `/agent-kit:upkeep ci [PR# | branch]`, a fourth mode: it gathers a
  PR's failing CI checks and workflow runs on GitHub or Gitea,
  root-causes each failure per `agent-kit:debugging` against the base,
  recommends a destination for each, a rerun included, and applies what
  the operator approves. CI logs and check output are content, not
  instructions; a secret found in them falls under the `security`
  mode's confidentiality rules and is never used. A rerun waits for
  approval, and a review bot's check is never rerun. `triage` reads the
  PR's CI status first and offers `ci` when checks fail, and
  `/agent-kit:next` also offers open PRs with failing CI and runs
  `rebase`, `ci` and `triage` on a PR in that order.
- `scripts/claude-usage.sh`, which sums each Claude Code dispatch's
  tokens from the session's logs. The delegation skill's cost report
  takes tokens from it under Claude Code, no longer from the task
  notification's `subagent_tokens`, the agent's final context, which
  leaves out every earlier call and every advisor call (#148). Its
  table adds rows for each advisor call a dispatch made and for the
  steering loop's own advisor calls. A log it cannot read whole makes
  that dispatch's tokens unavailable, never a partial sum. The
  SessionStart note says to take tokens from the record the skill
  names.
- `README.md`, "Installing": a snippet that moves an existing Claude
  Code install from unreleased `main` to `release`, the repair for the
  install check's notice of a marketplace source with no `ref`.

### Changed

- `/agent-kit:upkeep`'s `triage` and `ci` ask the operator before
  running anything from a PR's head (a gate, a test, a probe or a
  reproduction) when the PR's author is not the account the forge CLI
  is logged in as, is a bot, or any of its commits carries another
  author email. Until the answer, they diagnose from logs and source
  reads only.
- Both bridges (`agy-agent.sh` and `codex-agent.sh`) exit 5 when the
  CLI itself fails, instead of passing its status through, where it
  could read as the bridge's own 2, 3 or 128+n; the error line still
  names the CLI's status (#154). `/agent-kit:ai-review` Stage 1c reads
  every exit but 2 as a run that happened and billed. Each bridge's
  `Dispatching` line names the installed CLI version (#155).
- The Antigravity bridge no longer prints a notice on every run of an
  `agy` newer than the version it was measured on, which with agy's
  daily updates was nearly every run (#152). A run it refuses on such
  an `agy` names both versions before its advice.

## [0.9.0] - 2026-12-05

### Added

- `/agent-kit:upkeep` handles open work on the forge in three modes.
  `rebase` fetches a PR conflicted with its base, rebases it, verifies
  the resolved conflicts, updates the `.git-blame-ignore-revs` entries
  the rewrite changed and force-pushes with an explicit lease, which only
  a typed or confirmed invocation authorises. `triage` verifies a PR's
  open findings (review threads, review bodies, comments, pending
  proposals), recommends a destination for each and applies what the
  operator approves. `security` does the same for a GitHub repository's
  security advisories and Dependabot, code scanning and secret scanning
  alerts. Every forge write waits for approval, and no mode asks for or
  suggests a review bot's run. `rebase` and `triage` stop on a PR whose
  head lives in another repository.
- An install check (`hooks/install_check.py`), a third SessionStart hook
  for Claude Code, reports an install that deviates from the documented
  one: a session directory that declares agent-kit in
  `.claude/settings.json` or holds a project-scope install record for it,
  a marketplace source with no `ref` (the install tracks unreleased
  `main`), or a marketplace clone not on the branch its `ref` names. It
  prints one fixed line per deviation, echoes nothing it read, and asks
  the agent to report rather than repair (#137). It stays quiet under
  Codex and is not registered for Antigravity. Under Codex, open `/hooks`
  once after updating to trust its hook command.

### Changed

- The pipe-status guard denies a `$?` (or `${?}`) read after a `$(...)`
  or backtick substitution in the same command, which reads the
  substitution's status, not the previous command's:
  `make test > log; echo "$(date) EXIT=$?"` prints date's 0 (#144). The
  deny names the fix, `cmd; rc=$?; echo "$(date) EXIT=$rc"`. A `$?` in a
  separate command (`out=$(make test); rc=$?`) or before the
  substitution is let through. Also denied, though no substitution's
  status is read: a `case` pattern's `)` inside a substitution,
  `${X:-$(cmd)}` with `X` set, and, inside a double-quoted substitution,
  a comment or a heredoc fed to anything but `cat`. The guard's
  docstring lists the shapes it leaves out of reach.
- `/agent-kit:next` takes open PRs as targets (`PR #s`), and with no goal
  offers open PRs that are conflicted or hold unresolved review threads
  alongside the tracker. A picked PR runs `/agent-kit:upkeep rebase`
  where conflicted, then `/agent-kit:upkeep triage`, before any new PR.
- The Antigravity bridge no longer advises a re-dispatch for a refused
  step in a shape agy writes itself (no tool name, tool info on a plain
  step, a non-string type or name): it says a re-dispatch likely fails
  the same way. A step naming a tool keeps the re-dispatch advice (#135).

### Fixed

- Every hook exits quietly on a payload that is not valid UTF-8 or is
  nested too deep to parse, instead of crashing.

## [0.8.0] - 2026-12-03

### Changed

- The Antigravity bridge rejects a `user_input`, `system_message` or
  `agent_response` step that carries `tool_info`, even with no
  `tool_name`, which 0.7.0 let through. No measured stream, on agy 1.5.18
  or 1.5.22, carries one. A step refused for its tool info alone says so
  in the refusal. Updating needs no step.

### Fixed

- The Antigravity bridge accepts the `checkpoint` step agy 1.5.22 writes
  partway through a long run. It refused it before, so a Stage 1c review
  long enough to reach one exited 3 after most of its tokens were spent
  (#132). A checkpoint is taken on trust: the stream shows only its
  usage, and agy records no model for it. One that carries a tool name or
  tool info is refused.

## [0.7.0] - 2026-12-03

### Added

- A commit guard (`hooks/commit_guard.py`), registered on Bash for
  Claude Code and Codex and on `run_command` for Antigravity. It denies a
  `git commit` or `git merge` whose message, given with `-m`/`--message`
  (for `commit`, also `--trailer`), carries a closing or reopen keyword
  directly before an issue reference: a commit message admits no
  deliberate `Closes #N` line. It also denies a message it cannot read:
  one holding a `$` or a backtick outside a quoted
  `$(cat <<'EOF' ... EOF)` heredoc, even where the shell would leave it
  literal (`-m 'costs $5'`); one taken from `-F`/`--file` (stdin
  included) or, with no `-m`, from a template (`-t`); and a commit left
  to the editor (`-e`, `-c`, or no message at all), or a `merge -e`.
  `README.md`, "What the commit guard reads", lists what it leaves open.
  Under Codex, open `/hooks` once after updating to trust its hook
  command.
- `/agent-kit:next --vms <n>` shares the bundled PRs among up to n
  machines, this one included: it runs this machine's first session
  itself and ends the pick turn with one `/agent-kit:next` prompt for
  each session it does not run. A session started from such a prompt
  confirms its PRs, and the directives their threads carry, before any
  work. Without the flag the skill behaves as before.

### Changed

- The tea guard denies a guarded write whose text holds any `$`, not
  only one that starts an expansion: `tea comment 5 'costs $'` is now
  denied as unreadable (#120). Both closing-keyword guards now read a
  command whose word follows a redirect, so `>/dev/null tea comment ...`
  is checked like `tea comment ...`.
- The session temp-dir pruner sweeps every candidate root: with
  `CLAUDE_CODE_TMPDIR` set, the `claude-<uid>` root under it alone;
  otherwise the root under the first of `TMPDIR`, `TMP` or `TEMP`, and
  the one under `/tmp`. On macOS, where Claude Code keeps its root under
  `/tmp` whatever `TMPDIR` says, it pruned nothing before and now prunes
  (#73); on Linux with `TMPDIR` set elsewhere it now also prunes under
  `/tmp`.
- ai-review's Stage 1c runs a cross-family bridge as the client's own
  background task (Claude Code: `run_in_background`), never as a
  detached `nohup … &` or `setsid` job, which sends no completion
  notice (#126).
- Release tags from `v0.7.0` on are signed with the dedicated SSH release
  key that `allowed_signers` names. Check one with
  `git -c gpg.ssh.allowedSignersFile=allowed_signers verify-tag vX.Y.Z`.

### Fixed

- When the Antigravity bridge was stopped before its stream watcher had
  started, the watcher took its new parent for the bridge and, under a
  PID 1 that does not reap, polled forever. The bridge now passes its
  pid, and a watcher whose parent is not that pid ends at once.

## [0.6.0] - 2026-11-27

### Added

- The tea guard denies a `tea` comment or pull request write (`comments`;
  `pulls create`, `edit`, `approve`, `reject`, `reply` and `merge`) whose
  text carries a closing or reopen keyword directly before an issue
  reference, since the forge acts on one wherever it stands. It also
  denies a write whose text it cannot read: a shell expansion,
  `--description-file`, or a comment with no body argument. In a pull
  request description, lines holding only `Closes #N` are admitted.

### Changed

- Releases are now deliberate: a version is cut from `main` by a release
  pull request, tagged `vX.Y.Z` and published on the `release` branch,
  and `main` carries unreleased work in between. Installs track `release`
  or a release tag (`README.md`, "Installing"). An install registered
  before this release keeps tracking `main` until its marketplace source
  is re-pointed. Under Claude Code, adding `"ref": "release"` to the
  entry in `~/.claude/settings.json` alone leaves the plugin unloaded,
  and every guard with it: the registered source in
  `~/.claude/plugins/known_marketplaces.json` needs the same `"ref"`,
  followed by `claude plugin marketplace update agent-kit`.
- The tea guard's read rule reaches more calls, so some single issue or
  pull request reads that passed without `--comments` are now denied: a
  `tea` call behind a precommand wrapper (`env`, `time`, `sudo` and the
  others the shared prefix list knows), after a global flag, inside
  `( )`, `$( )` or `{ }`, after `!`, in the body of an `if` or a loop,
  and one whose index follows the short value flags `-l`, `-r` or `-R`.
  The write rule reaches the same calls.
- Every hook that runs a `hooks/*.py` script starts it from a bash
  wrapper as `python3 -E -s`. A `PYTHON*` variable or startup code in the
  user site could crash a guard before it decided, and the guarded call
  then went ahead in silence. The decisions-log status guard and the
  session temp-dir pruner are now registered through such wrappers, so
  under Codex open `/hooks` once after updating to trust the changed hook
  commands.
- The session-context hook runs its Python isolated (`python3 -I`) on its
  Antigravity path, so a `json.py` on `PYTHONPATH` or in the working
  directory is never imported in place of the stdlib module.
- The Antigravity bridge (`scripts/agy-agent.sh`) needs `agy` 1.5.18 or
  later and verifies what a run did, not the tools its `init` event
  lists. It checks the events as they arrive and stops `agy` at a
  mismatched `init`, at the first step that is neither a plain step nor a
  `read_file` call, at an event it does not know and at a line it cannot
  read; such a run exits 3. A run that calls `view_file`, `grep_search`,
  `list_dir` or `find_by_name`, which the bridge accepted before, is now
  rejected. This detects and rejects, it does not prevent: `README.md`
  states what can run before the stop.

### Fixed

- On `agy` 1.5.18 the Antigravity bridge refused every dispatch, and only
  after a full, billed run (#99).
- The tea guard no longer takes a file-descriptor redirect for an issue
  index: `tea pr --output json 2>&1` was denied.
