#!/bin/bash
# Cursor has no global instructions file; inject the shared AGENTS.md at session start.
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"
src="$HOME/.agents/AGENTS.md"
root=$(jq -r '.workspace_roots[0] // empty' 2>/dev/null)
# New worktrees don't carry the gitignored project notes; link them on session start.
[ -n "$root" ] && @@REFRESH@@ "$root" >/dev/null 2>&1 || true
# Repos wired with .cursor/rules/personal already load it as a rule; skip to avoid duplicating.
if [ ! -f "$src" ] || { [ -n "$root" ] && [ -e "$root/.cursor/rules/personal" ]; }; then
  echo '{}'
  exit 0
fi
awk 'BEGIN{fm=0} NR==1&&/^---$/{fm=1;next} fm&&/^---$/{fm=0;next} !fm' "$src" | jq -Rs '{additional_context: .}'
