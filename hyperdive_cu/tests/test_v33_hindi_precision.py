"""HyperDive V33 BharatVoice — Precise Devanagari Hindi & Hinglish Test Suite.
Verifies:
  1. Devanagari digits, Hindi/Hinglish ordinals & timestamps
  2. 0ms PureCursor local_plan for Hindi & Hinglish (search preserving Devanagari, click, hover, select_copy, scroll, tabs, video seek, media, apps)
  3. CDP DOMStrike Unicode Devanagari preservation + cross-lingual Hindi <-> English aliases
  4. Grounding Devanagari OCR phrase preservation + Hindi Search/Composer regexes
  5. Forced UTF-8 clipboard paste for Devanagari text in write_skydive (even under typewriter mode!)
  6. Devanagari Hindi echo detection (is_self_echo) & Purnaviram (।) transcript merging
"""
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
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_actions as ha
import hyperdive_cdp as hcdp
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_hindi as hi
import hyperdive_speed as hsp
import hyperdive_voice as hv


class _V33HindiMockCDPServer:
    """Real localhost RFC 6455 CDP server verifying Devanagari & cross-lingual Hindi queries."""

    def __init__(self):
        self.exprs = []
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
        elif length == 127:
            length = struct.unpack("!Q", conn.recv(8))[0]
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
                    "title": "YouTube - Brave",
                    "url": "https://www.youtube.com/",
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
                    if m == "Runtime.evaluate":
                        expr = p.get("expression", "")
                        self.exprs.append(expr)
                        if "elementFromPoint" in expr:
                            val = {"ok": True, "on_target": True, "cx": 420, "cy": 260, "iw": 1920, "ih": 960, "sx": 420, "sy": 348}
                        elif "triggerFallback" in expr:
                            val = {"retried_native": False, "state_changed": True, "url_changed": False, "before_label": "Subscribe", "after_label": "Subscribed", "popup_opened": False, "popup_buttons": []}
                        else:
                            val = {"found": True, "label": "Subscribe", "tag": "button", "role": "button", "score": 120, "cx": 420, "cy": 260, "iw": 1920, "ih": 960, "sx": 420, "sy": 348, "w": 90, "h": 34, "before_label": "Subscribe"}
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


