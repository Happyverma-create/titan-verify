"""HyperDive V34 Apex30Hz DualMode — Default Mode (Normal Hybrid) + PureCursor 30Hz Live Hover-Lock
& Micro-Zoom Accuracy Test Suite."""
import os
from pathlib import Path
import sys
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import hyperdive_actions as ha
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_router as hr
import hyperdive_speed as hsp


class TestV34Apex30HzDualMode(unittest.TestCase):
    # --- 1. Default Mode Is ON By Default & Toggleable Between default <-> purecursor ---
    def test_cursor_mode_controller_defaults_to_default_and_toggles_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            ctrl = hsp.CursorModeController(path=Path(td) / "cursor_mode.json")
            self.assertEqual(ctrl.mode, "default")
            self.assertTrue(ctrl.is_default())
            self.assertFalse(ctrl.is_purecursor())
            r1 = ctrl.set_mode("purecursor")
            self.assertTrue(r1["ok"] and ctrl.is_purecursor())
            r2 = ctrl.cycle()
            self.assertTrue(r2["ok"] and ctrl.is_default())
            # Reload from disk persists cleanly
            ctrl.set_mode("purecursor")
            ctrl2 = hsp.CursorModeController(path=Path(td) / "cursor_mode.json")
            self.assertEqual(ctrl2.mode, "purecursor")

    # --- 2. 0ms Local Voice Mode Switching in English, Hindi & Hinglish ---
    def test_local_plan_cursor_mode_voice_switches_english_and_hindi(self):
        win = {"title": "YouTube - Brave", "wm_class": "brave-browser"}
        self.assertEqual(ha.local_plan("switch to pure cursor mode", win), ("hyperdive_cursor_mode", {"mode": "purecursor"}))
        self.assertEqual(ha.local_plan("back to default mode", win), ("hyperdive_cursor_mode", {"mode": "default"}))
        self.assertEqual(ha.local_plan("normal mode", win), ("hyperdive_cursor_mode", {"mode": "default"}))
        self.assertEqual(ha.local_plan("प्योर कर्सर मोड चालू करो", win), ("hyperdive_cursor_mode", {"mode": "purecursor"}))
        self.assertEqual(ha.local_plan("डिफ़ॉल्ट मोड लगाओ", win), ("hyperdive_cursor_mode", {"mode": "default"}))
        self.assertEqual(ha.local_plan("normal mode karo", win), ("hyperdive_cursor_mode", {"mode": "default"}))

    # --- 3. Default Mode Restores Instant Browser Shortcuts While PureCursor Mode Routes to 30Hz Cursor ---
    def test_default_mode_uses_fast_shortcuts_and_purecursor_uses_cursor_click(self):
        win = {"title": "YouTube - Brave", "wm_class": "brave-browser"}
        prev_cm = hsp.CURSOR_CTRL.mode
        try:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PYTEST_CURRENT_TEST", None)
                hsp.CURSOR_CTRL.set_mode("default")
                self.assertEqual(ha.local_plan("open a new tab", win)[0], "hyperdive_key")
                self.assertEqual(ha.local_plan("refresh this page", win)[0], "hyperdive_key")
                hsp.CURSOR_CTRL.set_mode("purecursor")
                self.assertEqual(ha.local_plan("open a new tab", win)[0], "hyperdive_click")
                self.assertEqual(ha.local_plan("refresh this page", win)[0], "hyperdive_click")
        finally:
            hsp.CURSOR_CTRL.set_mode(prev_cm)

    # --- 4. PureCursor 30Hz NEVER Blind-Clicks Blurry ruler_direct — Runs 2x High-Res Micro-Zoom! ---
    def test_purecursor_refuses_blind_ruler_direct_and_refines_via_vision_zoom(self):
        img = Image.new("RGB", (1920, 1080), "#10141e")
        scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080), capture_jpeg=lambda **kw: NS(jpeg_bytes=b"jpg"))
        vision_calls = []

        def fake_vision(**kw):
            vision_calls.append(kw)
            return {"found": True, "x": 510, "y": 505}, "fake-fast", 12

        with patch.object(hd, "CURSOR_FIRST_ONLY", True), \
             patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hr.ROUTER, "vision_json", side_effect=fake_vision):
            hd._GROUND_CACHE.clear()
            hd.CLICK_GUARD = g.ClickStagnationGuard()
            loc = hd._ground_click_v14(
                scr, NS(ocr=NS(available=False), tabs=g.TabIndex()),
                "video thumbnail", x_norm=500, y_norm=500, mode="click",
            )
        self.assertTrue(loc["ok"], loc)
        self.assertNotEqual(loc["tier"], "ruler_direct")
        self.assertGreaterEqual(len(vision_calls), 1)

    # --- 5. PureCursor 30Hz Live Hover-Lock Micro-Probe Snaps Off-Center Click Straight Onto Button! ---
    def test_hover_lock_30hz_micro_probe_snaps_onto_adjacent_interactive_pixel(self):
        base_img = Image.new("RGB", (800, 600), "#111827")
        hover_img = base_img.copy()
        # Real button sits 14px BELOW initial (400, 300) at (400, 314)!
        ImageDraw.Draw(hover_img).rectangle((372, 298, 428, 330), fill="#38bdf8")

        pos = {"xy": (100, 100)}
        class _FakePtr:
            native_ok = True
            def glide_to(self, x, y, on_visual_fx=None):
                pos["xy"] = (x, y)
            def move_instant(self, x, y):
                pos["xy"] = (x, y)
            def cursor_shape(self):
                # Interactive pointer shape activates at (400, 314)!
                return "hand2" if pos["xy"] == (400, 314) else "left_ptr"

        class _Fake30HzScreen:
            def get_latest_native(self, max_age_ms=32.0):
                return (hover_img if pos["xy"] == (400, 314) else base_img), 0, 0, 800, 600

        with patch.object(hd.time, "sleep", lambda _: None):
            hx, hy, locked, note = hd._hover_lock_30hz(
                _Fake30HzScreen(), NS(ptr=_FakePtr()), base_img, g.Bounds(0, 0, 800, 600), 400, 300, 0, 0
            )
        self.assertTrue(locked, note)
        self.assertEqual((hx, hy), (400, 314))
        self.assertIn("30hz_probe_cursor", note)

    # --- 6. Decoupled 30Hz Background Capture Updates Native Frame Fast Without Encoding JPEG 30x/sec ---
    def test_decoupled_30hz_capture_updates_native_ring_without_jpeg_spam(self):
        scr = hd.FastScreenEngine(live_w=640, live_h=360, jpeg_quality=60, ruler_overlay=False)
        nat_count = {"n": 0}
        jpg_count = {"n": 0}
        frame_a = Image.new("RGB", (128, 72), "#111111")
        frame_b = Image.new("RGB", (128, 72), "#eeeeee")

        def fake_nat():
            nat_count["n"] += 1
            return (frame_a if nat_count["n"] % 2 == 0 else frame_b), 0, 0, 128, 72

        def fake_jpg(**kw):
            jpg_count["n"] += 1
            return hd.FrameStats(b"jpg", 128, 72, 1.0, f"h{jpg_count['n']}", time.perf_counter(), 0, 0, 128, 72)

        with patch.object(scr, "capture_native_pil", side_effect=fake_nat), \
             patch.object(scr, "capture_jpeg", side_effect=fake_jpg):
            scr.start_background_capture(hz=30.0)
            time.sleep(0.28)
            scr.stop_background_capture()
        # Native ring ran at high rate (>=5 frames in 280ms), while JPEG encoding ran <=2 times!
        self.assertGreaterEqual(nat_count["n"], 5)
        self.assertLessEqual(jpg_count["n"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
