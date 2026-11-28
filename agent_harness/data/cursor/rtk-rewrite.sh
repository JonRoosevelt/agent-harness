#!/bin/bash
# rtk answers "ask" on every rewrite; dropping it leaves approval to Cursor's own settings.
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"
command -v rtk >/dev/null 2>&1 || { echo '{}'; exit 0; }
rtk hook cursor | jq -c 'del(.permission)' 2>/dev/null || echo '{}'
