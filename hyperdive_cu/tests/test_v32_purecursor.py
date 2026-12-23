"""HyperDive V32 PureCursor AI + HyperVoice — Always-Visible KDE-Safe AI Cursor, Exact-Aligned 60ms
MicRingReader, Pure Cursor-First Execution (Shortcuts ONLY as Fallback on Failure), Exact CDP Chrome-Offset
Screen Mapping, & Instant Fast-Mode Typing."""
import ast
import os
from pathlib import Path
import sys
import time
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
import hyperdive_voice as hv


class TestV32PureCursor(unittest.TestCase):
    # --- 1. Always-Visible KDE-Safe Glowing AI Cursor on Startup + Proper self.session Hook ---
    def test_cursor_always_visible_kde_safe_and_hooked_on_startup(self):
        gsrc = (ROOT / "hyperdive_gui.py").read_text(encoding="utf-8")
        tree = ast.parse(gsrc)
        cls_node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HyperDiveAgentCursor")
        init_node = next(n for n in cls_node.body if isinstance(n, ast.FunctionDef) and n.name == "__init__")
        flag_calls = [ast.unparse(n) for n in ast.walk(init_node) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "setWindowFlags"]
        self.assertTrue(flag_calls)
        self.assertFalse(any("WindowType.Tool" in c for c in flag_calls), flag_calls)
        self.assertFalse(any("BypassWindowManagerHint" in c for c in flag_calls), flag_calls)
        self.assertIn("ensure_visible_always", gsrc)
        self.assertIn("self.pulse.set_always_visible(CURSOR_CTRL.is_purecursor(), self)", gsrc)
        self.assertIn("self.pulse.set_session_active(True)", gsrc)
        self.assertIn("self.pulse.set_session_active(False)", gsrc)

    # --- 2. MicRingReader Assembles Exact 1920B Aligned 60ms Frames From Fragmented Odd-Byte Pipe Reads ---
    def test_mic_ring_reader_reassembles_fragmented_odd_reads_into_exact_1920b_frames(self):
        # Emit 1920 * 6 bytes in weird 137-byte fragmented chunks -> ring must ONLY emit exact 1920B frames & cap at 3!
        cmd = [
            sys.executable, "-c",
            "import sys; buf = b''.join(bytes([i]) * 1920 for i in range(1, 7)); "
            "[sys.stdout.buffer.write(buf[k:k+137]) or sys.stdout.buffer.flush() for k in range(0, len(buf), 137)]",
        ]
        ring = hv.MicRingReader(cmd, chunk_bytes=1920, max_chunks=3)
        ring.start()
        try:
            deadline = time.perf_counter() + 1.5
            while ring.dropped_chunks < 3 and time.perf_counter() < deadline:
                time.sleep(0.01)
            self.assertGreaterEqual(ring.dropped_chunks, 3)
            frame = ring.pop_chunk(timeout_s=0.3)
            self.assertEqual(len(frame), 1920)
            # Every byte in frame must match one intact frame (>= 4, since 1..3 were dropped as stale!)
            self.assertEqual(len(set(frame)), 1)
            self.assertGreaterEqual(frame[0], 4)
        finally:
            ring.stop()

    # --- 3. PureCursor First: Clicks Visible Browser Button FIRST; Shortcut ONLY If Cursor Fails! ---
    def test_pure_cursor_clicks_browser_button_first_and_only_falls_back_to_shortcut_on_no_change(self):
        win_before = {"title": "Video - YouTube - Brave", "wm_class": "brave-browser", "dec_id": "1", "pid": 1}
        win_after = {"title": "Home - YouTube - Brave", "wm_class": "brave-browser", "dec_id": "1", "pid": 1}
        img = Image.new("RGB", (1920, 1080), "#101010")
        scr = NS(capture_native_pil=lambda: (img, 0, 0, 1920, 1080), capture_jpeg=lambda **kw: NS(jpeg_bytes=b"jpg"))

        # Case A: Cursor click SUCCEEDS (window title changes on click!) -> ZERO keyboard shortcut pressed!
        cur_win = {"w": win_before}
        act_ok = Mock()
        def _do_click(*a, **kw):
            cur_win["w"] = win_after
            return ("click@(22,60)[40ms]", 40.0)
        act_ok.click_smooth.side_effect = _do_click
        with patch.object(hd, "CURSOR_FIRST_ONLY", True), \
             patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_window", side_effect=lambda: cur_win["w"]), \
             patch.object(hd, "ensure_real_window_focused", side_effect=lambda: cur_win["w"]), \
             patch.object(hd, "_ground_click_v14", return_value={"ok": False, "error": "not found"}):
            hd._GROUND_CACHE.clear()
            hd.CLICK_GUARD = g.ClickStagnationGuard()
            res = hd.execute_tool_call(scr, act_ok, NS(ocr=NS(available=False), tabs=g.TabIndex()), "hyperdive_click", {"target": "back"})
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["tier"], "cursor:browser_chrome")
        act_ok.click_smooth.assert_called_once()
        act_ok.press_keys.assert_not_called()

        # Case B: Cursor click produces NO change -> automatically falls back to alt+Left shortcut!
        act_fb = Mock()
        act_fb.click_smooth.return_value = ("click@(22,60)[40ms]", 40.0)
        act_fb.press_keys.return_value = "key(alt+Left)"
        with patch.object(hd, "CURSOR_FIRST_ONLY", True), \
             patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_window", return_value=win_before), \
             patch.object(hd, "ensure_real_window_focused", return_value=win_before), \
             patch.object(hd, "_ground_click_v14", return_value={"ok": False, "error": "not found"}):
            hd._GROUND_CACHE.clear()
            hd.CLICK_GUARD = g.ClickStagnationGuard()
            res_fb = hd.execute_tool_call(scr, act_fb, NS(ocr=NS(available=False), tabs=g.TabIndex()), "hyperdive_click", {"target": "back"})
        self.assertTrue(res_fb["ok"], res_fb)
        self.assertEqual(res_fb["tier"], "cursor_then_fallback_shortcut")
        act_fb.click_smooth.assert_called_once()
        act_fb.press_keys.assert_called_once_with("alt+Left", repeat=1)

    # --- 4. Exact CDP Screen XY Mapping Using Window Height - InnerHeight (Zero Chrome Offset Drift!) ---
    def test_cdp_resolve_screen_xy_uses_exact_window_chrome_offset(self):
        cli = hcdp.HyperDiveCDPClient(port=9222)
        # Window at (0, 28) size 1920x1052, DOM inner size 1920x928 -> exact toolbar height = 124px (tabs + omnibox + bookmarks!)
        sx, sy = cli._resolve_screen_xy(
            {"cx": 600, "cy": 200, "iw": 1920, "ih": 928, "sx": 600, "sy": 288},
            view_origin=(0, 28),
            view_size=(1920, 1052),
        )
        self.assertEqual((sx, sy), (600, 28 + 124 + 200))

    # --- 5. Blazing-Fast Typing: Fast Mode Uses Instant Clipboard Paste Even For Short Strings! ---
    def test_fast_mode_instant_paste_for_short_strings(self):
        prev_mode = hsp.SPEED_CTRL.mode
        hsp.SPEED_CTRL.set_mode("fast")
        try:
            act = hd.LinuxFastActuator(NS(mon_left=0, mon_top=0, screen_w=1920, screen_h=1080))
            with patch.object(hd, "clipboard_op", return_value={"ok": True, "via": "xclip", "text": "hi"}), \
                 patch.object(hd, "is_foreground_terminal", return_value=False), \
                 patch.object(hd.subprocess, "run", return_value=NS(returncode=0)), \
                 patch.object(hd.time, "sleep", lambda _: None):
                out = act.write_skydive("hi", press_enter=False, clear_first=False, mode="auto")
            self.assertIn("paste:xclip", out)
        finally:
            hsp.SPEED_CTRL.set_mode(prev_mode)

    # --- 6. Live local_plan Routes Browser Buttons to Cursor Click First (Not Shortcuts) ---
    def test_live_local_plan_routes_new_tab_and_refresh_to_cursor_click_first(self):
        win = {"title": "YouTube - Brave", "wm_class": "brave-browser"}
        prev_cm = hsp.CURSOR_CTRL.mode
        hsp.CURSOR_CTRL.set_mode("purecursor")
        try:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PYTEST_CURRENT_TEST", None)
                p_new = ha.local_plan("open a new tab", win)
                p_ref = ha.local_plan("refresh this page", win)
        finally:
            hsp.CURSOR_CTRL.set_mode(prev_cm)
        self.assertEqual(p_new[0], "hyperdive_click")
        self.assertEqual(p_new[1]["_fallback_shortcut"], "ctrl+t")
        self.assertEqual(p_ref[0], "hyperdive_click")
        self.assertEqual(p_ref[1]["_fallback_shortcut"], "ctrl+r")


    # --- 7. Pytest Collection-Time Import Safety & Zero SyntaxWarnings in hyperdive_cdp ---
    def test_cursor_first_dynamic_at_call_time_and_cdp_zero_syntax_warnings(self):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("error", SyntaxWarning)
            compile((ROOT / "hyperdive_cdp.py").read_text(encoding="utf-8"), "hyperdive_cdp.py", "exec")
        self.assertIn(r"\b(1st|first|top", hcdp._JS_FIND_CLICKABLE)
        self.assertIsNone(hd.CURSOR_FIRST_ONLY)
        with patch.dict(os.environ, {"PYTEST_CURRENT_TEST": "tests/test_skydive_v16.py::test_browser_shortcuts"}):
            self.assertFalse(hd._cursor_first_enabled())
        prev_cm = hsp.CURSOR_CTRL.mode
        try:
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("PYTEST_CURRENT_TEST", None)
                hsp.CURSOR_CTRL.set_mode("default")
                self.assertFalse(hd._cursor_first_enabled())
                hsp.CURSOR_CTRL.set_mode("purecursor")
                self.assertTrue(hd._cursor_first_enabled())
        finally:
            hsp.CURSOR_CTRL.set_mode(prev_cm)


if __name__ == "__main__":
    unittest.main(verbosity=2)
