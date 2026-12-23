"""HyperDive V19 TurboPulse offline regression suite (unittest + pytest compatible)."""
import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
import urllib.request

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_actions as ha
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_telemetry as ht
import hyperdive_watcher as hw

FRAME_A = Image.new("RGB", (1920, 1080), "#121620")
FRAME_B = Image.new("RGB", (1920, 1080), "#252b38")
FRAME_B.paste("white", (200, 120, 900, 620))

BRAVE_WIN = dict(title="New Tab - Brave", wm_class="brave-browser", dec_id="11", pid=111)
CHROME_WIN = dict(title="New Tab - Google Chrome", wm_class="google-chrome", dec_id="12", pid=112)
FF_WIN = dict(title="Mozilla Firefox", wm_class="firefox", dec_id="13", pid=113)
CODE_WIN = dict(title="main.py - proj - Visual Studio Code", wm_class='"com.microsoft.vscode", "com.microsoft.VSCode"', dec_id="14", pid=114)


class TestV19TurboPulse(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Built-in Local Telemetry & 1-Click Copy Server ---
    def test_telemetry_hub_sanitizes_and_formats_report(self):
        hub = ht.TelemetryHub(maxlen=50)
        hub.record("user", text="open extensions in brave", api_key="sk-secret-123", token="tok-abc")
        hub.record("tool", tool="hyperdive_open", ok=True, ms=82.4, tier="browser_url", summary="brave://extensions")
        hub.record("model", model="gemini:gemini-3.5-flash-lite", ok=False, error="HTTP 429")
        hub.set_watcher_snapshot({"window": "Extensions - Brave", "controls_count": 34, "ocr_words_count": 77, "tick_ms": 48.2, "ai_page": "Brave Extensions"})
        st = hub.snapshot()
        self.assertEqual(st["event_count"], 3)
        self.assertEqual(st["error_count"], 1)
        self.assertEqual(st["events"][0]["api_key"], "***")
        self.assertEqual(st["events"][0]["token"], "***")
        rep = hub.format_report()
        self.assertNotIn("sk-secret-123", rep)
        self.assertIn("open extensions in brave", rep)
        self.assertIn("brave://extensions", rep)
        self.assertIn("Brave Extensions", rep)

    def test_telemetry_http_server_endpoints(self):
        # Skip socket test if running under test_skydive_v16 offline socket blocker
        import socket
        if getattr(socket.socket.connect, "__name__", "") == "forbidden":
            return
        hub = ht.TelemetryHub(maxlen=20)
        hub.record("user", text="test telemetry server")
        url = hub.start_server("127.0.0.1", 18765)
        try:
            with urllib.request.urlopen(url + "/", timeout=2.0) as r:
                html = r.read().decode("utf-8")
                self.assertEqual(r.status, 200)
                self.assertIn("Copy Full Debug Report for Gemini", html)
            with urllib.request.urlopen(url + "/report", timeout=2.0) as r:
                txt = r.read().decode("utf-8")
                self.assertIn("test telemetry server", txt)
            with urllib.request.urlopen(url + "/api/state", timeout=2.0) as r:
                data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(data["event_count"], 1)
            req = urllib.request.Request(url + "/api/clear", method="POST")
            with urllib.request.urlopen(req, timeout=2.0) as r:
                self.assertTrue(json.loads(r.read().decode("utf-8"))["ok"])
            self.assertEqual(hub.snapshot()["event_count"], 0)
        finally:
            hub.stop_server()

    # --- 2. Instant Browser Internal Pages (<150ms, zero AI calls) ---
    def test_browser_internal_pages_local_plan_and_vscode_isolation(self):
        # Brave / Chrome / Firefox explicit & contextual
        self.assertEqual(ha.local_plan("open extensions in brave", CODE_WIN), ("hyperdive_open", {"target": "brave://extensions"}))
        self.assertEqual(ha.local_plan("open extensions", BRAVE_WIN), ("hyperdive_open", {"target": "brave://extensions"}))
        self.assertEqual(ha.local_plan("open extensions", CHROME_WIN), ("hyperdive_open", {"target": "chrome://extensions"}))
        self.assertEqual(ha.local_plan("open extensions", FF_WIN), ("hyperdive_open", {"target": "about:addons"}))
        self.assertEqual(ha.local_plan("open brave settings", CODE_WIN), ("hyperdive_open", {"target": "brave://settings"}))
        self.assertEqual(ha.local_plan("open bookmarks in brave", BRAVE_WIN), ("hyperdive_open", {"target": "brave://bookmarks"}))
        self.assertEqual(ha.local_plan("open passwords in brave", BRAVE_WIN), ("hyperdive_open", {"target": "brave://password-manager/passwords"}))

        # Preserve VS Code's own "open extensions" shortcut & Brave's "show downloads" shortcut!
        self.assertEqual(ha.local_plan("open extensions", CODE_WIN), ("hyperdive_key", {"keys": "ctrl+shift+x", "_scope_app": "code", "_shortcut": "ctrl+shift+x"}))
        self.assertEqual(ha.local_plan("show downloads", BRAVE_WIN), ("hyperdive_key", {"keys": "ctrl+j", "_scope_app": "browser", "_shortcut": "ctrl+j"}))

    def test_open_app_or_url_handles_brave_internal_scheme(self):
        launched = []
        def fake_popen(cmd, **kw):
            launched.append(cmd)
            return Mock()
        with patch.object(hd.shutil, "which", side_effect=lambda b: "/usr/bin/brave-browser" if b == "brave-browser" else None), \
             patch.object(hd.subprocess, "Popen", side_effect=fake_popen):
            r = hd.open_app_or_url("brave://extensions")
        self.assertTrue(r["ok"])
        self.assertEqual(r["opened_url"], "brave://extensions")
        self.assertEqual(launched, [["brave-browser", "brave://extensions"]])

    # --- 3. Parallel 1-Second Live Screen Watcher ("TurboPulse") ---
    def test_watcher_preindexes_and_accelerates_grounding_with_stale_protection(self):
        w = hw.LiveScreenWatcher(interval_s=1.0, ai_min_gap_s=0.1)
        cur_img = {"im": FRAME_A}
        scr = NS(capture_native_pil=lambda: (cur_img["im"], 0, 0, 1920, 1080))
        btn = dict(name="Developer mode", role="toggle button", px=1760, py=130, box=g.Bounds(1700, 114, 120, 32))
        atspi_calls = {"n": 0}
        def fake_controls(**kw):
            atspi_calls["n"] += 1
            return [btn]
        atspi = NS(available=True, controls=fake_controls)
        ocr = NS(available=True, words=lambda im: [("reload", 400, 300, 480, 324)])
        fake_router = NS(vision_json=Mock(return_value=(
            {"page": "Brave Extensions", "error": "", "landmarks": [{"label": "Load unpacked", "role": "button", "x": 120, "y": 180}]},
            "gemini:flash-lite",
            320.0,
        )))

        with patch.dict(hd.os.environ, {"HYPERDIVE_WATCHER_AI": "1", "HYPERDIVE_WATCHER_OCR": "1"}):
            w.start(scr, atspi, ocr, lambda: dict(BRAVE_WIN, title="Extensions - Brave"), router=fake_router, enable_ai=True)
        try:
            # Wait briefly for first tick + async AI landmark worker
            for _ in range(30):
                ctx = w.planner_context()
                if ctx.get("ai_page") == "Brave Extensions":
                    break
                time.sleep(0.03)
            self.assertEqual(w.planner_context().get("ai_page"), "Brave Extensions")

            # Use this watcher inside _ground_click_v14:
            # 1) Pre-indexed AT-SPI2 hit -> 0 extra D-Bus calls!
            calls_before = atspi_calls["n"]
            with patch.object(hd, "LIVE_WATCHER", w), \
                 patch.object(hd, "ATSPI", atspi), \
                 patch.object(hd, "_fast_xy_vision_locate", side_effect=AssertionError("Should NOT call blocking vision!")):
                r1 = hd._ground_click_v14(scr, NS(ocr=NS(available=False), tabs=g.TabIndex()), "Developer mode", mode="click", title="Extensions - Brave", window_id="11")
                self.assertTrue(r1["ok"])
                self.assertEqual((r1["px"], r1["py"]), (1760, 130))
                self.assertEqual(atspi_calls["n"], calls_before)

                # 2) Pre-warmed Parallel AI Landmark hit -> 0ms API wait!
                r2 = hd._ground_click_v14(scr, NS(ocr=NS(available=False), tabs=g.TabIndex()), "Load unpacked", mode="click", title="Extensions - Brave", window_id="11")
                self.assertTrue(r2["ok"], r2)
                self.assertIn("watcher:ai", r2["tier"])

            # 3) Stale frame protection: change frame -> get_fresh() MUST return None!
            _, dhash_b = g.fingerprints(FRAME_B)
            self.assertIsNone(w.get_fresh("11", "Extensions - Brave", dhash_b))
        finally:
            w.stop()

    # --- 4. Autopilot Fast Early-Stop (Zero Extra Useless Steps) ---

    def test_open_log_server_local_plan(self):
        self.assertEqual(ha.local_plan("open log server", BRAVE_WIN), ("hyperdive_open", {"target": "http://127.0.0.1:8765"}))
        self.assertEqual(ha.local_plan("open telemetry dashboard", CODE_WIN), ("hyperdive_open", {"target": "http://127.0.0.1:8765"}))

    def test_fast_nav_goal_early_stop(self):
        self.assertIsNotNone(hd._fast_nav_goal_achieved("open extensions in brave", "Extensions - Brave"))
        self.assertIsNotNone(hd._fast_nav_goal_achieved("show settings", "Settings - Brave"))
        # Must NOT false-positive when destination isn't open yet or on multi-step goals or errors!
        self.assertIsNone(hd._fast_nav_goal_achieved("open extensions in brave", "New Tab - Brave"))
        self.assertIsNone(hd._fast_nav_goal_achieved("open extensions in brave and enable developer mode", "Extensions - Brave"))
        self.assertIsNone(hd._fast_nav_goal_achieved("open extensions in brave", "Extensions - Brave", "Traceback error"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
