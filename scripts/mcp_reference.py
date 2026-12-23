"""Build the portable tool reference by querying the release's local MCP servers."""

from __future__ import annotations

import argparse
import json
import os
import subprocess  # nosec B404
import sys
import tempfile
from typing import Any

from register_mcp import ROOT, SERVERS


def describe(service: str, folder: str) -> list[dict[str, Any]]:
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "COMSPEC", "PATHEXT") if k in os.environ}
    env.update(HOME=folder, USERPROFILE=folder, TEMP=folder, TMP=folder, APPDATA=folder, LOCALAPPDATA=folder)
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    result = subprocess.run(  # nosec B603
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "antigravity_ui" / SERVERS[service])],
        cwd=folder,
        env=env,
        input=json.dumps(req) + "\n",
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    tools: list[dict[str, Any]] = json.loads(result.stdout)["result"]["tools"]
    if len({t["name"] for t in tools}) != len(tools):
        raise ValueError(f"Duplicate tool in {service}")
    return sorted(tools, key=lambda t: str(t["name"]))


def render() -> str:
    lines = [
        "# McCarthy V15 — based on Cathy Architecture MCP tool reference",
        "",
        "[Installation, budgets and examples](../README.md) · [Intelligence](#orion-intelligence) · "
        "[Red-Team](#orion-redteam) · [Optional media](#extra-media)",
        "",
        "Each table comes from the server's `tools/list` response. Required fields are the minimum declared by the "
        "schema. Some combinations need more evidence to verify an answer. Use `tools/list` for types and defaults. "
        "Only run trusted code. Provider and media tools can send data outside your computer.",
        "",
        "With a background job, pass its ID to `orion_job_status` on the originating server. "
        "A server restart clears its in-memory job list.",
        "",
    ]
    with tempfile.TemporaryDirectory(prefix="Orion reference ") as folder:
        for service in SERVERS:
            tools = describe(service, folder)
            lines.extend(
                [f"## {service}", "", f"{len(tools)} tools", "", "| Tool | Required | Optional |", "|---|---|---|"]
            )
            for tool in tools:
                schema = tool["inputSchema"]
                required = set(schema.get("required", []))
                optional = set(schema.get("properties", {})) - required
                req = ", ".join(f"`{key}`" for key in sorted(required)) or "—"
                opt = ", ".join(f"`{key}`" for key in sorted(optional)) or "—"
                lines.append(f"| `{tool['name']}` | {req} | {opt} |")
            lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    output = ROOT / "docs/MCP.md"
    text = render()
    if parser.parse_args().check:
        if output.read_text(encoding="utf-8") != text:
            sys.exit("Refresh docs/MCP.md with python scripts/mcp_reference.py")
        print("[OK] All tool names and declared inputs match docs/MCP.md")
    else:
        output.write_text(text, encoding="utf-8")
