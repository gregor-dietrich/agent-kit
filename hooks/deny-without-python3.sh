# shellcheck shell=bash
# Sourced, never run, by the PreToolUse guard wrappers when `python3` is not
# on PATH: `. deny-without-python3.sh "$input"`, with the raw payload as its
# first argument. Prints the deny envelope hook_lib.deny() prints for the
# client that sent the payload, and exits the wrapper with 0. The floor, the
# envelopes and the client markers are copies of hook_lib's: change them
# together. Sourced, because a payload passed to an exec could exceed the
# argv limit. It cannot parse the payload, so a malformed one is denied too.
# Builtins only.

_reason="agent-kit's hooks need Python 3.10 or newer, but there is no python3 \
on PATH. Ask the user to install it; until then this guard refuses each \
call that reaches it rather than letting it through unchecked."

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
