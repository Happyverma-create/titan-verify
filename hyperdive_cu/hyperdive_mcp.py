#!/usr/bin/env python3
"""Standalone Stdio MCP Server for HyperDive V9."""
import json
from functools import lru_cache
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hyperdive_engine as hd

TOOLS = [
    {"name": "hyperdive_browser_tab", "description": "Switch to, close, or reopen a specific numbered browser tab (1..8, 9=last).", "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["new", "close", "switch", "reopen"]}, "index": {"type": "integer"}, "browser": {"type": "string"}}, "required": ["action"]}},
    {"name": "hyperdive_hud", "description": "Control HyperDive floating cloud HUD (type, guide, checklist, resize, recolor, move, interactive).", "inputSchema": {"type": "object", "properties": {"action": {"type": "string"}, "title": {"type": "string"}, "text": {"type": "string"}, "theme": {"type": "string"}, "preset": {"type": "string"}}, "required": ["action"]}},
    {"name": "hyperdive_mark", "description": "Place or clear glowing visual guidance markers on screen.", "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["add", "clear", "list"]}, "shape": {"type": "string"}, "target": {"type": "string"}, "label": {"type": "string"}, "color": {"type": "string"}}, "required": ["action"]}},
    {"name": "hyperdive_select_copy", "description": "Visibly select/highlight text on screen with HyperDive AI cursor and copy it to clipboard.", "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}, "copy": {"type": "boolean"}}}},
    {"name": "hyperdive_cdp_mode", "description": "Switch between default (normal signed-in browser) and cdp (local CDP on 127.0.0.1:9222).", "inputSchema": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["default", "cdp"]}}, "required": ["mode"]}},
    {"name": "hyperdive_cursor_mode", "description": "Switch between default (Normal Hybrid) and purecursor (30Hz Live Hover-Lock) cursor modes.", "inputSchema": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["default", "purecursor"]}}, "required": ["mode"]}},
    {"name": "hyperdive_speed_mode", "description": "Switch HyperDive speed mode between fast (HyperBlitz), balanced, or precision.", "inputSchema": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["fast", "balanced", "precision"]}}}},
    {"name": "hyperdive_memory", "description": "Inspect, recall, teach, or clear HyperDive persistent NeuroCache self-learning memory.", "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["summary", "recall", "learn", "clear"]}, "query": {"type": "string"}, "trigger": {"type": "string"}, "lesson": {"type": "string"}}, "required": ["action"]}},
    {"name": "hyperdive_web_fetch", "description": "Fetch and extract clean readable text from any webpage URL in <1s.", "inputSchema": {"type": "object", "properties": {"url": {"type": "string"}, "max_chars": {"type": "integer"}}, "required": ["url"]}},
    {"name": "hyperdive_task", "description": "Inspect, steer, list, or cancel concurrent background tasks.", "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["status", "list", "steer", "cancel"]}, "task_id": {"type": "string"}, "instruction": {"type": "string"}}, "required": ["action"]}},
    {"name": "hyperdive_github", "description": "Instant deterministic GitHub tab nav, search, file finder, or new issue.", "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["nav", "search", "find_file", "new_issue"]}, "section": {"type": "string"}, "query": {"type": "string"}}, "required": ["action"]}},
    {"name": "hyperdive_video_seek", "description": "Seek YouTube or web video to an exact timestamp (seconds), relative delta, or percent.", "inputSchema": {"type": "object", "properties": {"mode": {"type": "string", "enum": ["absolute", "relative", "percent"]}, "seconds": {"type": "integer"}, "delta_seconds": {"type": "integer"}, "percent": {"type": "integer"}}, "required": ["mode"]}},
    {"name": "hyperdive_vscode_terminal", "description": "Open/focus VS Code integrated bottom terminal and optionally run a program/command directly inside VS Code.", "inputSchema": {"type": "object", "properties": {"action": {"type": "string", "enum": ["open", "run"]}, "command": {"type": "string"}, "filename": {"type": "string"}, "use_active_file": {"type": "boolean"}, "new_terminal": {"type": "boolean"}, "focus_code": {"type": "boolean"}, "workdir": {"type": "string"}}}},
    {"name": "hyperdive_resize_pane", "description": "Resize the visible VS Code bottom terminal panel. Optional percent is the target height (15–80).", "inputSchema": {"type": "object", "properties": {"direction": {"type": "string", "enum": ["grow", "shrink"]}, "percent": {"type": "integer"}, "focus_code": {"type": "boolean"}}}},
    {"name": "hyperdive_doctor", "description": "Verify V9 pointer, OCR, bold rulers, and foreground window.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "hyperdive_run_code", "description": "Run saved or unsaved editor code (Python/C++/C/JS/TS/Go/Rust/Java/Bash) in an interactive Konsole terminal.", "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}, "file_path": {"type": "string"}, "code": {"type": "string"}, "language": {"type": "string", "default": "auto"}, "where": {"type": "string", "default": "auto"}}}},
    {"name": "hyperdive_shell", "description": "Run a Linux bash command silently (returns stdout/stderr) or interactively in Konsole.", "inputSchema": {"type": "object", "properties": {"command": {"type": "string"}, "in_terminal": {"type": "boolean", "default": False}}, "required": ["command"]}},
    {"name": "hyperdive_window", "description": "Control desktop windows (minimize, maximize, close, focus, list).", "inputSchema": {"type": "object", "properties": {"action": {"type": "string"}, "target": {"type": "string", "default": ""}}, "required": ["action"]}},
    {"name": "hyperdive_open", "description": "Launch any Linux app or open any URL.", "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}},
    {"name": "hyperdive_click", "description": "Sub-1s smooth Bezier glide + dark-mode 2x OCR + icon-snap click.", "inputSchema": {"type": "object", "properties": {"x": {"type": "integer"}, "y": {"type": "integer"}, "target": {"type": "string"}, "text_hint": {"type": "string"}, "click_type": {"type": "string", "default": "click"}, "precise": {"type": "boolean", "default": False}, "scope": {"type": "string", "default": "auto"}}}},
    {"name": "hyperdive_write", "description": "Skydive smart writer for code and prose.", "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}, "x": {"type": "integer"}, "y": {"type": "integer"}, "press_enter": {"type": "boolean", "default": False}, "clear_first": {"type": "boolean", "default": False}}, "required": ["text"]}},
    {"name": "hyperdive_resize_text", "description": "Resize text ('larger', 'smaller', 'reset').", "inputSchema": {"type": "object", "properties": {"direction": {"type": "string"}, "amount": {"type": "integer", "default": 2}, "scope": {"type": "string", "default": "auto"}}, "required": ["direction"]}},
    {"name": "hyperdive_autopilot", "description": "Autonomous thinking vision+shell solver for complex desktop goals.", "inputSchema": {"type": "object", "properties": {"goal": {"type": "string"}, "max_turns": {"type": "integer", "default": 8}}, "required": ["goal"]}},
    {"name": "hyperdive_launch_gui", "description": "Launch the always-on-top HyperDive V9 floating pill.", "inputSchema": {"type": "object", "properties": {"auto_start": {"type": "boolean", "default": False}}}},
]


@lru_cache(maxsize=1)
def _desktop():
    screen = hd.FastScreenEngine()
    return screen, hd.LinuxFastActuator(screen), hd.PrecisionGrounder()


def handle_call(name: str, args: dict) -> str:
    if name == "hyperdive_doctor":
        scr = hd.FastScreenEngine()
        act = hd.LinuxFastActuator(scr)
        fg = hd.get_real_foreground_window()
        return json.dumps({"version": "12.0.0", "pointer": act.backend, "native_smooth_xtst": act.ptr.native_ok, "foreground_window": fg["title"] if fg else "", "local_ocr": hd.LocalCropOCR().available}, indent=2)
    if name == "hyperdive_launch_gui":
        gui_py = str(Path(__file__).resolve().parent / "hyperdive_gui.py")
        subprocess.Popen([sys.executable, gui_py] + (["--start"] if args.get("auto_start") else []), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return json.dumps({"ok": True, "launched": gui_py})
    compact = name in {"hyperdive_click", "hyperdive_key", "hyperdive_resize_pane"}
    res = hd.execute_tool_call(*_desktop(), name, args, include_frame=not compact)
    res.pop("frame", None)
    return json.dumps(res, indent=2)


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        rid, method = req.get("id"), req.get("method")
        if method == "initialize":
            out = {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "hyperdive-cu", "version": "12.0.0"}}}
        elif method == "tools/list":
            out = {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}
        elif method == "tools/call":
            p = req.get("params") or {}
            out = {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": handle_call(p.get("name", ""), p.get("arguments") or {})}]}}
        elif rid is not None:
            out = {"jsonrpc": "2.0", "id": rid, "result": {}}
        else:
            continue
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
