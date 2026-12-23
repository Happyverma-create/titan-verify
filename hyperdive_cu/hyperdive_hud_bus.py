#!/usr/bin/env python3
"""HyperDive V25 OmniGuide — Thread-Safe Interactive Cloud HUD & On-Screen Marker Bus.
Pure Python (zero Qt dependency) so engine, voice, autopilot, and tests share one live bus.
Supports arbitrary hex/RGB/named colors, custom dimensions, screen positions, typewriter guides,
interactive checklists, inline controls, and glowing full-screen guidance markers.
"""
import threading
import time
from typing import Any, Callable, Dict, List, Optional

HUD_THEMES: Dict[str, Dict[str, str]] = {
    "obsidian": {"bg": "#06080e", "border": "#38bdf8", "text": "#f8fafc", "accent": "#38bdf8"},
    "midnight": {"bg": "#0b1124", "border": "#60a5fa", "text": "#f1f5f9", "accent": "#818cf8"},
    "emerald":  {"bg": "#051a14", "border": "#34d399", "text": "#ecfdf5", "accent": "#10b981"},
    "crimson":  {"bg": "#1c080c", "border": "#fb7185", "text": "#fff1f2", "accent": "#f43f5e"},
    "amber":    {"bg": "#1a1205", "border": "#fbbf24", "text": "#fffbeb", "accent": "#f59e0b"},
    "cyber":    {"bg": "#0d061f", "border": "#e879f9", "text": "#fdf4ff", "accent": "#22d3ee"},
    "frost":    {"bg": "#e2e8f0", "border": "#0284c7", "text": "#0f172a", "accent": "#0284c7"},
    "rose":     {"bg": "#1e0c18", "border": "#f472b6", "text": "#fdf2f8", "accent": "#ec4899"},
}

HUD_PRESETS: Dict[str, tuple] = {
    "compact": (360, 0),
    "medium":  (460, 140),
    "wide":    (620, 175),
    "tall":    (440, 320),
    "large":   (640, 380),
}

NAMED_COLORS: Dict[str, str] = {
    "cyan": "#38bdf8", "blue": "#60a5fa", "indigo": "#818cf8", "green": "#34d399",
    "emerald": "#10b981", "teal": "#2dd4bf", "red": "#f43f5e", "crimson": "#ef4444",
    "yellow": "#facc15", "amber": "#fbbf24", "orange": "#fb923c", "purple": "#a78bfa",
    "violet": "#8b5cf6", "pink": "#f472b6", "rose": "#fb7185", "white": "#f8fafc",
    "black": "#06080e", "slate": "#334155", "gray": "#94a3b8", "grey": "#94a3b8",
}


def resolve_color(val: Any, default: str = "#38bdf8") -> str:
    """Accept any CSS hex (#rgb/#rrggbb/#rrggbbaa), 'rgb(r,g,b)', or named color."""
    s = str(val or "").strip()
    if not s:
        return default
    low = s.casefold()
    if low in NAMED_COLORS:
        return NAMED_COLORS[low]
    if s.startswith("#") and len(s) in (4, 7, 9):
        hex_part = s[1:]
        if all(c in "0123456789abcdefABCDEF" for c in hex_part):
            return s
    if low.startswith("rgb(") and low.endswith(")"):
        parts = [p.strip() for p in low[4:-1].split(",")]
        if len(parts) == 3 and all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
            r, g, b = (int(p) for p in parts)
            return f"#{r:02x}{g:02x}{b:02x}"
    return default


