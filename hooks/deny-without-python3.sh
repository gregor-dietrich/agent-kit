# shellcheck shell=bash
# Sourced, never run, by the PreToolUse guard wrappers when `python3` is not
# on PATH: `. deny-without-python3.sh "$input"`, with the raw payload as its
# first argument. It prints the deny envelope hook_lib.deny() prints for the
# client that sent the payload and exits the sourcing wrapper with 0.
# Without it the wrapper would exit 127, which the clients treat as a
# non-blocking error, and the call would run unchecked. Below the Python
# floor every guard denies, naming it (hook_lib.py, FLOOR); a missing
# interpreter gets the same result. Bash writes the envelope because there
# is no interpreter to run hook_lib; the floor in the reason moves with
# hook_lib.FLOOR, pinned by tests/hooks/test_hooks_json.py. Sourced, so the
# payload never travels as an argument to an exec, whatever its size.
# It cannot parse the payload, so a malformed one that got past the
# wrapper's prefilter is denied too. Builtins only, and bash 3.2 syntax.

_reason="agent-kit's hooks need Python 3.10 or newer, but there is no python3 \
on PATH. Put one on PATH; until then this guard refuses each call that \
reaches it rather than letting it through unchecked."

# The bash counterpart of hook_lib.is_antigravity_payload.
case "$1" in
*'"hookEventName"'* | *'"conversationId"'* | *'"toolCall"'*)
	printf '{"decision": "deny", "reason": "%s"}\n' "$_reason"
	;;
*)
	printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", '
	printf '"permissionDecision": "deny", "permissionDecisionReason": "%s"}}\n' \
		"$_reason"
	;;
esac
exit 0
