"""HyperDive V29 DOMStrike 100x — Universal Anchor-DOM CDP Clicking, Auto-Clear Search Write,
Native Fallback + DOM Popup Verification, Zero Blind Text-Button Misclicks, & 0ms Direct Site Search."""
import base64
import hashlib
import json
import os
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


class _V29MockCDPServer:
    """Real localhost RFC 6455 CDP server testing V29 click verification, native retry, popup detection, & search auto-clear."""

    def __init__(self, *, popup_on_click: bool = False, require_native_retry: bool = False):
        self.events = []
        self.popup_on_click = popup_on_click
        self.require_native_retry = require_native_retry
        self._native_retried = False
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
                    "url": "https://www.youtube.com/results?search_query=venom+tech",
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
                        if "__hd_write_el" in expr and "dispatchEvent" in expr:
                            val = True
                        elif "isSearch" in expr:
                            val = {"found": True, "label": "Search", "cx": 640, "cy": 28, "isCE": False, "isSearch": True}
                        elif "triggerFallback" in expr:
                            if self.require_native_retry and not self._native_retried:
                                self._native_retried = True
                                val = {"retried_native": True, "state_changed": False, "url_changed": False, "popup_opened": False, "popup_buttons": []}
                            elif self.popup_on_click:
                                val = {
                                    "retried_native": False, "state_changed": True, "url_changed": False,
                                    "before_label": "Subscribed", "after_label": "Subscribed",
                                    "popup_opened": True, "popup_text": "All Personalized None Unsubscribe",
                                    "popup_buttons": ["All", "Personalized", "None", "Unsubscribe"],
                                }
                            else:
                                val = {
                                    "retried_native": False, "state_changed": True, "url_changed": False,
                                    "before_label": "Subscribe", "after_label": "Subscribed",
                                    "popup_opened": False, "popup_text": "", "popup_buttons": [],
                                }
                        else:
                            val = {"found": True, "label": "Subscribe", "tag": "button", "role": "button", "score": 135, "cx": 1612, "cy": 276, "w": 96, "h": 36, "before_label": "Subscribe"}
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


class TestV29DOMStrike(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. V29 CDP Click Verification + Native Fallback + Popup Button Extraction ---
    def test_cdp_click_verifies_state_delta_retries_native_and_detects_popup_buttons(self):
        srv = _V29MockCDPServer(require_native_retry=True)
        try:
            cli = hcdp.HyperDiveCDPClient(port=srv.port)
            res = cli.click("Subscribe button for the first Venom Tech channel", window_title="Venom Tech - YouTube - Brave", hint_x=1600, hint_y=270)
            self.assertTrue(res and res["ok"], res)
            self.assertEqual(res["tier"], "cdp:dom")
            self.assertEqual(res["before_label"], "Subscribe")
            self.assertEqual(res["after_label"], "Subscribed")
            self.assertTrue(res["state_changed"])
            self.assertTrue(srv._native_retried)
        finally:
            srv.close()

        srv_pop = _V29MockCDPServer(popup_on_click=True)
        try:
            cli2 = hcdp.HyperDiveCDPClient(port=srv_pop.port)
            rpop = cli2.click("Subscribed", window_title="Venom Tech - YouTube - Brave")
            self.assertTrue(rpop and rpop["ok"], rpop)
            self.assertTrue(rpop.get("popup_or_menu_opened"))
            self.assertIn("Unsubscribe", rpop.get("popup_buttons", []))
            self.assertIn("FOLLOW_UP_REQUIRED", rpop)
        finally:
            srv_pop.close()

    # --- 2. V29 CDP Write Auto-Clears Search Inputs AFTER Clicking (ZERO "Venom SlackVenom Slack"!) ---
    def test_cdp_write_auto_clears_search_box_after_click_before_insert(self):
        srv = _V29MockCDPServer()
        try:
            cli = hcdp.HyperDiveCDPClient(port=srv.port)
            rw = cli.write("Venom Tech", target="Search", clear_first=False, press_enter=True, window_title="Venom Tech - YouTube - Brave")
            self.assertTrue(rw and rw["ok"] and rw["typed"] and rw["submitted"], rw)
            # Verify clear JS ran AFTER mouseReleased and BEFORE Input.insertText!
            ev_names = [m + (":clear" if (m == "Runtime.evaluate" and "dispatchEvent" in p.get("expression", "")) else "") for m, p in srv.events]
            idx_rel = max(i for i, n in enumerate(ev_names) if n == "Input.dispatchMouseEvent")
            idx_clr = ev_names.index("Runtime.evaluate:clear")
            idx_ins = ev_names.index("Input.insertText")
            self.assertTrue(idx_rel < idx_clr < idx_ins, ev_names)
        finally:
            srv.close()

    # --- 3. Pytest Network Isolation Built Permanently Into hyperdive_cdp.py ---
    def test_default_cdp_client_never_touches_sockets_under_pytest(self):
        with patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "tests/test_skydive_v16.py::test_full_write_transaction"}), \
             patch.object(socket, "getaddrinfo", side_effect=AssertionError("Must NOT touch socket!")):
            self.assertEqual(hcdp.CDP_CLIENT.list_targets(), [])
            self.assertIsNone(hcdp.CDP_CLIENT.click("Subscribe", window_title="Brave"))
            self.assertIsNone(hcdp.CDP_CLIENT.write("hello", target="Message", window_title="Brave"))

    # --- 4. Eliminated Long-Query Blind `ruler_direct` Loophole (5+ Words Still Snaps to Real OCR!) ---
    def test_long_text_button_query_never_blind_clicks_wrong_ruler_direct_coord(self):
        img = Image.new("RGB", (1920, 1080), "#0f0f0f")
        scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080))
        def fake_ocr_words(crop):
            if crop.size == (1920, 1080):
                return [("Subscribe", 1560, 260, 1660, 296)]
            return []
        ocr = NS(available=True, words=fake_ocr_words, last_error="")
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd.NEURO_MEMORY, "recall_element", return_value=None):
            # 6-word query would have bypassed V28's `len <= 4` check and blind-clicked (1200, 500)!
            loc = hd._ground_click_v14(
                scr, NS(ocr=ocr, tabs=g.TabIndex()),
                "Subscribe button for Venom Slack first channel",
                x_norm=625, y_norm=463, text_hint="Subscribe", mode="click", title="YouTube - Brave",
            )
        self.assertTrue(loc["ok"], loc)
        self.assertEqual(loc["tier"], "ocr")
        self.assertEqual((loc["px"], loc["py"]), (1610, 278))

    # --- 5. 0ms Direct Site Search Local Planner (Eliminates 10.3s New Tab Vision Click!) ---
    def test_direct_site_search_local_plan_and_multi_step_guard(self):
        win = {"title": "New tab - Brave", "wm_class": "brave-browser"}
        self.assertEqual(
            ha.local_plan("Open YouTube and search for Venom Tech", win),
            ("hyperdive_open", {"target": "https://www.youtube.com/results?search_query=venom+tech"}),
        )
        self.assertEqual(
            ha.local_plan("search python tutorials on youtube", win),
            ("hyperdive_open", {"target": "https://www.youtube.com/results?search_query=python+tutorials"}),
        )
        # Multi-step goal with follow-up action ("and subscribe") MUST NOT be truncated to open-only!
        self.assertIsNone(ha.local_plan("Open YouTube and search for Venom Tech and subscribe", win))


if __name__ == "__main__":
    unittest.main(verbosity=2)
