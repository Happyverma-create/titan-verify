#!/usr/bin/env python3
"""Quick CLI to benchmark & run HyperDive V2 (fast turn-based OR Skydive-style live stream)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hyperdive_engine as hd

if len(sys.argv) < 3 or sys.argv[1] not in ("fast", "live"):
    print("Usage:")
    print("  ./hyperdive_cli.py fast \"<goal>\" [model=gemini-3.5-flash-lite]")
    print("  ./hyperdive_cli.py live \"<goal>\" [model=gemini-live-1]")
    raise SystemExit(1)

mode, goal = sys.argv[1], sys.argv[2]
if mode == "fast":
    model = sys.argv[3] if len(sys.argv) > 3 else "gemini-3.5-flash-lite"
    print(json.dumps(hd.run_hyperdive_gemini_loop(goal, model=model), indent=2))
else:
    model = sys.argv[3] if len(sys.argv) > 3 else "gemini-4-live"
    print(json.dumps(hd.run_hyperdive_live_stream(goal, model=model), indent=2))
