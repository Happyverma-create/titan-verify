#!/usr/bin/env python3
import json, sys
from pathlib import Path
repo = Path(__file__).resolve().parent.parent
p = Path.home() / ".gemini/config/mcp_config.json"
p.parent.mkdir(parents=True, exist_ok=True)
cfg = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
s = cfg.setdefault("mcpServers", {})
for name, rel in (("orion-redteam", "antigravity_ui/orion_redteam_mcp.py"), ("extra-media", "antigravity_ui/extra_media_mcp.py")):
    f = repo / rel
    if f.is_file():
        s[name] = {"command": sys.executable, "args": [str(f)], "timeoutSeconds": 180}
p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
print(f"[OK] Registered MCP servers in {p}")
