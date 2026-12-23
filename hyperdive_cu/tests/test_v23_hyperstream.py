"""HyperDive V23 HyperStream 20Hz + Anchor-Zoom + GitHub Ultra-Engine offline test suite."""
import io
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

GH_WIN = dict(title="walidboulanouar/freefall · GitHub - Brave", wm_class="brave-browser", dec_id="71", pid=711)
BRAVE_WIN = dict(title="Extensions - Brave", wm_class="brave-browser", dec_id="72", pid=722)
CODE_WIN = dict(title="main.py - Skytest - Visual Studio Code", wm_class='"com.microsoft.vscode", "com.microsoft.VSCode"', dec_id="73", pid=733)
VIEW = g.Bounds(0, 0, 1920, 1080)
IMG_A = Image.new("RGB", (1920, 1080), "#0d1117")
IMG_B = Image.new("RGB", (1920, 1080), "#161b22")
IMG_B.paste("white", (300, 200, 900, 500))


class TestV23HyperStream(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Browser Shortcut Regression Guarantee (open new tab -> ctrl+t, repeat=1, shortcut="ctrl+t") ---
    def test_browser_shortcuts_preserve_exact_v16_contract(self):
        scr = NS(capture_native_pil=lambda: (IMG_A, 0, 0, 1920, 1080), capture_jpeg=lambda **kw: NS(jpeg_bytes=b"jpg"))
        gr = NS(ocr=NS(available=False), tabs=g.TabIndex())
        for target, shortcut in hd._BROWSER_KEYS.items():
            act = Mock()
            act.press_keys.return_value = f"key({shortcut})"
            with patch.object(hd, "_window", return_value=BRAVE_WIN), \
                 patch.object(hd, "ensure_real_window_focused", return_value=BRAVE_WIN):
                res = hd.execute_tool_call(scr, act, gr, "hyperdive_click", {"target": target})
            act.press_keys.assert_called_once_with(shortcut, repeat=1)
            act.click_smooth.assert_not_called()
            self.assertEqual(res.get("shortcut"), shortcut, (target, res))

    # --- 2. True 20Hz (0.05s) Live Screen Watcher + Differential FastScreenEngine + /frame.jpg ---
    def test_20hz_watcher_default_interval_and_live_jpeg_buffer(self):
        w = hw.LiveScreenWatcher()
        self.assertLessEqual(w.interval_s, 0.05)
        frames = [IMG_A, IMG_B]
        idx = {"i": 0}
        def cap():
            im = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] = min(idx["i"] + 1, len(frames) - 1)
            return (im, 0, 0, 1920, 1080)
        scr = NS(capture_native_pil=cap)
        ocr = NS(available=True, words=lambda im: [("issues", 200, 140, 250, 156)])
        w.start(scr, NS(available=False), ocr, lambda: GH_WIN)
        try:
            for _ in range(40):
                if w.latest_jpeg() and w.live_screen_elements() and w._ticks >= 2:
                    break
                time.sleep(0.025)
            jpg = w.latest_jpeg()
            self.assertTrue(len(jpg) > 200 and jpg[:2] == b"\xff\xd8")
            self.assertGreaterEqual(w._ticks, 2)
            self.assertTrue(any("issues" in e.lower() for e in w.live_screen_elements()))
        finally:
            w.stop()

    def test_fast_screen_engine_20hz_differential_ring(self):
        fse = hd.FastScreenEngine.__new__(hd.FastScreenEngine)
        fse.live_w, fse.live_h, fse.jpeg_quality, fse.ruler_overlay = 1280, 720, 72, False
        fse._cap_lock = hd.threading.Lock()
        fse._bg_stop = hd.threading.Event()
        fse._bg_thread = None
        fse._latest_frame = None
        fse._latest_native = None
        fse._stream_hz_actual = 0.0
        fse._frame_lock = hd.threading.Lock()
        fse.mon_left, fse.mon_top, fse.screen_w, fse.screen_h = 0, 0, 1920, 1080
        fse.capture_native_pil = lambda: (IMG_A, 0, 0, 1920, 1080)
        encode_calls = {"n": 0}
        orig_cap = hd.FastScreenEngine.capture_jpeg
        def counting_cap(self_obj, **kw):
            encode_calls["n"] += 1
            return orig_cap(self_obj, **kw)
        fse.capture_jpeg = lambda **kw: counting_cap(fse, **kw)
        fse.start_background_capture(hz=20.0)
        try:
            time.sleep(0.22)
            fr = fse.get_latest_or_capture(max_age_ms=200.0)
            nat = fse.get_latest_native(max_age_ms=200.0)
            self.assertEqual(nat[0].size, (1920, 1080))
            self.assertTrue(len(fr.jpeg_bytes) > 100)
            # Differential encoding: static screen encoded JPEG ONLY ONCE despite multiple 20Hz ticks!
            self.assertEqual(encode_calls["n"], 1)
        finally:
            fse.stop_background_capture()

    # --- 3. GitHub Native Ultra-Engine (Zero Misclicks on GitHub!) ---
    def test_github_native_local_plans_and_execution(self):
        self.assertEqual(ha.local_plan("click issues", GH_WIN), ("hyperdive_github", {"action": "nav", "section": "issues"}))
        self.assertEqual(ha.local_plan("open pull requests on github", GH_WIN), ("hyperdive_github", {"action": "nav", "section": "pull requests"}))
        self.assertEqual(ha.local_plan("go to actions tab", GH_WIN), ("hyperdive_github", {"action": "nav", "section": "actions"}))
        self.assertEqual(ha.local_plan("search freefall on github", BRAVE_WIN), ("hyperdive_github", {"action": "search", "query": "freefall", "in_repo": False}))
        self.assertEqual(ha.local_plan("find file main.py", GH_WIN), ("hyperdive_github", {"action": "find_file", "query": "main.py"}))
        self.assertEqual(ha.local_plan("create a new issue", GH_WIN), ("hyperdive_github", {"action": "new_issue"}))
        # Must NOT hijack non-GitHub windows!
        self.assertIsNone(ha.local_plan("click issues", BRAVE_WIN))

        act = Mock()
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        act.write_skydive.side_effect = lambda s, *a: f"write({s})"
        with patch.object(ha.time, "sleep", lambda _: None):
            r_nav = ha.run_github_action(act, GH_WIN, {"action": "nav", "section": "pull requests"})
            self.assertTrue(r_nav["ok"])
            self.assertEqual([c.args[0] for c in act.press_keys.call_args_list], ["Escape", "g", "p"])

            act.reset_mock()
            r_srch = ha.run_github_action(act, GH_WIN, {"action": "search", "query": "hyperdive"})
            self.assertTrue(r_srch["ok"])
            self.assertEqual(r_srch["tier"], "github:search_url")
            self.assertIn("github.com/search?q=hyperdive", r_srch["url"])
            self.assertEqual([c.args[0] for c in act.press_keys.call_args_list], ["ctrl+l", "Return"])

    # --- 4. GitHub Multi-Word / Punctuation OCR & Anchor-Zoom for Extension Toggles ---
    def test_github_filename_and_repo_ocr_matching(self):
        words = [
            ("walidboulanouar", 100, 90, 210, 106),
            ("/", 213, 90, 220, 106),
            ("freefall", 223, 90, 280, 106),
            ("main", 140, 320, 175, 336),
            (".", 177, 320, 181, 336),
            ("py", 183, 320, 200, 336),
        ]
        cands = list(g.ocr_candidates(words, 0, 0))
        hit_repo = g.rank(cands, "walidboulanouar/freefall", "click", VIEW, ocr=True)
        self.assertIsNotNone(hit_repo)
        hit_file = g.rank(cands, "main.py", "click", VIEW, ocr=True)
        self.assertIsNotNone(hit_file)

    def test_anchor_zoom_locks_onto_extension_toggle_card_in_one_call(self):
        anchor, ctrl = g.extract_anchor_phrase("AI Detector - BitMind toggle switch")
        self.assertEqual(anchor, "AI Detector - BitMind")
        self.assertEqual(ctrl, "toggle switch")

        # Simulate Brave Extensions page where OCR sees "AI Detector - BitMind" at (420, 340)
        ocr_words = [
            ("ai", 360, 332, 378, 348),
            ("detector", 384, 332, 446, 348),
            ("-", 450, 332, 456, 348),
            ("bitmind", 460, 332, 520, 348),
        ]
        seen_crops = []
        def fake_vis(**kw):
            im = Image.open(io.BytesIO(kw["jpeg_bytes"]))
            seen_crops.append((im.size, kw["prompt"]))
            return {"found": True, "x": 800, "y": 750}, "gemini:flash-lite", 120.0

        scr = NS(capture_native_pil=lambda: (IMG_A, 0, 0, 1920, 1080))
        ocr = NS(available=True, words=lambda im: ocr_words, last_error="")
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd._hd_router.ROUTER, "vision_json", side_effect=fake_vis):
            loc = hd._ground_click_v14(scr, NS(ocr=ocr, tabs=g.TabIndex()), "AI Detector - BitMind toggle switch", mode="click", title="Extensions - Brave")
        self.assertTrue(loc["ok"], loc)
        self.assertIn("anchor_zoom:", loc["tier"])
        # Only ONE tight 680x360 card vision call instead of blind full-screen + retry!
        self.assertEqual(len(seen_crops), 1)
        self.assertEqual(seen_crops[0][0], (680, 360))
        self.assertIn("toggle switch", seen_crops[0][1])

    # --- 5. Telemetry Server /frame.jpg Endpoint ---
    def test_telemetry_frame_jpg_endpoint(self):
        import socket
        if getattr(socket.socket.connect, "__name__", "") == "forbidden":
            return
        hub = ht.TelemetryHub(maxlen=20)
        url = hub.start_server("127.0.0.1", 18775)
        try:
            buf = io.BytesIO()
            IMG_A.resize((160, 90)).save(buf, format="JPEG")
            with patch.object(hw.LIVE_WATCHER, "latest_jpeg", return_value=buf.getvalue()):
                with urllib.request.urlopen(url + "/frame.jpg", timeout=2.0) as r:
                    data = r.read()
                    self.assertEqual(r.status, 200)
                    self.assertEqual(data[:2], b"\xff\xd8")
        finally:
            hub.stop_server()


if __name__ == "__main__":
    unittest.main(verbosity=2)
