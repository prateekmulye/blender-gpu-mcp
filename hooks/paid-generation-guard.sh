#!/bin/sh
# Bevel paid-generation guard: a PreToolUse hook for generation tools of any
# connected provider (Higgsfield, vidIQ, ElevenLabs and similar). It never
# blocks and never reads keys; it makes Claude Code ask the person first, so a
# generation that spends credits always has an explicit yes. Price quotes
# (quoteOnly true) pass through.
input=$(cat)
case "$input" in
  *'"quoteOnly":true'*|*'"quoteOnly": true'*|*'"quote_only":true'*|*'"quote_only": true'*) exit 0 ;;
esac
tool=$(printf '%s' "$input" | sed -n 's/.*"tool_name"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
[ -n "$tool" ] || tool="a generation tool"
reason="Bevel: ${tool} may spend paid credits. Approve only if you have seen the shot, the prompt, the files to upload and the quoted cost."
printf '{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"ask","permissionDecisionReason":"%s"}}\n' "$reason"
