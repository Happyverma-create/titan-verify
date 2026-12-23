"""HyperDive V24 WarpSpeed + Bulletproof GitHub Search offline test suite."""
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_actions as ha
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_voice as hv
import hyperdive_watcher as hw

README_WIN = dict(title="freefall/clients/README.md at main · walidboulanouar/freefall - Brave", wm_class="brave-browser", dec_id="81", pid=811)
BRAVE_WIN = dict(title="New tab - Brave", wm_class="brave-browser", dec_id="82", pid=822)
BASE_IMG = Image.new("RGB", (1920, 1080), "#0d1117")


class TestV24WarpSpeed(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Bulletproof Direct-URL GitHub Search & Releases (Fixes "search for opensky"!) ---
    def test_github_search_natural_phrases_and_direct_url_navigation(self):
        self.assertEqual(
            ha.local_plan("look for open sky on github", README_WIN),
            ("hyperdive_github", {"action": "search", "query": "open sky", "in_repo": False}),
        )
        self.assertEqual(
            ha.local_plan("go and find a repo called open sky", README_WIN),
            ("hyperdive_github", {"action": "search", "query": "open sky", "in_repo": False}),
        )
        self.assertEqual(
            ha.local_plan("search opensky on github", BRAVE_WIN),
            ("hyperdive_github", {"action": "search", "query": "opensky", "in_repo": False}),
        )
        self.assertEqual(
            ha.local_plan("click on releases tab on github", README_WIN),
            ("hyperdive_github", {"action": "nav", "section": "releases"}),
        )

        # Direct URL navigation via Ctrl+L -> Ctrl+V -> Return (NEVER hijacked by repo: pre-fill!)
        act = Mock()
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        clip = {"val": "https://github.com/walidboulanouar/freefall/blob/main/clients/README.md"}
        def fake_clip(op, txt=""):
            if op == "get":
                return {"ok": True, "text": clip["val"]}
            clip["val"] = txt
            return {"ok": True}
        with patch.object(ha.time, "sleep", lambda _: None):
            r = ha.run_github_action(
                act, README_WIN, {"action": "search", "query": "OpenSky", "in_repo": False},
                clipboard_fn=fake_clip, is_browser_fn=hd._browser,
            )
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["tier"], "github:search_url")
        self.assertEqual(r["url"], "https://github.com/search?q=OpenSky&type=repositories")
        self.assertEqual([c.args[0] for c in act.press_keys.call_args_list], ["ctrl+l", "ctrl+v", "Return"])

        # Releases URL navigation on README_WIN!
        act.reset_mock()
        clip["val"] = "https://github.com/walidboulanouar/freefall/blob/main/clients/README.md"
        with patch.object(ha.time, "sleep", lambda _: None):
            r_rel = ha.run_github_action(
                act, README_WIN, {"action": "nav", "section": "releases"},
                clipboard_fn=fake_clip, is_browser_fn=hd._browser,
            )
        self.assertTrue(r_rel["ok"], r_rel)
        self.assertEqual(r_rel["tier"], "github:releases_url")
        self.assertEqual(r_rel["url"], "https://github.com/walidboulanouar/freefall/releases")

    # --- 2. WarpSpeed 0ms Watcher-OCR FIRST (Never Runs Redundant Synchronous Full-Screen OCR!) ---
    def test_ground_click_hits_watcher_ocr_before_synchronous_tesseract(self):
        w = hw.LiveScreenWatcher(interval_s=0.05)
        scr = NS(capture_native_pil=lambda: (BASE_IMG, 0, 0, 1920, 1080))
        watcher_ocr = NS(available=True, words=lambda im: [("releases", 433, 280, 453, 287)] if im.size == (640, 293) else [])
        w.start(scr, NS(available=False), watcher_ocr, lambda: README_WIN)
        try:
            for _ in range(40):
                if w.live_screen_elements():
                    break
                time.sleep(0.02)
            # Grounder's synchronous OCR MUST NOT BE CALLED because 20Hz watcher already indexed it!
            sync_ocr = NS(available=True, words=Mock(side_effect=AssertionError("Should NOT run slow sync OCR!")), last_error="")
            with patch.object(hd, "LIVE_WATCHER", w), \
                 patch.object(hd, "ATSPI", NS(available=False)):
                loc = hd._ground_click_v14(
                    scr, NS(ocr=sync_ocr, tabs=g.TabIndex()),
                    "Releases", mode="click", title=README_WIN["title"], window_id=README_WIN["dec_id"],
                )
            self.assertTrue(loc["ok"], loc)
            self.assertEqual(loc["tier"], "watcher:ocr")
            self.assertLess(loc["grounding_ms"], 80.0)
        finally:
            w.stop()

    # --- 3. Zero-Echo Extended Window Blocks Delayed AI Speaker Tail ---
    def test_is_self_echo_blocks_delayed_speaker_tail_up_to_6s(self):
        self.assertTrue(hv.is_self_echo("I have opened the Releases page for you.", "I have opened the Releases page for you.", 5.0))
        self.assertFalse(hv.is_self_echo("Click issues on GitHub.", "I have opened the Releases page for you.", 2.0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
