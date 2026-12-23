"""HyperDive V21 LaserGlow offline regression suite (Nth Tab + YouTube Seek + AT-SPI2=0 Write Fix + Fine Zoom + Glow Cursor)."""
import io
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_actions as ha
import hyperdive_engine as hd
import hyperdive_grounding as g

BRAVE_WIN = dict(title="YouTube - Brave", wm_class="brave-browser", dec_id="41", pid=411)
FF_WIN = dict(title="YouTube - Mozilla Firefox", wm_class="firefox", dec_id="42", pid=412)
BASE_IMG = Image.new("RGB", (1920, 1080), "#101218")


class TestV21LaserGlow(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Nth Browser Tab Control (Never Closes Wrong Current Tab!) ---
    def test_ordinal_browser_tab_parsing_and_execution(self):
        self.assertEqual(
            ha.local_plan("remove third tab in middle", BRAVE_WIN),
            ("hyperdive_browser_tab", {"action": "close", "index": 3}),
        )
        self.assertEqual(
            ha.local_plan("close the 3rd tab", BRAVE_WIN),
            ("hyperdive_browser_tab", {"action": "close", "index": 3}),
        )
        self.assertEqual(
            ha.local_plan("close tab 2 in brave", BRAVE_WIN),
            ("hyperdive_browser_tab", {"action": "close", "index": 2, "browser": "brave"}),
        )
        self.assertEqual(
            ha.local_plan("switch to first tab", BRAVE_WIN),
            ("hyperdive_browser_tab", {"action": "switch", "index": 1}),
        )
        self.assertEqual(
            ha.local_plan("close the last tab", BRAVE_WIN),
            ("hyperdive_browser_tab", {"action": "close", "index": 9}),
        )
        self.assertEqual(
            ha.local_plan("reopen closed tab", BRAVE_WIN),
            ("hyperdive_browser_tab", {"action": "reopen"}),
        )

        # Verify Brave uses ctrl+3 -> ctrl+w (never plain ctrl+w on 4th tab!)
        act = Mock()
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        with patch.object(ha.time, "sleep", lambda _: None):
            r_brave = ha.run_browser_tab_action(
                act, BRAVE_WIN, {"action": "close", "index": 3},
                is_browser_fn=hd._browser, list_windows_fn=lambda **kw: [BRAVE_WIN], focus_window_fn=lambda _: None,
            )
        self.assertTrue(r_brave["ok"])
        self.assertEqual([c.args[0] for c in act.press_keys.call_args_list], ["ctrl+3", "ctrl+w"])

        # Verify Firefox uses alt+3 -> ctrl+w!
        act.reset_mock()
        with patch.object(ha.time, "sleep", lambda _: None):
            r_ff = ha.run_browser_tab_action(
                act, FF_WIN, {"action": "close", "index": 3},
                is_browser_fn=hd._browser, list_windows_fn=lambda **kw: [FF_WIN], focus_window_fn=lambda _: None,
            )
        self.assertTrue(r_ff["ok"])
        self.assertEqual([c.args[0] for c in act.press_keys.call_args_list], ["alt+3", "ctrl+w"])

    # --- 2. YouTube / Video Exact Timestamp Seeking ("skip to 6 minutes") ---
    def test_video_seek_parsing(self):
        self.assertEqual(ha.parse_timestamp_seconds("6 minutes"), 360)
        self.assertEqual(ha.parse_timestamp_seconds("6:30"), 390)
        self.assertEqual(ha.parse_timestamp_seconds("1:05:20"), 3920)
        self.assertEqual(ha.parse_timestamp_seconds("2m 15s"), 135)

        self.assertEqual(
            ha.local_plan("skip to 6 minutes", BRAVE_WIN),
            ("hyperdive_video_seek", {"mode": "absolute", "seconds": 360}),
        )
        self.assertEqual(
            ha.local_plan("jump to 4:20 on youtube", BRAVE_WIN),
            ("hyperdive_video_seek", {"mode": "absolute", "seconds": 260}),
        )
        self.assertEqual(
            ha.local_plan("skip forward 30 seconds", BRAVE_WIN),
            ("hyperdive_video_seek", {"mode": "relative", "delta_seconds": 30}),
        )
        self.assertEqual(
            ha.local_plan("rewind 20 seconds", BRAVE_WIN),
            ("hyperdive_video_seek", {"mode": "relative", "delta_seconds": -20}),
        )
        self.assertEqual(
            ha.local_plan("skip to 50%", BRAVE_WIN),
            ("hyperdive_video_seek", {"mode": "percent", "percent": 50}),
        )

    def test_video_seek_scrubber_detection_and_exact_click(self):
        # Draw a realistic YouTube red+gray scrubber bar from x=100..1100 at y=720
        img = BASE_IMG.copy()
        for x in range(100, 350):
            for y in range(718, 723):
                img.putpixel((x, y), (255, 0, 0))
        for x in range(350, 1100):
            for y in range(718, 723):
                img.putpixel((x, y), (140, 140, 140))
        view = g.Bounds(0, 0, 1920, 1080)
        bar = ha._detect_youtube_bar(img, view, 0, 0)
        self.assertIsNotNone(bar)
        bl, br, by = bar
        self.assertLessEqual(abs(bl - 100), 4)
        self.assertLessEqual(abs(br - 1100), 6)
        self.assertIn(by, range(718, 724))

        # Seek to 6:00 (360s) of a 12:00 (720s) video -> MUST click midpoint ~600!
        scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080))
        act = Mock()
        act.click_smooth.side_effect = lambda x, y, k="click", **kw: (f"{k}@({x},{y})", 2.0)
        ocr = NS(available=True, read_region_text=lambda crop, max_chars=200: "1:30 / 12:00")
        with patch.object(ha.time, "sleep", lambda _: None):
            res = ha.run_video_seek(
                scr, act, ocr, BRAVE_WIN, view, {"mode": "absolute", "seconds": 360},
                clipboard_fn=lambda *a: {"ok": False},
            )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["tier"], "video:scrubber")
        self.assertLessEqual(abs(res["px"] - 600), 8)

    def test_video_seek_youtube_url_fallback_exact(self):
        # Blank frame (no bar detected) -> falls back seamlessly to YouTube URL &t=360s!
        scr = NS(capture_native_pil=lambda: (BASE_IMG, 0, 0, 1920, 1080))
        act = Mock()
        act.click_smooth.return_value = ("hover", 1.0)
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        clip_store = {"val": "https://www.youtube.com/watch?v=abc123&t=12s"}
        def fake_clip(op, txt=""):
            if op == "get":
                return {"ok": True, "text": clip_store["val"]}
            clip_store["val"] = txt
            return {"ok": True}
        with patch.object(ha.time, "sleep", lambda _: None):
            res = ha.run_video_seek(
                scr, act, NS(available=False), BRAVE_WIN, g.Bounds(0, 0, 1920, 1080),
                {"mode": "absolute", "seconds": 360},
                clipboard_fn=fake_clip,
            )
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["tier"], "video:url_seek")
        self.assertIn("t=360s", res["url"])
        self.assertNotIn("t=12s", res["url"])

    # --- 3. Write Fix When ATSPI.available=True Yet ATSPI.controls() Returns [] (Real KDE Desktop!) ---
    def test_write_succeeds_when_atspi_available_but_empty_tree(self):
        empty_atspi = NS(available=True, controls=lambda **kw: [], find_control=lambda *a, **kw: None)
        after_click = BASE_IMG.copy()
        after_click.paste("#1e293b", (600, 900, 1300, 970))
        after_type = after_click.copy()
        after_type.paste("white", (620, 920, 920, 950))
        frames = [BASE_IMG, after_click, after_click, after_type]
        idx = {"i": 0}
        def cap():
            im = frames[min(idx["i"], len(frames) - 1)]
            idx["i"] += 1
            return (im, 0, 0, 1920, 1080)
        scr = NS(capture_native_pil=cap, capture_jpeg=lambda **kw: NS(jpeg_bytes=b"mock"))
        act = Mock()
        act.click_smooth.side_effect = lambda x, y, k="click", **kw: (f"{k}@({x},{y})", 2.0)
        act.write_skydive.side_effect = lambda s, *a: f"write({s})"
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"

        # OCR finds "Ask Gemini" at bottom AND reads typed text with minor spacing ("i am hyper dive")
        ocr = NS(
            available=True,
            words=lambda im: [("ask", 820, 920, 860, 945), ("gemini", 866, 920, 940, 945)],
            read_region_text=Mock(side_effect=["i am hyper dive", "ask gemini"]),
            last_error="",
        )
        gem_win = dict(title="Gemini - Brave", wm_class="brave-browser", dec_id="51", pid=511)
        with patch.object(hd, "ATSPI", empty_atspi), \
             patch.object(hd, "_window", return_value=gem_win), \
             patch.object(hd, "ensure_real_window_focused", return_value=gem_win), \
             patch.object(hd._hd_router.ROUTER, "vision_json", side_effect=AssertionError("Should NOT stall on vision focus check!")), \
             patch.object(hd.time, "sleep", lambda _: None):
            res = hd._write(
                scr, act, NS(ocr=ocr, tabs=g.TabIndex()),
                {"target": "Ask Gemini", "text": "I am HyperDive", "send": False, "press_enter": False},
                None, None,
            )
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["typed"])
        act.write_skydive.assert_called_once()

    # --- 4. Fine-Object Laser Zoom (50-unit sub-grid + precise=True zoom trigger) ---
    def test_fine_object_triggers_zoom_with_420x320_crop(self):
        calls = []
        def fake_vis(**kw):
            calls.append(Image.open(io.BytesIO(kw["jpeg_bytes"])).size)
            return {"found": True, "x": 500, "y": 500}, "gemini:flash-lite", 40.0
        scr = NS(capture_native_pil=lambda: (BASE_IMG, 0, 0, 1920, 1080))
        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd._hd_router.ROUTER, "vision_json", side_effect=fake_vis):
            loc = hd._ground_click_v14(scr, NS(ocr=NS(available=False), tabs=g.TabIndex()), "YouTube progress bar", mode="click")
        self.assertTrue(loc["ok"])
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1], (420, 320))


if __name__ == "__main__":
    unittest.main(verbosity=2)
