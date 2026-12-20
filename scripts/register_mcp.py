"""Merge the Orion MCP entries without replacing unrelated client settings."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVERS = {
    "orion-intelligence": "orion_intelligence_mcp.py",
    "orion-redteam": "orion_redteam_mcp.py",
    "extra-media": "extra_media_mcp.py",
}


def replace_with_backup(path: Path, content: bytes) -> None:
    if path.is_symlink():
        raise ValueError(f"Refusing to replace a symbolic link. Use the real path for {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if path.exists() else None
    if old == content:
        print(f"Unchanged {path}")
        return
    if old is not None:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".bak", delete=False) as f:
            f.write(old)
            print(f"Backup {f.name}")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temporary = Path(f.name)
    try:
        temporary.write_bytes(content)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"Updated {path}")


def default_config() -> Path:
    base = Path.home() / ".gemini"
    primary = base / "config/mcp_config.json"
    alternate = base / "antigravity/mcp_config.json"
    if primary.is_file() and alternate.is_file() and not primary.samefile(alternate):
        raise ValueError("Two MCP files found. Pass --config with the path opened by your editor.")
    return alternate if alternate.is_file() else primary


def register(path: Path | None = None, *, media: bool = False) -> None:
    path = path or default_config()
    cfg = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    if not isinstance(cfg, dict) or not isinstance(cfg.setdefault("mcpServers", {}), dict):
        raise ValueError(f"Expected a JSON object containing an mcpServers object in {path}")
    servers = cfg["mcpServers"]
    for name, script in SERVERS.items():
        if name == "extra-media" and not media:
            continue
        target = ROOT / "antigravity_ui" / script
        if not target.is_file():
            raise FileNotFoundError(target)
        existing = servers.get(name, {})
        if not isinstance(existing, dict):
            raise ValueError(f"Invalid MCP entry for {name}")
        if any(k in existing for k in ("url", "serverUrl", "httpUrl")):
            raise ValueError(f"{name} is already a remote entry. Resolve the name conflict first.")
        servers[name] = {
            **existing,
            "command": sys.executable,
            "args": ["-X", "utf8", str(target)],
            "timeoutSeconds": existing.get("timeoutSeconds", 180),
        }
    replace_with_backup(path, (json.dumps(cfg, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--core-only", action="store_true", help="Omit optional media tools")
    options = parser.parse_args()
    register(options.config, media=not options.core_only)