class HudAndMarkerBus:
    def __init__(self):
        self._lock = threading.RLock()
        self._hud_listeners: List[Callable[[Dict[str, Any]], None]] = []
        self._marker_listeners: List[Callable[[List[Dict[str, Any]]], None]] = []
        self._user_listeners: List[Callable[[str, Dict[str, Any]], None]] = []
        self._hud_state: Dict[str, Any] = {
            "visible": True,
            "pinned": True,
            "interactive": False,
            "title": "",
            "text": "",
            "steps": [],
            "typewriter": True,
            "width": 440,
            "height": 0,
            "opacity": 0.94,
            "theme": "obsidian",
            "bg_color": "#06080e",
            "border_color": "#38bdf8",
            "text_color": "#f8fafc",
            "accent_color": "#38bdf8",
            "position": "dock",
            "x": None,
            "y": None,
            "mode": "user",
            "updated_at": 0.0,
        }
        self._markers: Dict[str, Dict[str, Any]] = {}
        self._marker_seq = 0

    def register_hud_listener(self, fn: Callable[[Dict[str, Any]], None]) -> None:
        with self._lock:
            if fn not in self._hud_listeners:
                self._hud_listeners.append(fn)

    def register_marker_listener(self, fn: Callable[[List[Dict[str, Any]]], None]) -> None:
        with self._lock:
            if fn not in self._marker_listeners:
                self._marker_listeners.append(fn)

    def register_user_listener(self, fn: Callable[[str, Dict[str, Any]], None]) -> None:
        with self._lock:
            if fn not in self._user_listeners:
                self._user_listeners.append(fn)

    def emit_user_action(self, kind: str, payload: Dict[str, Any]) -> None:
        with self._lock:
            cbs = list(self._user_listeners)
        for cb in cbs:
            try:
                cb(kind, payload)
            except Exception:
                pass

    def _emit_hud(self) -> None:
        snap = self.get_hud_state()
        with self._lock:
            cbs = list(self._hud_listeners)
        for cb in cbs:
            try:
                cb(snap)
            except Exception:
                pass

    def _emit_markers(self) -> None:
        snap = self.list_markers()
        with self._lock:
            cbs = list(self._marker_listeners)
        for cb in cbs:
            try:
                cb(snap)
            except Exception:
                pass

    def get_hud_state(self) -> Dict[str, Any]:
        with self._lock:
            snap = dict(self._hud_state)
            snap["steps"] = [dict(s) for s in self._hud_state["steps"]]
            return snap

    def cycle_theme(self) -> Dict[str, Any]:
        names = list(HUD_THEMES.keys())
        with self._lock:
            cur = self._hud_state.get("theme", "obsidian")
            nxt = names[(names.index(cur) + 1) % len(names)] if cur in names else names[0]
        return self.update_hud({"action": "recolor", "theme": nxt})

    def update_hud(self, args: Dict[str, Any]) -> Dict[str, Any]:
        action = str((args or {}).get("action") or "type").lower().strip()
        with self._lock:
            st = self._hud_state
            st["updated_at"] = time.monotonic()

            theme_name = str(args.get("theme") or "").lower().strip()
            if theme_name in HUD_THEMES:
                th = HUD_THEMES[theme_name]
                st["theme"] = theme_name
                st["bg_color"] = th["bg"]
                st["border_color"] = th["border"]
                st["text_color"] = th["text"]
                st["accent_color"] = th["accent"]
            elif theme_name:
                col = resolve_color(theme_name, "")
                if col:
                    st["theme"] = "custom"
                    st["border_color"] = col
                    st["accent_color"] = col

            for key in ("bg_color", "border_color", "text_color", "accent_color"):
                if args.get(key):
                    st[key] = resolve_color(args[key], st[key])
                    if not theme_name:
                        st["theme"] = "custom"

            if args.get("opacity") is not None:
                try:
                    st["opacity"] = max(0.35, min(1.0, float(args["opacity"])))
                except (TypeError, ValueError):
                    pass

            preset = str(args.get("preset") or "").lower().strip()
            if preset in HUD_PRESETS:
                st["width"], st["height"] = HUD_PRESETS[preset]
            if args.get("width") is not None:
                st["width"] = max(260, min(1024, int(args["width"])))
            if args.get("height") is not None:
                st["height"] = max(0, min(780, int(args["height"])))

            if args.get("position"):
                st["position"] = str(args["position"]).lower().strip()
            if args.get("x") is not None and args.get("y") is not None:
                st["position"] = "custom"
                st["x"] = int(args["x"])
                st["y"] = int(args["y"])
            if args.get("interactive") is not None:
                st["interactive"] = bool(args["interactive"])
            if args.get("pinned") is not None:
                st["pinned"] = bool(args["pinned"])

            if action in ("type", "guide", "show_text", "write"):
                st["visible"] = True
                st["pinned"] = True
                st["mode"] = "guide"
                if "title" in args and args["title"] is not None:
                    st["title"] = str(args["title"])[:100]
                if "text" in args and args["text"] is not None:
                    st["text"] = str(args["text"])[:2400]
                if isinstance(args.get("steps"), list):
                    st["steps"] = [
                        ({"text": str(x.get("text", ""))[:160], "done": bool(x.get("done", False))}
                         if isinstance(x, dict) else {"text": str(x)[:160], "done": False})
                        for x in args["steps"][:32]
                    ]
                st["typewriter"] = bool(args.get("typewriter", True))
            elif action == "append":
                st["visible"] = True
                st["pinned"] = True
                st["mode"] = "guide"
                add_txt = str(args.get("text") or "").strip()
                if add_txt:
                    st["text"] = ((st["text"] + "\n" + add_txt) if st["text"] else add_txt)[-2400:]
                st["typewriter"] = bool(args.get("typewriter", True))
            elif action == "checklist":
                st["visible"] = True
                st["pinned"] = True
                st["mode"] = "checklist"
                if args.get("title") is not None:
                    st["title"] = str(args["title"])[:100]
                if args.get("text") is not None:
                    st["text"] = str(args["text"])[:800]
                raw_steps = args.get("steps") or []
                st["steps"] = [
                    ({"text": str(s.get("text", ""))[:160], "done": bool(s.get("done", False))}
                     if isinstance(s, dict) else {"text": str(s)[:160], "done": False})
                    for s in raw_steps[:32]
                ]
                if st["height"] < 140 and len(st["steps"]) >= 2:
                    st["height"] = min(440, 108 + len(st["steps"]) * 26)
                st["typewriter"] = False
            elif action == "check_step":
                idx = int(args.get("step_index", 0))
                done = bool(args.get("done", True))
                if 0 <= idx < len(st["steps"]):
                    st["steps"][idx]["done"] = done
                elif 1 <= idx <= len(st["steps"]):
                    st["steps"][idx - 1]["done"] = done
                if args.get("text") is not None:
                    st["text"] = str(args["text"])[:800]
                st["typewriter"] = False
            elif action == "resize":
                st["visible"] = True
                if not preset and args.get("width") is None and args.get("height") is None:
                    direction = str(args.get("direction") or "larger").lower()
                    delta = 90 if direction in ("larger", "bigger", "grow", "expand", "wider", "taller", "up") else -90
                    st["width"] = max(280, min(960, int(st["width"]) + delta))
                    if st["height"] > 0:
                        st["height"] = max(84, min(680, int(st["height"]) + int(delta * 0.6)))
            elif action in ("recolor", "move"):
                st["visible"] = True
            elif action == "toggle_interactive":
                st["visible"] = True
                if args.get("interactive") is None:
                    st["interactive"] = not st["interactive"]
            elif action == "show":
                st["visible"] = True
                st["pinned"] = True
            elif action == "hide":
                st["visible"] = False
                st["pinned"] = False
            elif action == "clear":
                st["title"] = ""
                st["text"] = ""
                st["steps"] = []
                st["height"] = 0
                st["mode"] = "user"
                st["typewriter"] = False
            else:
                return {"ok": False, "error": f"Unknown HUD action: {action!r}"}

            done_cnt = sum(1 for s in st["steps"] if s.get("done"))
            res = {
                "ok": True,
                "tier": "hud:overlay",
                "action": action,
                "theme": st["theme"],
                "bg_color": st["bg_color"],
                "border_color": st["border_color"],
                "text_color": st["text_color"],
                "width": st["width"],
                "height": st["height"],
                "position": st["position"],
                "interactive": st["interactive"],
                "steps_count": len(st["steps"]),
                "steps_done": done_cnt,
                "summary": f"HUD {action} ({st['theme']}, {st['width']}px, interactive={st['interactive']})",
            }
        self._emit_hud()
        return res

    def add_marker(
        self,
        *,
        px: int,
        py: int,
        shape: str = "circle",
        label: str = "",
        color: str = "cyan",
        radius: int = 28,
        width: int = 120,
        height: int = 44,
        number: Optional[int] = None,
        duration_s: float = 0.0,
        marker_id: str = "",
    ) -> Dict[str, Any]:
        sh = str(shape or "circle").lower().strip()
        if sh not in ("circle", "arrow", "box", "pin", "spotlight"):
            sh = "circle"
        col = resolve_color(color, "#38bdf8")
        with self._lock:
            self._marker_seq += 1
            mid = str(marker_id or f"m{self._marker_seq}").strip()
            item = {
                "id": mid,
                "shape": sh,
                "px": int(px),
                "py": int(py),
                "radius": max(12, min(220, int(radius or 28))),
                "width": max(24, min(1000, int(width or 120))),
                "height": max(20, min(700, int(height or 44))),
                "color": col,
                "label": str(label or "")[:90],
                "number": int(number) if number is not None else None,
                "created_at": time.monotonic(),
                "duration_s": max(0.0, float(duration_s or 0.0)),
            }
            self._markers[mid] = item
            total = len(self._markers)
        self._emit_markers()
        return {
            "ok": True,
            "tier": "screen:marker",
            "id": mid,
            "shape": sh,
            "px": int(px),
            "py": int(py),
            "color": col,
            "label": item["label"],
            "active_markers": total,
            "summary": f"Placed {sh} marker '{item['label'] or mid}' at ({px},{py}).",
        }

    def clear_markers(self, marker_id: str = "") -> Dict[str, Any]:
        with self._lock:
            if marker_id:
                removed = 1 if self._markers.pop(str(marker_id), None) is not None else 0
            else:
                removed = len(self._markers)
                self._markers.clear()
            rem = len(self._markers)
        self._emit_markers()
        return {
            "ok": True,
            "tier": "screen:marker",
            "removed": removed,
            "active_markers": rem,
            "summary": f"Cleared {removed} screen marker(s).",
        }

    def list_markers(self) -> List[Dict[str, Any]]:
        now = time.monotonic()
        with self._lock:
            expired = [
                k for k, v in self._markers.items()
                if v["duration_s"] > 0.0 and (now - v["created_at"]) >= v["duration_s"]
            ]
            for k in expired:
                self._markers.pop(k, None)
            return [dict(v) for v in self._markers.values()]


HUD_BUS = HudAndMarkerBus()
