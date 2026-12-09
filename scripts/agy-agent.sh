#!/usr/bin/env bash

# Dispatch one agent-kit role that carries an Antigravity bridge model pin to
# `agy` headlessly, pinned, and hand back its answer only when the run's own
# event stream shows the pin took and the run called no tool but `read_file`.
#
# `agy` headless runs default to whatever model the user selected last, and a
# hand-built call proves neither which model ran nor what the run did. So this
# wrapper reads `agy-model` from `agents/<role>.md` (never a copy kept here),
# passes `--sandbox`, `--disable-slash-commands`, `--print-timeout`, and an
# inline `--settings` JSON object that allows `read_file(*)` and asks to deny
# writes, shell commands, MCP tools and URL fetches, streams the prompt via
# `--input-format stream-json` (avoiding ARG_MAX on large diffs), and VERIFIES
# the `stream-json` events `agy` writes.
#
# Verification requires exactly one `init` and one `result` event: `init.model`
# must equal the pin, `init.permission_mode` must equal `request-review`,
# every `step_update` must be a plain step (`user_input`, `system_message`,
# `agent_response`, `checkpoint`) with no tool name or tool info, or a
# `read_file` tool step, and `result` must report `status: "SUCCESS"` and a
# non-empty `response`. Any other event, and any non-blank line that is not
# a JSON object, fails the run: what it reports cannot be checked. A run
# violating any check exits 3 rather than handing back an unverified answer.
# `init.tools` is the CLI's whole registry on 1.5.18, whatever the settings
# say, and is not read.
#
# `init`, every step and every other line are checked as they arrive, by a
# watcher beside `agy`: a fault gets `agy` a SIGTERM before it does more. The
# checks always run again over the whole stream once `agy` has exited, and a
# run the watcher stopped exits 3 whatever they find.
#
# One accepted limit: this detects and rejects, it does not prevent. On 1.5.18
# the settings were measured to deny writes and shell commands, nothing else;
# web search and subagent tools ran under every deny rule tried, and other
# tools were not measured. A step is visible only once it has started, so a
# call of any tool the settings do not deny, and any call queued behind it,
# may run before the stop, a subagent's own calls never appear in the stream,
# and rejecting the run undoes none of it. Such a call can carry whatever
# `read_file` was able to read. Without a `timeout` binary the stop is a
# SIGTERM with no KILL behind it.
#
# A second accepted limit: in a long run agy 1.5.22 writes a `checkpoint`
# step, a context-compaction summary by its shape and by the release notes
# agy 1.5.23 embeds. The one measured showed none of its content in the
# stream, only its usage (8,842 output tokens), and neither the stream nor
# agy's own log names the model that wrote it. The bridge trusts it, as it
# trusts `agent_response`, not to be a tool call, and refuses one that
# carries a tool name or tool info. The 1.5.22 run was stopped at that step,
# so nothing after a checkpoint was measured.
#
# A third accepted limit, whatever the version: the check refuses an event,
# step type or tool it does not know, but a tool call that `agy` reports in a
# shape it accepts would pass it: as a plain step, in a `read_file` step's
# other fields, or in any field of an event that the check does not read.
#
# Before dispatching, this wrapper scans the target repository for repo-local
# executable Antigravity configs under `.agents`, `.agent`, `_agents`, `_agent`
# (`hooks.json`, `mcp_config.json`, `plugins.json`, `plugins/`) and refuses
# (exit 2) unless `AGY_AGENT_ALLOW_REPO_CONFIG=1` is set after reviewing them.
# Residual limitation: `agy 1.5.18` has no `--ignore-user-config` flag, so
# user-level Antigravity settings remain active.
#
# The user opts in, with one file that covers every project, by creating
# ${XDG_CONFIG_HOME:-$HOME/.config}/agent-kit/agy-bridge (a relative
# XDG_CONFIG_HOME is ignored per the XDG Base Directory Spec); its content is
# not read. Without it, `agy` is never called: the file is the user's consent
# to send the review prompt, and whatever `agy` chooses to read, to a second
# vendor. It lives outside every checkout, so no branch can grant it.
#
# The stream-json `init`, `step_update`, `result` and `usage` shapes parsed
# below were measured on the Antigravity CLI version named by MEASURED_VERSION
# below (the `checkpoint` step only on 1.5.22, in a run cut short at it);
# MIN_VERSION is the floor. A newer `agy` runs, and a run of it this bridge
# refuses names both versions before its advice. Every run names the
# installed version on its "Dispatching" line, as a datum, not a caveat.
#
# Usage:
#   agy-agent.sh <role> <prompt-file> [<transcript-file>]
#
# Run from anywhere inside the target project; its git top level is the
# directory `agy` works in. <role> names `agents/<role>.md` beside this script
# and must carry an `agy-model` pin: a role without one is not a bridge role
# and is refused. <prompt-file> holds the dispatch prompt; a fixed read-only
# preamble pointing `agy` at the role file goes before it. The final message
# of a verified run is printed on stdout; this wrapper's own status lines go
# to stderr. <transcript-file>, a path that must not exist yet, keeps `agy`'s
# raw `stream-json` output, and an ERROR raised after `agy` ran names it.
#
# Exit status:
#   0    the run finished and verified: the pin from `init`, every step, and
#        `agy`'s answer
#   2    usage error, failed precondition, user not opted in, repo-local
#        configs refused, or a pin key missing/malformed; `agy` did not run
#   3    the run did not verify: `init` absent, duplicated or mismatched, a
#        step, event or line outside what the check accepts, or no valid
#        answer from `agy`: discard. A mismatched `init` content, an
#        out-of-set step, an unknown event and a run the watcher stopped take
#        precedence over `agy`'s own status. A permission mismatch recurs
#        until the bridge or the CLI changes, so do not re-dispatch it; an
#        unknown event, an unreadable line the watcher stops at, and an
#        out-of-set step whose `step_type` and `tool_name` are not both
#        strings (a shape `agy` writes itself) likely recur too; a model
#        mismatch or any other out-of-set step may not. Of two out-of-set
#        steps, the first decides.
#   5    `agy` exited non-zero on its own, or (rarely) could not be
#        started; the error line names its status
#   124  the wall-clock bound stopped the run; 137 it had to be killed.
#        Under the bound, `timeout` passes `agy`'s own status through, so
#        an `agy` that itself exits 124 or 137 cannot be told from the
#        bound; either way `agy` ran. An accepted limit: only the error
#        line's advice to raise the bound may then be wrong
#   128+n  this wrapper got signal n (HUP, INT, TERM) and stopped `agy`
#
# Environment:
#   AGY_AGENT_TIMEOUT           bounds one dispatch in whole seconds (default
#                               7200), passed to `agy --print-timeout` and,
#                               when GNU `timeout` (`gtimeout`) is on PATH,
#                               also enforced externally.
#   AGY_AGENT_ALLOW_REPO_CONFIG set to 1 to allow repo-local Antigravity
#                               configs after confirming them.
#
# Portable down to bash 3.2 (stock macOS): no mapfile, no case-folding
# expansions, no associative arrays.