class TestV33HindiPrecision(unittest.TestCase):
    # --- 1. Devanagari Digits, Timestamps & UI Alias Expansion ---
    def test_devanagari_digits_timestamps_and_ui_aliases(self):
        self.assertEqual(hi.normalize_devanagari_digits("६ मिनट ३० सेकंड"), "6 मिनट 30 सेकंड")
        self.assertEqual(hi.parse_hindi_timestamp_seconds("६ मिनट ३० सेकंड"), 390)
        self.assertEqual(hi.parse_hindi_timestamp_seconds("छह मिनट"), 360)
        self.assertEqual(hi.parse_hindi_timestamp_seconds("1 घंटा 5 मिनट 20 सेकंड"), 3920)
        self.assertEqual(hi.parse_hindi_timestamp_seconds("30 second"), 30)
        self.assertIn("subscribe", hi.expand_ui_query("सदस्यता लें"))
        self.assertIn("search", hi.expand_ui_query("खोजें"))

    # --- 2. 0ms PureCursor Local Planner for Hindi & Hinglish ---
    def test_hindi_and_hinglish_purecursor_local_plans(self):
        yt_win = {"title": "Home - YouTube - Brave", "wm_class": "brave-browser"}
        nt_win = {"title": "New tab - Brave", "wm_class": "brave-browser"}

        # Cursor-First in-page search preserves Devanagari text & English names without URL rewrite!
        self.assertEqual(
            ha.local_plan("यूट्यूब पर हिंदी गाने सर्च करो", yt_win),
            ("hyperdive_write", {"target": "Search", "text": "हिंदी गाने", "press_enter": True, "clear_first": True}),
        )
        self.assertEqual(
            ha.local_plan("youtube par Venom Tech search karo", yt_win),
            ("hyperdive_write", {"target": "Search", "text": "Venom Tech", "press_enter": True, "clear_first": True}),
        )
        self.assertEqual(
            ha.local_plan("भारत समाचार खोजो", yt_win),
            ("hyperdive_write", {"target": "Search", "text": "भारत समाचार", "press_enter": True, "clear_first": True}),
        )
        # From New tab, explicitly named site opens YouTube search
        self.assertEqual(
            ha.local_plan("यूट्यूब पर वेनम टेक सर्च करो", nt_win)[0],
            "hyperdive_open",
        )

        # Click, Hover, Select & Copy
        self.assertEqual(
            ha.local_plan("सब्सक्राइब पर क्लिक करो", yt_win),
            ("hyperdive_click", {"target": "सब्सक्राइब", "text_hint": "सब्सक्राइब"}),
        )
        self.assertEqual(
            ha.local_plan("Subscribe par hover karo", yt_win),
            ("hyperdive_click", {"target": "Subscribe", "text_hint": "Subscribe", "click_type": "hover"}),
        )
        self.assertEqual(
            ha.local_plan("टाइटल को सेलेक्ट करके कॉपी करो", yt_win),
            ("hyperdive_select_copy", {"target": "टाइटल", "copy": True}),
        )

        # Scroll, Tabs, Video Seek, Media, Speed Mode, Undo
        self.assertEqual(ha.local_plan("नीचे स्क्रॉल करो", yt_win), ("hyperdive_scroll", {"direction": "down", "amount": 6}))
        self.assertEqual(ha.local_plan("upar scroll karo", yt_win), ("hyperdive_scroll", {"direction": "up", "amount": 6}))
        self.assertEqual(ha.local_plan("तीसरा टैब बंद करो", yt_win), ("hyperdive_browser_tab", {"action": "close", "index": 3}))
        self.assertEqual(ha.local_plan("teesra tab band karo", yt_win), ("hyperdive_browser_tab", {"action": "close", "index": 3}))
        self.assertEqual(ha.local_plan("6 मिनट पर ले जाओ", yt_win), ("hyperdive_video_seek", {"mode": "absolute", "seconds": 360}))
        self.assertEqual(ha.local_plan("30 सेकंड आगे बढ़ाओ", yt_win), ("hyperdive_video_seek", {"mode": "relative", "delta_seconds": 30}))
        self.assertEqual(ha.local_plan("आवाज़ बढ़ाओ", yt_win), ("hyperdive_media", {"action": "vol_up"}))
        self.assertEqual(ha.local_plan("फास्ट मोड चालू करो", yt_win), ("hyperdive_speed_mode", {"mode": "fast"}))
        self.assertEqual(ha.local_plan("अंडू करो", yt_win), ("hyperdive_undo", {"kind": "undo", "repeat": 1}))

        # PureCursor live mode: 'नया टैब खोलो' & 'वापस जाओ' click visible browser UI first!
        prev_cm = hsp.CURSOR_CTRL.mode
        hsp.CURSOR_CTRL.set_mode("purecursor")
        try:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PYTEST_CURRENT_TEST", None)
                p_new = ha.local_plan("नया टैब खोलो", yt_win)
                p_back = ha.local_plan("वापस जाओ", yt_win)
        finally:
            hsp.CURSOR_CTRL.set_mode(prev_cm)
        self.assertEqual(p_new[0], "hyperdive_click")
        self.assertEqual(p_new[1]["_fallback_shortcut"], "ctrl+t")
        self.assertEqual(p_back[0], "hyperdive_click")
        self.assertEqual(p_back[1]["_fallback_shortcut"], "alt+Left")

    # --- 3. CDP Preserves Devanagari Unicode & Cross-Lingual Synonyms ---
    def test_cdp_preserves_devanagari_unicode_and_cross_lingual_map(self):
        self.assertIn(r"\u0900-\u097f", hcdp._JS_FIND_CLICKABLE)
        self.assertIn("सदस्यता लें", hcdp._JS_FIND_CLICKABLE)
        self.assertIn("खोज", hcdp._JS_FOCUS_INPUT)
        srv = _V33HindiMockCDPServer()
        try:
            cli = hcdp.HyperDiveCDPClient(port=srv.port)
            res = cli.click("सदस्यता लें", window_title="YouTube - Brave")
            self.assertTrue(res and res["ok"], res)
            self.assertTrue(any("\\u0938\\u0926\\u0938\\u094d\\u092f\\u0924\\u093e" in e or "सदस्यता" in e for e in srv.exprs))
        finally:
            srv.close()

    # --- 4. Grounding Preserves Devanagari OCR Phrases & Hindi Search/Composer Labels ---
    def test_grounding_preserves_devanagari_ocr_phrases_and_regexes(self):
        self.assertTrue(g.SEARCH.search("खोजें"))
        self.assertTrue(g.COMPOSER.search("अपना संदेश लिखें"))
        bounds = g.Bounds(0, 0, 1920, 1080)
        ocr_words = [("सदस्यता", 400, 200, 470, 224), ("लें", 475, 200, 500, 224)]
        lbls = g.extract_screen_labels([], ocr_words, bounds)
        self.assertTrue(any("सदस्यता" in (it.get("label") or it.get("name") or "") for it in lbls), lbls)

    # --- 5. Forced UTF-8 Clipboard Paste For Devanagari Text (Never Broken xdotool type!) ---
    def test_write_skydive_forces_utf8_clipboard_paste_for_devanagari_even_in_typewriter_mode(self):
        act = hd.LinuxFastActuator(NS(mon_left=0, mon_top=0, screen_w=1920, screen_h=1080))
        with patch.object(hd, "clipboard_op", return_value={"ok": True, "via": "xclip", "text": "नमस्ते"}), \
             patch.object(hd, "is_foreground_terminal", return_value=False), \
             patch.object(hd.subprocess, "run", return_value=NS(returncode=0)) as mock_run, \
             patch.object(hd.time, "sleep", lambda _: None):
            out = act.write_skydive("नमस्ते", press_enter=False, clear_first=False, mode="typewriter")
        self.assertIn("paste:xclip", out)
        # Ensure xdotool type was NEVER invoked on Devanagari text!
        for call_args in mock_run.call_args_list:
            cmd = call_args[0][0]
            self.assertNotIn("type", cmd)

    # --- 6. Devanagari Hindi Echo Suppression & Purnaviram Merging ---
    def test_hindi_echo_detection_and_purnaviram_merge(self):
        self.assertTrue(hv.is_self_echo("मैंने यूट्यूब पर वेनम टेक खोल दिया है", "मैंने यूट्यूब पर वेनम टेक खोल दिया है।", 1.2))
        self.assertFalse(hv.is_self_echo("नीचे स्क्रॉल करो भाई", "मैंने यूट्यूब पर वेनम टेक खोल दिया है।", 1.2))
        merged = hv.merge_transcript("हो गया।", "सब्सक्राइब कर दिया।")
        self.assertEqual(merged, "हो गया। सब्सक्राइब कर दिया।")


if __name__ == "__main__":
    unittest.main(verbosity=2)
