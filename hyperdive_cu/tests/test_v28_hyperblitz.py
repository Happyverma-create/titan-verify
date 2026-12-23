"""HyperDive V28 HyperBlitz 100x — CDP Direct DOM (RFC 6455 WebSocket), Global Fast Mode,
Instant Clipboard Paste, Zero-Misclick Subscribe Snap, & NeuroCache Type Learning."""
import base64
import hashlib
import json
from pathlib import Path
import socket
import struct
import sys
import tempfile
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
import hyperdive_speed as hsp


class _MockCDPServer:
    """Real localhost HTTP + RFC 6455 WebSocket mock server for testing hyperdive_cdp end-to-end."""

    def __init__(self):
        self.events = []
        self._stop = threading.Event()
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._sock.listen(5)
        self._sock.settimeout(0.2)
        self._thr = threading.Thread(target=self._serve, daemon=True)
        self._thr.start()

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
                    self.events.append((m, msg.get("params") or {}))
                    if m == "Runtime.evaluate":
                        expr = (msg.get("params") or {}).get("expression", "")
                        if "isCE" in expr:
                            val = {"found": True, "label": "Search", "cx": 640, "cy": 92, "isCE": False}
                        else:
                            val = {"found": True, "label": "Subscribe", "cx": 1612, "cy": 632, "w": 96, "h": 36}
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


class TestV28HyperBlitz(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()
        hsp.SPEED_CTRL.set_mode("fast")

    def test_cdp_direct_dom_click_write_and_navigate_over_real_websocket(self):
        srv = _MockCDPServer()
        try:
            cli = hcdp.HyperDiveCDPClient(port=srv.port)
            self.assertTrue(cli.is_available())

            rc = cli.click("Subscribe", window_title="Venom Tech - YouTube - Brave")
            self.assertTrue(rc and rc["ok"], rc)
            self.assertEqual(rc["tier"], "cdp:dom")
            self.assertEqual((rc["px"], rc["py"]), (1612, 632))
            self.assertLess(rc["total_ms"], 150.0)

            rw = cli.write("unsalted butter", target="Search", clear_first=True, press_enter=True, window_title="Venom Tech - YouTube - Brave")
            self.assertTrue(rw and rw["ok"] and rw["typed"] and rw["submitted"], rw)
            self.assertEqual(rw["tier"], "cdp:dom_write")
            self.assertLess(rw["total_ms"], 150.0)
            self.assertTrue(any(m == "Input.insertText" and p.get("text") == "unsalted butter" for m, p in srv.events))

            rn = cli.navigate("https://www.amazon.in/s?k=butter", window_title="Venom Tech - YouTube - Brave")
            self.assertTrue(rn and rn["ok"] and rn["tier"] == "cdp:navigate", rn)
        finally:
            srv.close()

    def test_zero_misclick_snaps_to_real_subscribe_instead_of_blind_offset_hint(self):
        img = Image.new("RGB", (1920, 1080), "#0f0f0f")
        scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080))
        def fake_ocr_words(crop):
            if crop.size == (1920, 1080):
                return [("Subscribe", 1560, 602, 1660, 638)]
            return []
        ocr = NS(available=True, words=fake_ocr_words, last_error="")
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd.NEURO_MEMORY, "recall_element", return_value=None):
            loc = hd._ground_click_v14(scr, NS(ocr=ocr, tabs=g.TabIndex()), "Subscribe", x_norm=700, y_norm=500, mode="click", title="Venom Tech - YouTube - Brave")
        self.assertTrue(loc["ok"], loc)
        self.assertEqual(loc["tier"], "ocr")
        self.assertEqual((loc["px"], loc["py"]), (1610, 620))

    def test_fast_mode_uses_instant_clipboard_paste_for_writing(self):
        act = hd.LinuxFastActuator(NS(mon_left=0, mon_top=0, screen_w=1920, screen_h=1080))
        pasted = {}
        def fake_clip(op, val=""):
            if op == "set":
                pasted["text"] = val
                return {"ok": True, "via": "xclip"}
            return {"ok": True, "text": ""}
        sub_cmds = []
        with patch.object(hd, "clipboard_op", side_effect=fake_clip), \
             patch.object(hd, "is_foreground_terminal", return_value=False), \
             patch.object(hd.subprocess, "run", side_effect=lambda cmd, **kw: sub_cmds.append(cmd)), \
             patch.object(hd.time, "sleep", lambda _: None):
            hsp.SPEED_CTRL.set_mode("fast")
            out = act.write_skydive("unsweetened dutch processed cocoa powder", press_enter=False, mode="auto")
        self.assertIn("paste:xclip", out)
        self.assertEqual(pasted["text"], "unsweetened dutch processed cocoa powder")
        self.assertTrue(any("ctrl+v" in c for c in sub_cmds))

    def test_fast_mode_instant_warp_cursor_skips_bezier_sleep(self):
        ptr = hd.LinuxFastActuator(NS(mon_left=0, mon_top=0, screen_w=1920, screen_h=1080)).ptr
        ptr.native_ok = True
        ptr.get_pos = lambda: (100, 100)
        moved = []
        ptr.move_instant = lambda x, y: moved.append((x, y))
        hsp.SPEED_CTRL.set_mode("fast")
        ms = ptr.glide_to(1400, 800)
        self.assertEqual(moved, [(1400, 800)])
        self.assertLess(ms, 5.0)

    def test_speed_mode_toggle_and_local_voice_plan(self):
        with tempfile.TemporaryDirectory() as td:
            ctrl = hsp.SpeedModeController(path=Path(td) / "speed.json")
            self.assertEqual(ctrl.mode, "fast")
            self.assertEqual(ctrl.cycle()["mode"], "balanced")
            self.assertEqual(ctrl.cycle()["mode"], "precision")
            self.assertEqual(ctrl.cycle()["mode"], "fast")

        win = {"title": "Brave", "wm_class": "brave-browser"}
        self.assertEqual(ha.local_plan("turn on fast mode", win), ("hyperdive_speed_mode", {"mode": "fast"}))
        self.assertEqual(ha.local_plan("switch to balanced mode", win), ("hyperdive_speed_mode", {"mode": "balanced"}))
        self.assertEqual(ha.local_plan("enable precision mode", win), ("hyperdive_speed_mode", {"mode": "precision"}))


if __name__ == "__main__":
    unittest.main(verbosity=2)
