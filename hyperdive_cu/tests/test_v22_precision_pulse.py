"""HyperDive V22 PrecisionPulse offline regression suite (all 7 live-telemetry bugs verified)."""
import json
from pathlib import Path
import sys
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hyperdive_actions as ha
import hyperdive_engine as hd
import hyperdive_grounding as g
import hyperdive_router as hr

BRAVE_WIN = dict(title="Extensions - Brave", wm_class="brave-browser", dec_id="61", pid=611)
CODE_WIN = dict(title="main.py - Skytest - Visual Studio Code", wm_class='"com.microsoft.vscode", "com.microsoft.VSCode"', dec_id="62", pid=622)
BASE_IMG = Image.new("RGB", (1920, 1080), "#10141e")


class TestV22PrecisionPulse(unittest.TestCase):
    def setUp(self):
        hd._GROUND_CACHE.clear()
        hd.CLICK_GUARD = g.ClickStagnationGuard()
        hd.LIVE_WATCHER.clear()

    # --- 1. Vision Timeout Headroom & Lock Wait (No 6.5s Cutoff or 933ms Lock Starvation!) ---
    def test_vision_timeout_headroom_and_lock_wait(self):
        self.assertGreaterEqual(hd.VISION_TIMEOUT_S, 15.0)
        # Hold _GROUND_VISION_BUSY briefly (0.12s) and verify _bounded_locator waits cleanly instead of instant fail!
        hd._GROUND_VISION_BUSY.acquire()
        def release_soon():
            time.sleep(0.12)
            hd._GROUND_VISION_BUSY.release()
        threading.Thread(target=release_soon, daemon=True).start()
        with patch.object(hd._hd_router.ROUTER, "vision_json", return_value=({"found": True, "x": 500, "y": 500}, "gemini:flash-lite", 40.0)):
            data, model, _ = hd._bounded_locator(4.0, prompt="test", jpeg_bytes=b"img")
        self.assertTrue(data["found"])
        self.assertEqual(model, "gemini:flash-lite")

    # --- 2. Address Bar / Search Bar NEVER Runs Chat _delivery_state() Even When send=True! ---
    def test_address_and_search_bar_never_trigger_chat_delivery_unconfirmed(self):
        after_img = BASE_IMG.copy()
        after_img.paste("white", (140, 44, 680, 74))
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
        ocr = NS(available=True, read_region_text=Mock(side_effect=["brave://extensions", "new tab"]))

        with patch.object(hd, "ATSPI", NS(available=False)), \
             patch.object(hd, "_window", return_value=BRAVE_WIN), \
             patch.object(hd, "ensure_real_window_focused", return_value=BRAVE_WIN), \
             patch.object(hd, "_delivery_state", side_effect=AssertionError("MUST NOT call chat _delivery_state on address bar!")), \
             patch.object(hd.time, "sleep", lambda _: None):
            # Even when Gemini Live erroneously passes send=True on an address bar!
            res = hd._write(
                scr, act, NS(ocr=ocr, tabs=g.TabIndex()),
                {"target": "address bar", "text": "brave://extensions", "press_enter": True, "send": True},
                None, None,
            )
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["enter_pressed"])
        self.assertFalse(res["submitted"])

    # --- 3. Codex CLI Always Passes approval_policy="never" Before -i ---
    def test_codex_passes_non_interactive_approval_policy(self):
        brain = hr.SmartModelRouter()
        seen_cmd = []
        def fake_run(cmd, **kw):
            seen_cmd.extend(cmd)
            out_p = Path(cmd[cmd.index("-o") + 1])
            out_p.write_text('{"ok":true}')
            return NS(returncode=0, stdout="", stderr="")
        with patch.object(hr, "_codex_bin", return_value="codex"), \
             patch.object(hr.subprocess, "run", side_effect=fake_run):
            txt = brain._call_codex("gpt-6.3-astra", "ping", jpeg_bytes=b"jpg")
        self.assertEqual(json.loads(txt), {"ok": True})
        self.assertIn('approval_policy="never"', seen_cmd)
        self.assertEqual(seen_cmd[-2], "-i")

    # --- 4. Click Type Alias Normalization (No More "Unknown click type"!) ---
    def test_click_type_aliases_normalized(self):
        changed_img = BASE_IMG.copy()
        changed_img.paste("white", (460, 480, 540, 520))
        act = Mock()
        act.click_smooth.return_value = ("click@(500,500)", 5.0)
        for alias, expected in [
            ("left", "click"),
            ("left_click", "click"),
            ("single", "click"),
            ("tap", "click"),
            ("toggle", "click"),
            ("right", "right_click"),
            ("double", "double_click"),
        ]:
            hd.CLICK_GUARD = g.ClickStagnationGuard()
            act.reset_mock()
            seq = [BASE_IMG, BASE_IMG, changed_img]
            i = {"n": 0}
            def cap():
                im = seq[min(i["n"], len(seq) - 1)]
                i["n"] += 1
                return (im, 0, 0, 1920, 1080)
            scr = NS(capture_native_pil=cap)
            with patch.object(hd, "_window", return_value=BRAVE_WIN), \
                 patch.object(hd, "ensure_real_window_focused", return_value=BRAVE_WIN), \
                 patch.object(hd, "_ground_click_v14", return_value={"ok": True, "px": 500, "py": 500, "tier": "ocr", "control_name": "X", "frame_dhash": 0, "grounding_ms": 10.0}), \
                 patch.object(hd.time, "sleep", lambda _: None):
                r = hd._click(scr, act, NS(ocr=NS(available=False), tabs=g.TabIndex()), {"target": "X", "click_type": alias}, None, None)
            self.assertTrue(r["ok"], (alias, r))
            self.assertEqual(act.click_smooth.call_args.args[2], expected)

    # --- 5. Instant Local Plans: New Tab, Refresh Tab, Close This Window, VS Code Clear ---
    def test_instant_local_plans_v22(self):
        self.assertEqual(ha.local_plan("create a new tab", BRAVE_WIN), ("hyperdive_key", {"keys": "ctrl+t", "_scope_app": "browser", "_shortcut": "ctrl+t"}))
        self.assertEqual(ha.local_plan("open a new fresh tab", BRAVE_WIN), ("hyperdive_key", {"keys": "ctrl+t", "_scope_app": "browser", "_shortcut": "ctrl+t"}))
        self.assertEqual(ha.local_plan("refresh the tab", BRAVE_WIN), ("hyperdive_key", {"keys": "ctrl+r", "_scope_app": "browser", "_shortcut": "ctrl+r"}))
        self.assertEqual(ha.local_plan("close this window", BRAVE_WIN), ("hyperdive_window", {"action": "close"}))
        self.assertEqual(ha.local_plan("close this brave window", BRAVE_WIN), ("hyperdive_window", {"action": "close"}))
        self.assertEqual(ha.local_plan("clear", CODE_WIN), ("hyperdive_key", {"keys": "ctrl+l"}))
        self.assertEqual(ha.local_plan("clear terminal", CODE_WIN), ("hyperdive_key", {"keys": "ctrl+l"}))

        act = Mock()
        act.press_keys.side_effect = lambda k, **kw: f"key({k})"
        r = ha.run_browser_tab_action(
            act, BRAVE_WIN, {"action": "new"},
            is_browser_fn=hd._browser, list_windows_fn=lambda **kw: [BRAVE_WIN], focus_window_fn=lambda _: None,
        )
        self.assertTrue(r["ok"])
        act.press_keys.assert_called_once_with("ctrl+t")


if __name__ == "__main__":
    unittest.main(verbosity=2)
