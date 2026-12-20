"""Exercise Studio and the UI bridge on private loopback ports in a disposable home."""

from __future__ import annotations

import importlib
import json
import os
import sys
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from register_mcp import register
from setup_orion import plugin


@contextmanager
def serve(handler: type[BaseHTTPRequestHandler]) -> Iterator[int]:
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        loop = threading.Thread(target=server.serve_forever, daemon=True)
        loop.start()
        try:
            yield server.server_port
        finally:
            server.shutdown()
            loop.join(timeout=3)


def request(port: int, path: str, body: dict[str, Any] | None = None, *, origin: str = "", code: int = 200) -> Any:
    conn = HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        headers = {"Origin": origin} if origin else {}
        conn.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body), headers)
        response = conn.getresponse()
        if not (response.status == code):
            raise AssertionError((response.status, path))
        return json.loads(response.read())
    finally:
        conn.close()


def main() -> None:
    if not __debug__:
        raise RuntimeError("Run with assertions enabled")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "antigravity_ui"))
    with tempfile.TemporaryDirectory(prefix="Orion UI ") as td:
        home = Path(td)
        keep = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "COMSPEC", "PATHEXT") if k in os.environ}
        os.environ.clear()
        os.environ.update(keep, HOME=td, USERPROFILE=td, APPDATA=td, LOCALAPPDATA=td, NO_PROXY="*")
        if not (Path.home().samefile(home)):
            raise AssertionError("Check failed: Path.home().samefile(home)")
        register(media=True)
        plugin(None)
        bridge = importlib.import_module("titan_mode_bridge")
        studio: Any = importlib.import_module("orion_web_gui")
        tv = home / ".titan-verify"
        tv.mkdir(exist_ok=True)
        modes = tv / "mode_models.json"
        original = b'{"intelligence":{"active_10":["custom/existing"],"primary":"custom/existing"}}'
        modes.write_bytes(original)
        rules = home / ".gemini/GEMINI.md"
        custom = "Preserve my rules.\n- **Execution Mode:** This line belongs to the user.\n"
        rules.write_text(custom, encoding="utf-8")
        with serve(bridge.ModeHandler) as port, serve(studio.StudioHandler) as ui:
            studio.BRIDGE_URL = f"http://127.0.0.1:{port}/mode"
            mode = {"mode": "intelligence", "effort": "max", "auto": False}
            request(port, "/mode", mode, origin="https://example.invalid", code=403)
            request(ui, "/api/state", origin="https://example.invalid", code=403)
            if not (rules.read_text(encoding="utf-8") == custom):
                raise AssertionError('Check failed: rules.read_text(encoding="utf-8") == custom')
            if not (request(port, "/mode", mode, origin="vscode-file://vscode-app")["at"] == "@intelligence"):
                raise AssertionError(
                    'Check failed: request(port, "/mode", mode, origin="vscode-file://vscode-app")["at"] == "@intelligence"'
                )
            if not (request(port, "/mode")["effort"] == "max"):
                raise AssertionError('Check failed: request(port, "/mode")["effort"] == "max"')
            if not (request(port, "/mode", mode)["mode"] == "intelligence"):
                raise AssertionError('Check failed: request(port, "/mode", mode)["mode"] == "intelligence"')
            content = rules.read_text(encoding="utf-8")
            if not (content.startswith(custom) and content.count("<!-- TITAN_UI_MODE_START -->") == 1):
                raise AssertionError(
                    'Check failed: content.startswith(custom) and content.count("<!-- TITAN_UI_MODE_START -->") == 1'
                )
            state = request(ui, "/api/state")
            if not (state["system"]["plugin_installed"] and state["system"]["bridge_active"]):
                raise AssertionError(
                    'Check failed: state["system"]["plugin_installed"] and state["system"]["bridge_active"]'
                )
            if "orion-intelligence" not in state["system"]["mcp_servers"]:
                raise AssertionError('Check failed: "orion-intelligence" in state["system"]["mcp_servers"]')
            if not (state["mode_models"] == json.loads(original) and modes.read_bytes() == original):
                raise AssertionError(
                    'Check failed: state["mode_models"] == json.loads(original) and modes.read_bytes() == original'
                )
        print("[OK] Studio, plugin, bridge and Fable 5.2 / Max mode, existing settings intact")


if __name__ == "__main__":
    main()