set -euo pipefail

USAGE='usage: agy-agent.sh <role> <prompt-file> [<transcript-file>]'
if [[ "${XDG_CONFIG_HOME:-}" == /* ]]; then
	CONFIG_HOME="$XDG_CONFIG_HOME"
else
	CONFIG_HOME="${HOME:-}/.config"
fi
OPT_IN="$CONFIG_HOME/agent-kit/agy-bridge"
MIN_VERSION='1.5.18'
# The newest version a complete stream-json run was measured on.
MEASURED_VERSION='1.5.18'
SETTINGS='{"permissions":{"allow":["read_file(*)"],"deny":["write_file(*)","command(*)","mcp(*)","read_url(*)","execute_url(*)","download_url(*)"]}}'

# One ERROR line, then any further arguments as indented continuations.
die() {
	printf 'ERROR: %s\n' "$1" >&2
	shift
	[[ $# -eq 0 ]] || printf '  %s\n' "$@" >&2
	exit 2
}

[[ $# -ge 2 && $# -le 3 ]] || die "$USAGE"
ROLE="$1"
PROMPT_FILE="$2"
TRANSCRIPT="${3:-}"

KIT="$(CDPATH='' cd -L -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -L)"
ROLE_FILE="$KIT/agents/$ROLE.md"

# Validated before the existence check, so no name walks out of agents/.
if [[ ! "$ROLE" =~ ^[a-z][a-z0-9-]*$ || ! -f "$ROLE_FILE" ]]; then
	die "unknown role: $ROLE (no $KIT/agents/<role>.md by that name)"
fi

if [[ ! -f "$PROMPT_FILE" || ! -r "$PROMPT_FILE" ]]; then
	die "prompt file is missing or unreadable: $PROMPT_FILE"
elif [[ ! -s "$PROMPT_FILE" ]]; then
	die "prompt file is empty: $PROMPT_FILE" \
		'An empty prompt still dispatches, and still bills.'
fi

# A fresh path only: an existing one would be truncated, or followed when
# a symlink, and the prompt itself would be emptied before it is read.
if [[ -n "$TRANSCRIPT" && (-e "$TRANSCRIPT" || -L "$TRANSCRIPT") ]]; then
	die "transcript path already exists: $TRANSCRIPT" \
		'Pass a path that does not exist yet.'
fi

TIMEOUT_SECONDS="${AGY_AGENT_TIMEOUT:-7200}"
if [[ ! "$TIMEOUT_SECONDS" =~ ^[1-9][0-9]*$ ]]; then
	die "AGY_AGENT_TIMEOUT must be a positive whole number of seconds;" \
		"got \"$TIMEOUT_SECONDS\"."
fi

ROOT="$(git rev-parse --show-toplevel 2> /dev/null)" ||
	die 'not inside a git repository; run from the target project.'

if [[ "$CONFIG_HOME" != /* || ! -f "$OPT_IN" ]]; then
	die "not opted in: $OPT_IN does not exist. Antigravity was not called." \
		'Create that file to let every project send reviews to Antigravity.'
fi

if [[ "${AGY_AGENT_ALLOW_REPO_CONFIG:-}" != "1" ]]; then
	REPO_CONFIGS=()
	for cfg_dir in .agents .agent _agents _agent; do
		for cfg_file in hooks.json mcp_config.json plugins.json; do
			cfg_path="$ROOT/$cfg_dir/$cfg_file"
			[[ ! -e "$cfg_path" && ! -L "$cfg_path" ]] ||
				REPO_CONFIGS+=("$cfg_dir/$cfg_file")
		done
		cfg_dir_path="$ROOT/$cfg_dir/plugins"
		[[ ! -d "$cfg_dir_path" && ! -L "$cfg_dir_path" ]] ||
			REPO_CONFIGS+=("$cfg_dir/plugins/")
	done
	if [[ "${#REPO_CONFIGS[@]}" -gt 0 ]]; then
		die "refusing repo-local Antigravity config(s) in $ROOT:" \
			"${REPO_CONFIGS[@]}" \
			'Review from a clean checkout, or set' \
			'AGY_AGENT_ALLOW_REPO_CONFIG=1 only after confirming them.'
	fi
fi

FIRST_LINE=""
IFS= read -r FIRST_LINE < "$ROLE_FILE" || true
[[ "${FIRST_LINE%$'\r'}" == --- ]] ||
	die "$ROLE_FILE: no frontmatter; line 1 is not ---."

# `key: value` from the frontmatter: the lines between the first two `---`.
# A value is passed to agy verbatim, so a quoted or commented one is
# refused here rather than after a billed run fails to verify.
pin() {
	local found value
	found="$(awk -v key="$1" '
		/^---[ \t\r]*$/ { if (++rules == 2) exit; next }
		rules == 1 && index($0, key ":") == 1 {
			value = substr($0, length(key) + 2)
			gsub(/^[ \t]+|[ \t\r]+$/, "", value)
			print "=" value
			exit
		}' "$ROLE_FILE")"
	if [[ -z "$found" && "$1" == agy-model ]]; then
		die "$ROLE_FILE has no agy-model key: the bridge runs only" \
			'roles that carry an Antigravity bridge model pin, and this role has none.'
	fi
	value="${found#=}"
	[[ -n "$value" ]] ||
		die "$ROLE_FILE: frontmatter key $1 missing or empty."
	[[ "$value" != *[\"\'#[:space:]]* ]] ||
		die "$ROLE_FILE: frontmatter key $1 is \"$value\";" \
			'write it bare: no quotes, comment or whitespace.'
	printf '%s' "$value"
}
MODEL="$(pin agy-model)"

PREAMBLE="Your role instructions are in $ROLE_FILE; read it in full. \
Its model: and tools: frontmatter, and any tool or shell guidance in its \
body, are replaced by this run's configuration. You run read-only: \
read_file is the only tool this run accepts. Any other tool call (shell, \
write, web search, URL fetch, MCP, subagent) ends the run and discards your \
answer. Do not commit, push or mutate tracker state."

command -v agy > /dev/null 2>&1 ||
	die 'agy is not installed or not on PATH.'
command -v python3 > /dev/null 2>&1 ||
	die 'python3 is not installed or not on PATH.'

# A floor: 1.5.18 is the oldest version whose tool steps were measured, so the
# step check cannot be trusted on an older agy CLI. A newer one than
# MEASURED_VERSION runs, and only a run this bridge refuses names it as
# newer; the "Dispatching" line names the installed version on every run.
INSTALLED_VERSION="$(agy --version 2> /dev/null | awk 'NF { print; exit }' || true)"
# Anything after X.Y.Z is ignored, by the floor and the newer-than check alike.
VERSION_RE='^([0-9]+)\.([0-9]+)\.([0-9]+)([^0-9].*)?$'
# older_than <a> <b>: true when dotted version <a> is older than <b>.
older_than() {
	local -a have want
	local i
	IFS=. read -r -a have <<< "$1"
	IFS=. read -r -a want <<< "$2"
	for i in 0 1 2; do
		((10#${have[i]} > 10#${want[i]})) && return 1
		((10#${have[i]} < 10#${want[i]})) && return 0
	done
	return 1
}
INSTALLED_CORE=""
if [[ "$INSTALLED_VERSION" =~ $VERSION_RE ]]; then
	INSTALLED_CORE="${BASH_REMATCH[1]}.${BASH_REMATCH[2]}.${BASH_REMATCH[3]}"
fi
if [[ -z "$INSTALLED_CORE" ]] || older_than "$INSTALLED_CORE" "$MIN_VERSION"; then
	die "agy reports \"$INSTALLED_VERSION\"; this wrapper needs" \
		"agy >= $MIN_VERSION. Upgrade Antigravity CLI."
fi

TIMEOUT_BIN=""
if command -v timeout > /dev/null 2>&1; then
	TIMEOUT_BIN=timeout
elif command -v gtimeout > /dev/null 2>&1; then
	TIMEOUT_BIN=gtimeout
fi

# Resolve a relative transcript path before `cd -- "$ROOT"` changes cwd.
if [[ -n "$TRANSCRIPT" && "$TRANSCRIPT" != /* ]]; then
	TRANSCRIPT="$(pwd -L)/$TRANSCRIPT"
fi

# Everything below holds the prompt, the agent's reasoning or its answer.
umask 077
WORKDIR="$(mktemp -d "${TMPDIR:-/tmp}/agy-agent.XXXXXX")"
trap 'rm -rf -- "$WORKDIR"' EXIT
AGY_PID=""
AGY_WAITED=""
# A signal stops agy too, rather than orphaning it, unless it was already
# waited for (its pid may be reused). `$!` is set the moment the launch below
# returns, before any trap can run, so in the window before AGY_PID is
# assigned no signal finds agy started but unknown (as in codex-agent.sh).
stop() {
	local pid="${AGY_PID:-${!:-}}"
	[[ -n "$AGY_WAITED" || -z "$pid" ]] || kill -TERM "$pid" 2> /dev/null || true
	exit $((128 + $1))
}
trap 'stop 1' HUP
trap 'stop 2' INT
trap 'stop 15' TERM

STREAM_FILE="${TRANSCRIPT:-$WORKDIR/stream.jsonl}"
STDERR_FILE="$WORKDIR/stderr"
MESSAGE_FILE="$WORKDIR/message"
INPUT_JSON="$WORKDIR/input.jsonl"

python3 -I -c '
import json, sys
preamble, prompt_path, out_path = sys.argv[1:4]
with open(prompt_path, encoding="utf-8", errors="replace") as fh:
    body = fh.read()
event = {"event": "user", "message": {"content": f"{preamble}\n\n{body}"}}
with open(out_path, "w", encoding="utf-8") as out:
    out.write(json.dumps(event) + "\n")
' "$PREAMBLE" "$PROMPT_FILE" "$INPUT_JSON" ||
	die "failed to encode prompt file: $PROMPT_FILE"

# One program for both uses, so the init and step checks exist once: `watch`
# stops agy at a bad init event, a bad step or any other line the check
# refuses, `verify` checks the whole finished stream. It is kept in a
# variable and run with `python3 -I -c`, so nothing the wrapper executes is
# ever written under WORKDIR.
IFS= read -r -d '' CHECK_SRC << 'PY' || true
import json
import os
import signal
import sys
import time

# Tuples: `in` then compares, and never raises on an unhashable JSON value.
ALLOWED_TOOLS = ("read_file",)
PLAIN_STEPS = ("user_input", "system_message", "agent_response", "checkpoint")
EVENTS = ("init", "step_update", "result")


def parse_event(line):
    try:
        obj = json.loads(line.strip())
    except (ValueError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def init_error(init, expected_model):
    """(kind, message) for an init content mismatch, None when it is fine."""
    model = init.get("model")
    if model != expected_model:
        return (
            "pin",
            f"pin mismatch on model: expected {expected_model!r}, "
            f"actual {model!r}",
        )
    perm_mode = init.get("permission_mode")
    if perm_mode != "request-review":
        return (
            "init",
            f"unexpected permission_mode {perm_mode!r}; "
            "expected 'request-review'",
        )
    return None


def step_error(step):
    """(kind, message) for a step outside the read-only set, else None.

    The kind is "step" for a step naming a tool, a string step_type and
    tool_name: the model chose that call, and a re-dispatch may not repeat
    it. Every other shape is one agy writes itself, so it gets "event".
    """
    if not isinstance(step, dict):
        return "event", "unreadable step_update event"
    step_type = step.get("step_type")
    tool_name = step.get("tool_name")
    plain = step_type in PLAIN_STEPS and tool_name is None
    if (plain and step.get("tool_info") is None) or (
        step_type == "tool" and tool_name in ALLOWED_TOOLS
    ):
        return None
    # A plain step with no tool name was refused for its tool info.
    info = ", tool_info present" if plain else ""
    chosen = isinstance(step_type, str) and isinstance(tool_name, str)
    return (
        "step" if chosen else "event",
        f"step outside the read-only set: step_type {step_type!r}, "
        f"tool_name {tool_name!r}{info}, "
        f"step_index {step.get('step_index')!r}",
    )


def event_error(obj):
    """(kind, message) for an event or line the check refuses, else None."""
    if obj is None:
        return "", "unreadable line in stream-json output"
    ev = obj.get("event")
    if ev not in EVENTS:
        return "event", f"unknown event {ev!r} in stream-json output"
    return step_error(obj.get("step_update")) if ev == "step_update" else None


def pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        # EPERM: the process exists but is not ours to signal. Only "no such
        # process" proves it is gone; anything else must not end the watch.
        pass
    return True


def watch(stream_path, expected_model, pid, wrapper):
    """TERM pid; exit 3 at a bad first init, 4 at a bad step, event or line.

    Otherwise return once pid is gone. Lines end at a newline only. The
    watch also ends when the wrapper is gone: a signalled wrapper exits
    without reaping agy, and a pid nobody reaps would look alive forever.
    The wrapper passes its pid: a watcher that starts after a signalled
    wrapper has exited would take its new parent for the wrapper.
    """
    pos = 0
    buf = b""
    seen = False
    while os.getppid() == wrapper and pid_alive(pid):
        try:
            with open(stream_path, "rb") as fh:
                fh.seek(pos)
                chunk = fh.read()
        except OSError:
            chunk = b""
        pos += len(chunk)
        *lines, buf = (buf + chunk).split(b"\n")
        for line in lines:
            text = line.decode("utf-8", errors="replace")
            if not text.strip():
                continue
            obj = parse_event(text)
            if obj is not None and obj.get("event") == "init" and not seen:
                seen = True
                init = obj.get("init")
                bad = isinstance(init, dict) and init_error(
                    init, expected_model
                )
                code = 3
            else:
                bad = event_error(obj)
                code = 4
            if bad:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    return
                sys.exit(code)
        time.sleep(0.1)


def verify(stream_path, expected_model, msg_path):
    init_obj = None
    init_count = 0
    result_obj = None
    result_count = 0
    bad_result_status = None
    bad_event = None
    with open(
        stream_path, encoding="utf-8", errors="replace", newline="\n"
    ) as fh:
        for line in fh:
            if not line.strip():
                continue
            obj = parse_event(line)
            fault = event_error(obj)
            # The first fault stands, but one with a kind replaces an
            # unreadable line: the kind is what outranks agy's own status.
            if fault and (not bad_event or (fault[0] and not bad_event[0])):
                bad_event = fault
            if obj is None:
                continue
            ev = obj.get("event")
            if ev == "init":
                init_count += 1
                if init_obj is None and isinstance(obj.get("init"), dict):
                    init_obj = obj["init"]
            elif ev == "result":
                result_count += 1
                res = obj.get("result")
                if isinstance(res, dict):
                    if result_obj is None:
                        result_obj = res
                    status = res.get("status")
                    if status != "SUCCESS" and bad_result_status is None:
                        bad_result_status = status

    tokens = None
    if isinstance(result_obj, dict):
        usage = result_obj.get("usage")
        if isinstance(usage, dict):
            tt = usage.get("total_tokens")
            if isinstance(tt, int) and not isinstance(tt, bool) and tt >= 0:
                tokens = tt

    print(f"TOKENS={tokens}" if tokens is not None else "TOKENS=UNAVAILABLE")

    mismatch = init_obj is not None and init_error(init_obj, expected_model)
    for fault in (mismatch, bad_event):
        if fault:
            print(f"ERR={fault[1]}")
            if fault[0]:
                print(f"KIND={fault[0]}")
            sys.exit(3)

    if init_count == 0 or init_obj is None:
        print("ERR=no init event in stream-json output")
        sys.exit(3)

    if init_count != 1:
        print(f"ERR=unexpected init event count: {init_count}; expected 1")
        sys.exit(3)

    if result_count == 0 or result_obj is None:
        print("ERR=no result event in stream-json output")
        sys.exit(3)

    if result_count != 1:
        print(f"ERR=unexpected result event count: {result_count}; expected 1")
        sys.exit(3)

    if bad_result_status is not None:
        print(f"ERR=result status is {bad_result_status!r}, not SUCCESS")
        sys.exit(3)

    res_status = result_obj.get("status")
    if res_status != "SUCCESS":
        print(f"ERR=result status is {res_status!r}, not SUCCESS")
        sys.exit(3)

    response = result_obj.get("response")
    if not isinstance(response, str) or not response.strip():
        print("ERR=empty response in result event")
        sys.exit(3)

    with open(msg_path, "w", encoding="utf-8") as out:
        out.write(response)


cmd = sys.argv[1:2]
if cmd == ["watch"] and len(sys.argv) == 6:
    watch(sys.argv[2], sys.argv[3], int(sys.argv[4]), int(sys.argv[5]))
elif cmd == ["verify"] and len(sys.argv) == 5:
    verify(*sys.argv[2:5])
else:
    sys.exit(2)
PY

# Created now, after every cheap refusal and before anything is spent.
{ : > "$STREAM_FILE"; } 2> /dev/null ||
	die "transcript path is not writable: $STREAM_FILE"

printf 'Dispatching %s to Antigravity (agy %s): model %s,\n' \
	"$ROLE" "$INSTALLED_VERSION" "$MODEL" >&2
printf '  sandboxed, every step checked, in %s\n' "$ROOT" >&2

if [[ -n "$TIMEOUT_BIN" ]]; then
	AGY_CMD=("$TIMEOUT_BIN" -k 30 "$TIMEOUT_SECONDS" agy)
else
	AGY_CMD=(agy)
fi

cd -- "$ROOT"
STATUS=0
WATCH_STATUS=0
"${AGY_CMD[@]}" \
	--input-format stream-json \
	--output-format stream-json \
	--model "$MODEL" \
	--sandbox \
	--disable-slash-commands \
	--print-timeout "${TIMEOUT_SECONDS}s" \
	--settings "$SETTINGS" \
	< "$INPUT_JSON" > "$STREAM_FILE" 2> "$STDERR_FILE" &
AGY_PID=$!
# Under `timeout`, AGY_PID is timeout's, which forwards TERM to agy. The
# watcher exits 3 after TERMing agy at a bad init, 4 at a bad step, event or
# line, and 0 once agy is gone; any other status is a crash, which loses the
# early stop for the rest of the run: the verification below still decides
# the outcome. It is never signalled: it ends within a poll of agy, or of
# this wrapper.
python3 -I -c "$CHECK_SRC" watch "$STREAM_FILE" "$MODEL" "$AGY_PID" "$$" \
	> /dev/null 2>&1 &
WATCH_PID=$!
wait "$AGY_PID" || STATUS=$?
AGY_WAITED=1
wait "$WATCH_PID" || WATCH_STATUS=$?
case "$WATCH_STATUS" in
	0 | 3 | 4) ;;
	*)
		printf 'NOTE: the stream watcher failed (status %s); this run had no early stop.\n' \
			"$WATCH_STATUS" >&2
		;;
esac

fail() {
	local status="$1"
	shift
	printf 'ERROR: %s\n' "$1" >&2
	shift
	[[ $# -eq 0 ]] || printf '  %s\n' "$@" >&2
	[[ -z "$TRANSCRIPT" ]] ||
		printf '  agy transcript: %s\n' "$TRANSCRIPT" >&2
	if [[ -s "${STDERR_FILE:-}" ]]; then
		printf '  agy stderr:\n' >&2
		awk 'NR <= 20 { print "    " $0 }' "$STDERR_FILE" >&2
	fi
	exit "$status"
}

# Add to DETAILS, for a run this bridge refuses, a sentence naming both versions
# when agy is newer than MEASURED_VERSION: there it may have written a shape
# the check never saw. agy's own failure is not this bridge's refusal.
add_newer_than_measured() {
	older_than "$MEASURED_VERSION" "$INSTALLED_CORE" || return 0
	DETAILS+=(
		"The installed agy ($INSTALLED_VERSION) is newer than $MEASURED_VERSION,"
		'the newest version a complete run was measured on.'
	)
}

# The value of KEY= in the verify output; the value may itself contain `=`.
field() {
	awk -v key="$1" '
		index($0, key "=") == 1 { print substr($0, length(key) + 2); exit }
	' "$VERIFY_OUT"
}

VERIFY_OUT="$WORKDIR/verify"
VERIFY_STATUS=0
python3 -I -c "$CHECK_SRC" verify "$STREAM_FILE" "$MODEL" "$MESSAGE_FILE" \
	> "$VERIFY_OUT" || VERIFY_STATUS=$?

TOKENS="$(field TOKENS)"
if [[ "$TOKENS" =~ ^[0-9]+$ ]]; then
	printf 'tokens used (normalised): %s\n' "$TOKENS" >&2
else
	printf 'tokens unavailable; never estimate.\n' >&2
fi

# A fault that carries a KIND (init content, an out-of-set step or event)
# outranks agy's own status (a TERMed agy exits non-zero) whether or not the
# watcher saw it first, and a run the watcher stopped exits 3 whatever verify
# names.
KIND="$(field KIND)"
if [[ -n "$KIND" || "$WATCH_STATUS" -eq 3 || "$WATCH_STATUS" -eq 4 ]]; then
	DETAILS=()
	add_newer_than_measured
	[[ "$WATCH_STATUS" -ne 3 ]] ||
		DETAILS+=('Sent agy SIGTERM at its init event.')
	[[ "$WATCH_STATUS" -ne 4 ]] ||
		DETAILS+=('Sent agy SIGTERM at the line the check refused.')
	if [[ "$KIND" == step || "$KIND" == event || "$WATCH_STATUS" -eq 4 ]]; then
		DETAILS+=(
			'A tool call may already have run, and rejecting the run does not undo'
			'it: the settings were measured to deny only writes and shell commands.'
		)
	fi
	if [[ "$KIND" == init ]]; then
		# Deterministic for the installed agy: say so.
		DETAILS+=(
			"The installed agy ($INSTALLED_VERSION) reports this in its init event,"
			'so a re-dispatch fails the same way and bills again. Do not re-dispatch:'
			'the bridge stays unavailable until it or the installed agy changes.'
		)
	elif [[ "$KIND" == event || (-z "$KIND" && "$WATCH_STATUS" -eq 4) ]]; then
		# An unknown event, a step in a shape agy writes itself, or a whole
		# line the watcher could not read: what the CLI writes, not what
		# the model chose.
		DETAILS+=(
			"The installed agy ($INSTALLED_VERSION) itself wrote what this bridge"
			'refused, so a re-dispatch likely fails the same way. Discard the result.'
		)
	else
		DETAILS+=('Discard the result and re-dispatch.')
	fi
	ERR_MSG="$(field ERR)"
	fail 3 "${ERR_MSG:-the run did not verify against $ROLE_FILE}" \
		"${DETAILS[@]}"
fi

if [[ -n "$TIMEOUT_BIN" ]] && ((STATUS == 124 || STATUS == 137)); then
	fail "$STATUS" "agy exited $STATUS." \
		"Most likely the $TIMEOUT_SECONDS-second bound (137: killed" \
		'after ignoring TERM, or the OOM killer). Raise' \
		'it with AGY_AGENT_TIMEOUT=<seconds>.'
fi
[[ "$STATUS" -eq 0 ]] || fail 5 "agy exited $STATUS."

if [[ "$VERIFY_STATUS" -ne 0 ]]; then
	DETAILS=()
	add_newer_than_measured
	DETAILS+=('Discard the result and re-dispatch.')
	ERR_MSG="$(field ERR)"
	fail 3 "${ERR_MSG:-the run did not verify against $ROLE_FILE}" \
		"${DETAILS[@]}"
fi

printf 'Pin and read-only steps verified from the stream-json events.\n' >&2
cat -- "$MESSAGE_FILE"
