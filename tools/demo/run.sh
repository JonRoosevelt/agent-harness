#!/bin/sh
# Regenerates docs/images/*.png: drives `agent-harness setup` in a throwaway container, renders the screens to HTML,
# screenshots them with headless Chrome. Needs docker and Chrome or Chromium on the host; pngquant is used when present.
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
OUT="$ROOT/tools/demo/out"
IMAGES="$ROOT/docs/images"

CHROME=${CHROME:-}
for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" google-chrome chromium chromium-browser; do
  [ -n "$CHROME" ] && break
  if [ -x "$c" ]; then CHROME=$c; elif command -v "$c" >/dev/null 2>&1; then CHROME=$(command -v "$c"); fi
done
[ -n "$CHROME" ] || { echo "no Chrome or Chromium found; set CHROME=/path/to/browser" >&2; exit 1; }

rm -rf "$OUT" && mkdir -p "$OUT" "$IMAGES"
docker build -q -t agent-harness-demo -f "$ROOT/tools/demo/Dockerfile" "$ROOT"
docker run --rm -v "$OUT:/out" agent-harness-demo

for page in "$OUT"/*.html; do
  name=$(basename "$page" .html)
  size=$(sed -n 's/.*name="demo-size" content="\([0-9]*\),\([0-9]*\)".*/\1,\2/p' "$page")
  "$CHROME" --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=2 \
    --window-size="$size" --screenshot="$IMAGES/$name.png" "file://$page" >/dev/null 2>&1
  if command -v pngquant >/dev/null 2>&1; then pngquant --force --quality 85-100 --output "$IMAGES/$name.png" "$IMAGES/$name.png"; fi
done
ls -l "$IMAGES"
echo "screen text for the privacy check: $OUT/*.txt"
