# shellcheck shell=bash
# Sourced, never run, by the PreToolUse guard wrappers when their Python step
# exits non-zero and so gave no verdict (python3 is missing or cannot run,
# or the guard crashed): `. deny-without-verdict.sh "$input" $?`, with the
# raw payload and the exit status. Prints the deny envelope hook_lib.deny()
# prints for the client that sent the payload, and exits the wrapper with 0:
# on any other status but 2 Claude Code lets the call proceed. The floor,
# the envelopes and the client markers are copies of hook_lib's: change them
# together. Sourced, because a payload passed to an exec could exceed the
# argv limit. It cannot parse the payload, so a malformed one is denied too.
# Builtins only.

_reason="agent-kit's guard ended without a verdict (exit status $2): python3 \
is missing or cannot run, or the guard crashed. The hooks need Python 3.10 \
or newer. Ask the user to run python3 --version in a terminal outside this \
session. If it fails or is older, Python needs installing or repairing; if \
it is 3.10 or newer, the guard has a bug: report it, and disable the \
agent-kit plugin until it is fixed. Until then this guard refuses a call it \
cannot judge rather than letting it through unchecked."

# Antigravity's keys; a string value is never followed by a colon.
case "$1" in
*'"hookEventName":'* | *'"conversationId":'* | *'"toolCall":'*)
	printf '{"decision": "deny", "reason": "%s"}\n' "$_reason"
	;;
*)
	printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", '
	printf '"permissionDecision": "deny", "permissionDecisionReason": "%s"}}\n' \
		"$_reason"
	;;
esac
exit 0
