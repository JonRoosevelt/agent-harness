#!/bin/bash
# User hooks run from ~/.cursor, so the repo has to come from the hook payload.
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"
command -v code-review-graph >/dev/null 2>&1 || exit 0
command -v jq >/dev/null 2>&1 || exit 0

input=$(cat)

case "${1:-}" in
  update)
    file=$(echo "$input" | jq -r '.file_path // empty')
    [ -n "$file" ] || exit 0
    repo=$(git -C "$(dirname "$file")" rev-parse --show-toplevel 2>/dev/null) || exit 0
    code-review-graph update --skip-flows --repo "$repo" >/dev/null 2>&1
    ;;
  status)
    root=$(echo "$input" | jq -r '.workspace_roots[0] // empty')
    [ -n "$root" ] || exit 0
    repo=$(git -C "$root" rev-parse --show-toplevel 2>/dev/null) || exit 0
    status=$(cd "$repo" && code-review-graph status 2>/dev/null) || exit 0
    jq -n --arg ctx "code-review-graph status:
$status" '{additional_context: $ctx}'
    ;;
esac
exit 0
