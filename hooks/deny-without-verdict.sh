# shellcheck shell=bash
# Sourced, never run, by the PreToolUse guard wrappers when their Python step
# exits non-zero and so gave no verdict (python3 is missing or cannot run,
# or the guard crashed): `. deny-without-verdict.sh "$input" $?`, with the
# raw payload and the exit status. Prints the deny envelope hook_lib.deny()
# prints for the client that sent the payload, and exits the wrapper with 0.
# The wrapper holds Python's stdout back until it ends, so nothing a failing
# python3 printed stands beside the envelope. The floor, the envelopes and
# the client markers are copies of hook_lib's: change them together.
# Sourced, because a payload passed to an exec could exceed the argv limit.
# It cannot parse the payload, so a malformed one is denied too.
# Builtins only.

_python=$(type -P python3) || _python=missing
# The path goes into a JSON string.
_python=${_python//[\"\\[:cntrl:]]/_}
_reason="agent-kit's ${0##*/} ended without a verdict (exit status $2), so \
this call is refused unchecked: python3 is missing or cannot run, or the \
guard crashed. The hooks need Python 3.10 or newer; the python3 found here: \
$_python. Stop and show the user this message. Do not work around it, and do \
not disable the plugin yourself. The section Installing in agent-kit's README \
tells the user how to check that python3 and what to repair."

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
