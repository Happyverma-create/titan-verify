#!/usr/bin/env bash
set -e
D="$(cd "$(dirname "$0")/.." && pwd)/plugins/claude-code-ui"
mkdir -p ~/.config/BetterGravity/plugins ~/.config/BetterGravity/themes
cp -r "$D"/plugins/* ~/.config/BetterGravity/plugins/ 2>/dev/null || true
cp "$D"/themes/*.css ~/.config/BetterGravity/themes/ 2>/dev/null || true
echo "[OK] Claude Code UI plugin installed. Restart Antigravity."
