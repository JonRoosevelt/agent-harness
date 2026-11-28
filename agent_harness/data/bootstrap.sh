#!/bin/sh
# Installs agent-harness, then restores this export: ./bootstrap.sh <this-zip> [import options]
# Override the source with AGENT_HARNESS_REPO (git url or path) and the install folder with AGENT_HARNESS_DIR.
set -eu
zip="${1:?usage: bootstrap.sh <export.zip> [import options]}"
shift
repo="${AGENT_HARNESS_REPO:-@@REPO@@}"
dir="${AGENT_HARNESS_DIR:-$HOME/.local/share/agent-harness}"
[ -n "$repo" ] || { echo "set AGENT_HARNESS_REPO to the agent-harness git url" >&2; exit 1; }

if command -v agent-harness >/dev/null 2>&1; then
  tool="agent-harness"
elif command -v git >/dev/null 2>&1; then
  [ -d "$dir/.git" ] || git clone -q "$repo" "$dir"
  tool="python3 $dir/bin/agent-harness"
else
  python3 -m pip install --user "git+$repo"
  tool="python3 -m agent_harness"
fi
exec $tool import "$zip" "$@"
