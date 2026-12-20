#!/usr/bin/env bash
set -eu
root="$(cd "$(dirname "$0")/.." && pwd)"
python3 -B "$root/scripts/setup_orion.py" plugin
echo "[OK] Restart Antigravity to load the BetterGravity plugin."
