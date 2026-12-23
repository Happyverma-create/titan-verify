"""HyperDive V20 PhantomCursor + Live Vision Sync offline test suite."""
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_watcher as hw

VIEW = g.Bounds(0, 0, 1920, 1080)
BRAVE_WIN = dict(title="walidboulanouar/freefall - Brave", wm_class="brave-browser", dec_id="31", pid=311)
BASE_IMG = Image.new("RGB", (1920, 1080), "#0d1117")


class TestV20PhantomCursor(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. GitHub Badge & Web App OCR Click Accuracy ---
    def test_github_badge_ocr_matches_cleanly(self):
        # Simulated GitHub top nav row: "Code" | "Issues" "14" | "Pull" "requests" "3" | "Actions"
        words = [
            ("code", 110, 140, 146, 154),
            ("issues", 180, 140, 224, 154),
            ("14", 229, 140, 245, 154),
            ("pull", 280, 140, 306, 154),
            ("requests", 311, 140, 372, 154),
            ("3", 377, 140, 387, 154),
            ("actions", 420, 140, 470, 154),
        ]
        cands = list(g.ocr_candidates(words, 0, 0))
        hit_issues = g.rank(cands, "Issues", "click", VIEW, ocr=True)
        self.assertIsNotNone(hit_issues)
        self.assertEqual(hit_issues["px"], (180 + 224) // 2)

        hit_pr = g.rank(cands, "Pull requests", "click", VIEW, ocr=True)
        self.assertIsNotNone(hit_pr)
        self.assertEqual(hit_pr["px"], (280 + 372) // 2)

        # Unsafe partial word match MUST STILL BE REJECTED!
        kill_cands = list(g.ocr_candidates([("kill", 80, 90, 109, 102), ("terminal", 113, 90, 173, 102)], 0, 0))
        self.assertIsNone(g.rank(kill_cands, "Terminal", "click", VIEW, ocr=True))

    def test_extract_screen_labels_builds_clean_map(self):
        words = [
            ("sign", 1740, 50, 1770, 64),
            ("in", 1774, 50, 1788, 64),
            ("issues", 180, 140, 224, 154),
            ("14", 229, 140, 245, 154),
        ]
        labels = g.extract_screen_labels([], words, VIEW, limit=10)
        names = [x["label"] for x in labels]
        self.assertIn("sign in", names)
        self.assertIn("issues", names)
        self.assertNotIn("14", names)

    # --- 2. 1-Second Live Screen Viewer (Default Local OCR + 2x Header Scan + Elements Map) ---
    def test_watcher_default_local_ocr_and_2x_header_populates_elements(self):
        w = hw.LiveScreenWatcher(interval_s=1.0)
        scr = NS(capture_native_pil=lambda: (BASE_IMG, 0, 0, 1920, 1080))
        seen_sizes = []
        def fake_words(im):
            seen_sizes.append(im.size)
            if im.size == (1280, 133):
                return [("sign", 780, 48, 810, 62), ("in", 814, 48, 828, 62)]
            return [("issues", 180, 140, 224, 154), ("14", 229, 140, 245, 154)]
        ocr = NS(available=True, words=fake_words)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HYPERDIVE_WATCHER_OCR", None)
            w.start(scr, NS(available=False), ocr, lambda: BRAVE_WIN)
            try:
                for _ in range(30):
                    if w.live_screen_elements():
                        break
                    time.sleep(0.02)
                els = w.live_screen_elements()
                self.assertTrue(any("sign in" in e.lower() for e in els), f"Expected 'sign in' in {els}")
                # Confirmed 2x header half-crops (960x240) were scanned!
                self.assertIn((1280, 133), seen_sizes)
            finally:
                w.stop()

    # --- 3. Deterministic Browser Address Bar (Never Says "Not Clicked on Address Bar"!) ---
    def test_address_bar_works_without_atspi_and_without_vision_stall(self):
        after_img = BASE_IMG.copy()
        after_img.paste("white", (140, 44, 640, 74))
        frames = [BASE_IMG, BASE_IMG, after_img]
        idx = {"i": 0}
        def cap():
            im = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return (im, 0, 0, 1920, 1080)
        scr = NS(capture_native_pil=cap, capture_jpeg=lambda **kw: NS(jpeg_bytes=b"mock"))

        act = Mock()
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        act.write_skydive.side_effect = lambda s, *a: f"write({s})"
        ocr = NS(available=True, read_region_text=Mock(side_effect=["github . com", "new tab"]))
        visual_events = []

        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_window", return_value=BRAVE_WIN), \
             patch.object(hd, "ensure_real_window_focused", return_value=BRAVE_WIN), \
             patch.object(hd, "_fast_xy_vision_locate", side_effect=AssertionError("Should NOT call vision!")), \
             patch.object(hd._hd_router.ROUTER, "vision_json", side_effect=AssertionError("Should NOT call vision!")), \
             patch.object(hd.time, "sleep", lambda _: None):
            res = hd._write(
                scr, act, NS(ocr=ocr, tabs=g.TabIndex()),
                {"target": "Brave address bar", "text": "github.com", "press_enter": True},
                None,
                lambda x, y, k: visual_events.append((x, y, k)),
            )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["tier"], "keyboard:ctrl+l")
        self.assertTrue(res["typed"])
        self.assertTrue(res["enter_pressed"])
        keys = [c.args[0] for c in act.press_keys.call_args_list]
        self.assertEqual(keys, ["ctrl+l", "Return"])
        # Verified custom cursor got both click-lock and typewriter pulse!
        kinds = [ev[2] for ev in visual_events]
        self.assertIn("click", kinds)
        self.assertIn("type", kinds)

    def test_is_address_bar_target_variants(self):
        for tgt, txt, exp in [
            ("address bar", "github.com", True),
            ("Brave address bar", "https://github.com", True),
            ("URL input", "atcoder.jp", True),
            ("omnibox", "google.com", True),
            ("search bar", "github.com", True),
            ("search bar", "python tutorials", False),
            ("Ask Gemini", "hello", False),
        ]:
            self.assertEqual(hd._is_address_bar_target(tgt, txt), exp, (tgt, txt))

    # --- 4. Fast Typewriter & Smooth Glide Visual Events ---
    def test_glide_emits_smooth_steps_to_agent_cursor(self):
        hd.SPEED_CTRL.set_mode("balanced")
        ptr = hd.X11SmoothPointer.__new__(hd.X11SmoothPointer)
        ptr.native_ok = True
        ptr.get_pos = lambda: (100, 100)
        ptr.move_instant = Mock()
        events = []
        with patch.object(hd.time, "sleep", lambda _: None):
            ptr.glide_to(900, 600, on_visual_fx=lambda x, y, k: events.append((x, y, k)))
        self.assertGreaterEqual(len(events), 6)
        self.assertEqual(events[-1], (900, 600, "glide"))
        self.assertTrue(all(e[2] == "glide" for e in events))

    def test_typewriter_mode_uses_fast_typing_for_normal_strings(self):
        act = hd.LinuxFastActuator.__new__(hd.LinuxFastActuator)
        ran = []
        with patch.object(hd.shutil, "which", return_value="/usr/bin/xdotool"), \
             patch.object(hd.subprocess, "run", side_effect=lambda cmd, **kw: ran.append(cmd) or Mock(returncode=0)):
            out = act.write_skydive("https://github.com/walidboulanouar/freefall", False, False, "typewriter")
        self.assertIn("typewriter", out)
        self.assertEqual(ran[0][0:3], ["xdotool", "type", "--delay"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
