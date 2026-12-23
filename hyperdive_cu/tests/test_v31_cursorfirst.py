"""HyperDive V31 CursorFirst AI — Always-Visible KDE-Safe Glowing AI Cursor, Hover-Before-Click
Verification (CDP + X11), Real Cursor Drag-Selection Copy, & Zero URL-Hijack on Open Websites."""
import ast
import base64
import hashlib
import json
from pathlib import Path
import socket
import struct
import sys
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_actions as ha
import hyperdive_cdp as hcdp
import hyperdive_engine as hd
import hyperdive_grounding as g


class _V31MockCDPServer:
    """Real localhost RFC 6455 CDP server verifying V31 hover-verify shift correction, hover-only, & select_and_copy."""

    def __init__(self, *, shift_on_hover: bool = False):
        self.events = []
        self.shift_on_hover = shift_on_hover
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(5)
        self._sock.settimeout(0.2)
        threading.Thread(target=self._serve, daemon=True).start()

    def close(self):
        self._stop.set()
        try:
            self._sock.close()
        except Exception:
            pass

    def _ws_send(self, conn, text: str):
        b = text.encode("utf-8")
        hdr = bytearray([0x81])
        if len(b) < 126:
            hdr.append(len(b))
        else:
            hdr.append(126)
            hdr.extend(struct.pack("!H", len(b)))
        conn.sendall(hdr + b)

    def _ws_recv(self, conn):
        h = conn.recv(2)
        if len(h) < 2:
            return None
        length = h[1] & 0x7F
        if length == 126:
            length = struct.unpack("!H", conn.recv(2))[0]
        mask = conn.recv(4)
        data = bytearray()
        while len(data) < length:
            data.extend(conn.recv(length - len(data)))
        return bytes(b ^ mask[i & 3] for i, b in enumerate(data)).decode("utf-8")

    def _serve(self):
        while not self._stop.is_set():
            try:
                conn, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn):
        try:
            conn.settimeout(1.0)
            req = conn.recv(4096).decode("ascii", errors="replace")
            if req.startswith("GET /json/list"):
                body = json.dumps([{
                    "type": "page",
                    "title": "Venom Tech - YouTube",
                    "url": "https://www.youtube.com/@VenomsTech",
                    "webSocketDebuggerUrl": f"ws://127.0.0.1:{self.port}/devtools/page/1",
                }]).encode("utf-8")
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
                return
            if "Upgrade: websocket" in req:
                key = ""
                for ln in req.splitlines():
                    if ln.lower().startswith("sec-websocket-key:"):
                        key = ln.split(":", 1)[1].strip()
                accept = base64.b64encode(hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
                conn.sendall(f"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: {accept}\r\n\r\n".encode())
                while not self._stop.is_set():
                    raw = self._ws_recv(conn)
                    if not raw:
                        break
                    msg = json.loads(raw)
                    m = msg.get("method")
                    p = msg.get("params") or {}
                    self.events.append((m, p))
                    if m == "Runtime.evaluate":
                        expr = p.get("expression", "")
                        if "selectNodeContents" in expr:
                            val = {
                                "found": True, "text": "Venom Tech Official Channel",
                                "x1": 220, "y1": 180, "x2": 510, "y2": 180,
                                "sx1": 220, "sy1": 268, "sx2": 510, "sy2": 268,
                            }
                        elif "elementFromPoint" in expr:
                            if self.shift_on_hover:
                                val = {"ok": True, "on_target": True, "cx": 1624, "cy": 292, "sx": 1624, "sy": 380}
                            else:
                                val = {"ok": True, "on_target": True, "cx": 1612, "cy": 276, "sx": 1612, "sy": 364}
                        elif "triggerFallback" in expr:
                            val = {
                                "retried_native": False, "state_changed": True, "url_changed": False,
                                "before_label": "Subscribe", "after_label": "Subscribed",
                                "popup_opened": False, "popup_text": "", "popup_buttons": [],
                            }
                        else:
                            val = {
                                "found": True, "label": "Subscribe", "tag": "button", "role": "button",
                                "score": 135, "cx": 1612, "cy": 276, "sx": 1612, "sy": 364,
                                "w": 96, "h": 36, "before_label": "Subscribe",
                            }
                        self._ws_send(conn, json.dumps({"id": msg["id"], "result": {"result": {"value": val}}}))
                    else:
                        self._ws_send(conn, json.dumps({"id": msg["id"], "result": {"ok": True}}))
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


class TestV31CursorFirst(unittest.TestCase):
    # --- 1. Own Glowing AI Cursor Must NEVER Use KDE-Hiding Qt.WindowType.Tool ---
    def test_agent_cursor_omits_kde_hiding_tool_flag_and_has_hover_select_states(self):
        gsrc = (ROOT / "hyperdive_gui.py").read_text(encoding="utf-8")
        tree = ast.parse(gsrc)
        cls_node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HyperDiveAgentCursor")
        cls_src = ast.get_source_segment(gsrc, cls_node)
        init_node = next(n for n in cls_node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
        flag_calls = [ast.unparse(n) for n in ast.walk(init_node) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "setWindowFlags"]
        self.assertTrue(flag_calls)
        self.assertFalse(any("WindowType.Tool" in c for c in flag_calls), flag_calls)
        self.assertIn("WindowTransparentForInput", cls_src)
        self.assertIn("WindowStaysOnTopHint", cls_src)
        self.assertIn("set_session_active", cls_src)
        self.assertIn('"hover"', cls_src)
        self.assertIn('"select"', cls_src)

    # --- 2. CDP Hover-Before-Click Snaps Shifted Target & Animates Own AI Cursor ---
    def test_cdp_hover_verify_corrects_shifted_button_and_animates_ai_cursor(self):
        srv = _V31MockCDPServer(shift_on_hover=True)
        try:
            cli = hcdp.HyperDiveCDPClient(port=srv.port)
            vis = []
            res = cli.click(
                "Subscribe", window_title="Venom Tech - YouTube - Brave",
                on_visual_point=lambda x, y, k: vis.append((x, y, k)),
            )
            self.assertTrue(res and res["ok"] and res.get("hover_verified"), res)
            # Must have clicked the HOVER-CORRECTED coordinate (1624, 292), not stale (1612, 276)!
            self.assertEqual((res["px"], res["py"]), (1624, 292))
            self.assertEqual((res["screen_px"], res["screen_py"]), (1624, 380))
            kinds = [k for _, _, k in vis]
            self.assertIn("hover", kinds)
            self.assertEqual(kinds[-1], "click")

            # Hover-only mode must NOT fire mousePressed!
            srv.events.clear()
            rh = cli.click("Subscribe", window_title="Venom Tech - YouTube - Brave", hover_only=True, on_visual_point=lambda x, y, k: vis.append((x, y, k)))
            self.assertTrue(rh and rh["ok"] and rh.get("hovered") and rh["tier"] == "cdp:hover", rh)
            self.assertFalse(any(m == "Input.dispatchMouseEvent" and p.get("type") == "mousePressed" for m, p in srv.events))
        finally:
            srv.close()

    # --- 3. Real Visual Text Selection & Copy via CDP Range + AI Cursor Drag ---
    def test_cdp_select_and_copy_highlights_and_animates_selection_cursor(self):
        srv = _V31MockCDPServer()
        try:
            cli = hcdp.HyperDiveCDPClient(port=srv.port)
            vis = []
            rs = cli.select_and_copy(
                "Venom Tech Official Channel", window_title="Venom Tech - YouTube - Brave",
                on_visual_point=lambda x, y, k: vis.append((x, y, k)),
            )
            self.assertTrue(rs and rs["ok"] and rs.get("selected"), rs)
            self.assertEqual(rs["copied_text"], "Venom Tech Official Channel")
            kinds = [k for _, _, k in vis]
            self.assertIn("hover", kinds)
            self.assertEqual(kinds[-1], "select")
        finally:
            srv.close()

    # --- 4. Non-Browser Desktop Drag-Select + Ctrl+C Copy ---
    def test_desktop_drag_select_visibly_drags_and_copies_text(self):
        act = hd.LinuxFastActuator(NS(mon_left=0, mon_top=0, screen_w=1920, screen_h=1080))
        act.ptr.native_ok = False
        vis = []
        keys_pressed = []
        with patch.object(hd.shutil, "which", return_value="/usr/bin/xdotool"), \
             patch.object(hd.subprocess, "run", return_value=NS(returncode=0, stdout="x:100 y:100 screen:0 window:1")), \
             patch.object(act, "press_keys", side_effect=lambda k, **kw: keys_pressed.append(k) or k), \
             patch.object(hd, "is_foreground_terminal", return_value=False), \
             patch.object(hd, "clipboard_op", return_value={"ok": True, "text": "Selected desktop line"}), \
             patch.object(hd.time, "sleep", lambda _: None):
            out = act.drag_select(200, 300, 520, 300, copy=True, on_visual_point=lambda x, y, k: vis.append((x, y, k)))
        self.assertTrue(out["ok"] and out["selected"] and out["copied"], out)
        self.assertEqual(out["copied_text"], "Selected desktop line")
        self.assertEqual(keys_pressed, ["ctrl+c"])
        self.assertIn("hover", [k for _, _, k in vis])
        self.assertEqual(vis[-1][2], "select")

    # --- 5. Cursor-First Search: Click Search Box on Open Website (ZERO URL Rewriting!) ---
    def test_cursor_first_search_clicks_search_bar_on_open_site_instead_of_rewriting_url(self):
        yt_win = {"title": "Home - YouTube - Brave", "wm_class": "brave-browser"}
        self.assertEqual(
            ha.local_plan("search for Venom Tech on youtube", yt_win),
            ("hyperdive_write", {"target": "Search", "text": "venom tech", "press_enter": True, "clear_first": True}),
        )
        self.assertEqual(
            ha.local_plan("search for Linux Kernel", yt_win),
            ("hyperdive_write", {"target": "Search", "text": "linux kernel", "press_enter": True, "clear_first": True}),
        )
        # From New Tab (site not open yet), opening YouTube is still allowed:
        nt_win = {"title": "New tab - Brave", "wm_class": "brave-browser"}
        self.assertEqual(
            ha.local_plan("Open YouTube and search for Venom Tech", nt_win),
            ("hyperdive_open", {"target": "https://www.youtube.com/results?search_query=venom+tech"}),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
