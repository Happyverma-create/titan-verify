#!/usr/bin/env bash
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
URL="http://127.0.0.1:50889"
if ! curl -sS --max-time 1 "$URL/api/state" >/dev/null 2>&1; then
  nohup python3 -u "$DIR/antigravity_ui/orion_web_gui.py" </dev/null >/tmp/orion_web_gui.log 2>&1 &
  sleep 0.7
fi
echo "[OK] Orion V9 Setup Studio running at $URL"
command -v xdg-open >/dev/null 2>&1 && nohup xdg-open "$URL" </dev/null >/dev/null 2>&1 &
