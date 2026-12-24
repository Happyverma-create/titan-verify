"""Portable, opt-in McCarthy setup for a permanent extracted release folder."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path

from register_mcp import ROOT, SERVERS, register, replace_with_backup


def plugin(destination: Path | None) -> None:
    package = ROOT / "plugins/claude-code-ui"
    if destination is None:
        base = Path(os.environ["APPDATA"]) if os.name == "nt" else Path.home() / ".config"
        if sys.platform == "darwin":
            base = Path.home() / "Library/Application Support"
        destination = base / "BetterGravity"
    files = ["plugins/titan-mode-switcher/" + name for name in ("index.js", "plugin.json")]
    files.extend(["themes/claude-dark.css", "themes/claude-light.css"])
    contents = {f: (package / f).read_bytes() for f in files}
    for relative, data in contents.items():
        if not (destination / relative).resolve().is_relative_to(destination.resolve()):
            raise ValueError("A plugin path points outside the selected folder")
        replace_with_backup(destination / relative, data)


def check() -> None:
    """Use real stdio with an empty home and an explicit zero-request solve."""
    with tempfile.TemporaryDirectory(prefix="Orion check ") as folder:
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "COMSPEC", "PATHEXT") if k in os.environ}
        env.update(
            HOME=folder,
            USERPROFILE=folder,
            APPDATA=folder,
            LOCALAPPDATA=folder,
            TMP=folder,
            TEMP=folder,
            PYTHONUTF8="1",
            PYTHONDONTWRITEBYTECODE="1",
        )
        for service, count in (("orion-intelligence", 42), ("orion-redteam", 3)):
            requests: list[dict[str, object]] = [
                {
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "orion-setup", "version": "15.1.0"},
                    },
                },
                {"method": "tools/list"},
            ]
            if service == "orion-intelligence":
                requests.append(
                    {
                        "method": "tools/call",
                        "params": {
                            "name": "adaptive_solve",
                            "arguments": {
                                "task": "Integer successor",
                                "kind": "code",
                                "drafts": ["print(0)", "print(int(input())+1)"],
                                "local_only": True,
                                "limits": {"max_requests": 0},
                                "background": False,
                                "expected_outputs": {"3": "4"},
                                "holdout_outputs": {"9": "10"},
                            },
                        },
                    }
                )
            lines = "".join(json.dumps({"id": i, "jsonrpc": "2.0", **r}) + "\n" for i, r in enumerate(requests, 1))
            cmd = [sys.executable, "-B", str(ROOT / "antigravity_ui" / SERVERS[service])]
            response = subprocess.run(
                cmd,
                input=lines,
                cwd=folder,
                env=env,
                capture_output=True,  # nosec B603
                encoding="utf-8",
                timeout=45,
                check=True,
            )
            data = [json.loads(line)["result"] for line in response.stdout.splitlines()]
            tools = {t["name"] for t in data[1]["tools"]}
            if len(tools) != count or data[0]["serverInfo"]["name"] != service:
                raise RuntimeError(f"Unexpected service or tool count for {service}")
            print(f"[OK] {service} / {count} tools")
            if service == "orion-intelligence":
                result = json.loads(data[2]["content"][0]["text"])
                if (
                    result.get("verified") is not True
                    or result["usage"]["requests"] != 0
                    or result["holdout"]["candidate"]["passed"] != 1
                ):
                    raise RuntimeError("Local holdout or provider budget check failed")
                print("[OK] Verified integer successor / 0 provider requests")
    for name in ("g++", "clang++", "rustc", "node", "ffmpeg"):
        print(f"Optional {name} / {shutil.which(name) or 'not found'}")


def main() -> int:
    if sys.version_info < (3, 10):  # noqa: UP036 - launched directly from the ZIP
        raise RuntimeError("Install Python 3.10 or newer")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("check")
    commands.add_parser("banner", help="Reinstall and enable your saved sidebar profile")
    mcp = commands.add_parser("register")
    mcp.add_argument("--config", type=Path)
    mcp.add_argument("--media", action="store_true")
    commands.add_parser("plugin").add_argument("--destination", type=Path)
    commands.add_parser("bridge")
    commands.add_parser("studio")
    args = parser.parse_args()
    command = args.command
    if not command:
        print(
            "McCarthy V15 — based on Cathy Architecture / choose one action\n"
            "1  Check both servers locally (no keys or setup needed)\n"
            "2  Register Intelligence and Red-Team in your MCP config\n"
            "3  Install the optional BetterGravity plugin and themes\n"
            "4  Start the mode bridge (can update GEMINI.md when modes change)\n"
            "5  Start Setup Studio (open http://127.0.0.1:50889 in a browser)\n"
            "0  Exit"
        )
        choice = input("Choice > ").strip()
        if choice == "0":
            return 0
        if choice not in ("1", "2", "3", "4", "5"):
            raise ValueError("Choose a number from 0 to 5")
        command = ("check", "register", "plugin", "bridge", "studio")[int(choice) - 1]
    if command == "check":
        check()
    elif command == "banner":
        sys.path.insert(0, str(ROOT / "antigravity_ui"))
        from orion_web_gui import repair_ultra_banner
        repair_ultra_banner()
        print("Restored the saved banner. Reload Antigravity to load the updated plugin.")
    elif command == "register":
        register(getattr(args, "config", None), media=getattr(args, "media", False))
    elif command == "plugin":
        plugin(getattr(args, "destination", None))
    else:
        script = "titan_mode_bridge.py" if command == "bridge" else "orion_web_gui.py"
        print("Press Ctrl+C to stop this service.", flush=True)
        return subprocess.call([sys.executable, "-X", "utf8", "-u", str(ROOT / "antigravity_ui" / script)])  # nosec B603
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        sys.exit(f"Setup failed. {exc}")
